"""Summarise a malloc_threshold run: python3 analyze.py <run folder>

Writes summary.json and README.md into the run folder and prints the README.
Steady state is every iteration from the third on (iter >= 2), pooled over
rounds; the first iteration of every process faults its pages in whatever
the setting, so it is reported separately.
"""
from collections import Counter, defaultdict
import csv
import json
from pathlib import Path
import statistics
import sys

ORDER = ["default", "pinned_128k", "mmap_off", "keep"]
KIB, MIB = 1024, 1024 * 1024


def size_label(n):
    if n % MIB == 0:
        return f"{n // MIB} MiB"
    return f"{n // KIB:,} KiB ({n / MIB:.2f} MiB)"


def quantile(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, max(0, round(q * (len(xs) - 1))))]


def main(folder):
    folder = Path(folder)
    meta = json.loads((folder / "run.json").read_text())
    edge = json.loads((folder / "edge.json").read_text())
    cells = defaultdict(list)
    with (folder / "samples.csv").open() as f:
        for r in csv.DictReader(f):
            cells[(r["variant"], int(r["size_bytes"]))].append(r)

    summary = {}
    for (variant, size), rows in cells.items():
        steady = [r for r in rows if int(r["iter"]) >= 2]
        ns = [int(r["ns"]) for r in steady]
        summary.setdefault(variant, {})[str(size)] = dict(
            steady_ms=statistics.median(ns) / 1e6, p10_ms=quantile(ns, 0.1) / 1e6, p90_ms=quantile(ns, 0.9) / 1e6,
            first_ms=statistics.median(int(r["ns"]) for r in rows if r["iter"] == "0") / 1e6,
            ms_per_mib=statistics.median(ns) / 1e6 / (size / MIB),
            minflt=statistics.median(int(r["minflt"]) for r in steady),
            source=Counter(r["source"] for r in steady).most_common(1)[0][0],
            source_share=Counter(r["source"] for r in steady).most_common(1)[0][1] / len(steady),
            rss_kib_after_free=statistics.median(int(r["rss_kib"]) for r in steady),
            samples=len(steady))

    sizes = sorted({s for (_, s) in cells})
    g = lambda v, kib, k: summary[v][str(kib * KIB)][k]
    headline = dict(
        cliff_ratio=g("default", 32768, "steady_ms") / g("default", 32760, "steady_ms"),
        ms_32760=g("default", 32760, "steady_ms"), ms_32768=g("default", 32768, "steady_ms"),
        faults_32768=g("default", 32768, "minflt"),
        keep_vs_default_48mib=g("default", 49152, "steady_ms") / g("keep", 49152, "steady_ms"),
        pinned_vs_default_1mib=g("pinned_128k", 1024, "steady_ms") / g("default", 1024, "steady_ms"),
        rss_keep_64mib_kib=g("keep", 65536, "rss_kib_after_free"),
        rss_default_64mib_kib=g("default", 65536, "rss_kib_after_free"),
        edge_bytes=edge["last_learning_request_bytes"])
    syscalls = []
    if (folder / "syscalls.csv").exists():
        with (folder / "syscalls.csv").open() as f:
            syscalls = list(csv.DictReader(f))
    (folder / "summary.json").write_text(json.dumps(dict(headline=headline, cells=summary), indent=2) + "\n")

    n = summary["default"][str(sizes[0])]["samples"]
    lines = [
        f"# glibc malloc's moving mmap threshold, run {meta['run_id']}",
        "",
        f"{meta['glibc']}, {meta['compiler']}, `{' '.join(meta['cflags'])}`, Linux {meta['kernel']}, "
        f"THP `{meta['thp']}`, {meta['cpu']} ({meta['logical_cpus']} logical CPUs). "
        f"Each cell: {meta['rounds']} fresh processes × {meta['iters']} iterations of `malloc(n)`, `memset` the whole "
        f"buffer, `free`. Steady state = iterations 2 onward ({n} samples per cell), median. "
        f"Malloc environment cleared before running: {', '.join(meta['malloc_env_cleared']) or 'none'}.",
        "",
        "## Headline",
        "",
        f"- With default settings, a {size_label(32768 * KIB)} buffer loop takes **{headline['ms_32768']:.2f} ms** per iteration; "
        f"{size_label(32760 * KIB)} takes **{headline['ms_32760']:.2f} ms**. "
        f"8 KiB more is **{headline['cliff_ratio']:.1f}×** slower, with {headline['faults_32768']:.0f} page faults every iteration instead of 0.",
        f"- The moving threshold learns sizes up to a request of **{headline['edge_bytes']:,} bytes** "
        f"(32 MiB − {32 * MIB - headline['edge_bytes']:,}). From there up, every iteration is mmap, fault, munmap.",
        f"- Keeping the memory (`keep`) makes 48 MiB **{headline['keep_vs_default_48mib']:.1f}×** faster than default; "
        f"RSS after free at 64 MiB is {headline['rss_keep_64mib_kib']:,.0f} KiB vs {headline['rss_default_64mib_kib']:,.0f} KiB.",
        f"- Pinning the threshold (any explicit malloc setting turns the moving threshold off) makes a 1 MiB loop "
        f"**{headline['pinned_vs_default_1mib']:.1f}×** slower than default.",
        "",
        "## Time per iteration (ms, median of steady state)",
        "",
        "| Buffer | " + " | ".join(ORDER) + " |",
        "| --- | " + " | ".join("---:" for _ in ORDER) + " |",
    ]
    for s in sizes:
        lines.append(f"| {size_label(s)} | " + " | ".join(f"{summary[v][str(s)]['steady_ms']:.3f}" for v in ORDER) + " |")
    lines += ["", "## Page faults per iteration · where the block came from · RSS after free (KiB)", "",
              "| Buffer | " + " | ".join(ORDER) + " |", "| --- | " + " | ".join("---" for _ in ORDER) + " |"]
    for s in sizes:
        lines.append(f"| {size_label(s)} | " + " | ".join(
            f"{summary[v][str(s)]['minflt']:.0f} · {summary[v][str(s)]['source']} · {summary[v][str(s)]['rss_kib_after_free']:,.0f}"
            for v in ORDER) + " |")
    lines += ["", "## First iteration vs steady state, default (ms)", "", "| Buffer | first | steady |", "| --- | ---: | ---: |"]
    for s in sizes:
        c = summary["default"][str(s)]
        lines.append(f"| {size_label(s)} | {c['first_ms']:.3f} | {c['steady_ms']:.3f} |")
    if syscalls:
        lines += ["", "## System calls for a 10-iteration loop (strace -c, untimed)", "",
                  "| Variant | Buffer | mmap | munmap | brk |", "| --- | --- | ---: | ---: | ---: |"]
        for r in syscalls:
            lines.append(f"| {r['variant']} | {size_label(int(r['size_bytes']))} | {r['mmap']} | {r['munmap']} | {r['brk']} |")
        lines.append("")
        lines.append("Counts include the dynamic loader's own mappings at start-up.")
    lines += ["", "## Settings", "", "| Variant | GLIBC_TUNABLES | Meaning |", "| --- | --- | --- |"]
    for v in ORDER:
        lines.append(f"| {v} | `{meta['variants'][v]['glibc_tunables'] or '(none)'}` | {meta['variants'][v]['label']} |")
    lines += ["", "Scope: one thread (main arena), one buffer live at a time, every byte written. Threads use other arenas, "
              "and transparent huge pages set to `always` would cut the fault count; neither is measured here.", ""]
    text = "\n".join(lines)
    (folder / "README.md").write_text(text)
    print(text)


if __name__ == "__main__":
    main(sys.argv[1])
