"""Summarize a static vs dynamic run: python3 analyze.py <run folder>

Writes summary.json into the run folder and prints the key tables. Every
comparison is paired with the default build (glibc dynamic PIE, or
libstdc++ dynamic for C++) from the same block or round.
"""
import csv
from collections import defaultdict
import json
from pathlib import Path
import statistics
import sys

BASE = {"hello_c": "dyn_pie", "hello_cpp": "cpp_dyn", "lua": "dyn_pie", "speedtest1": "dyn_pie"}
WORKLOAD_PROGRAM = {"lua_alloc": "lua", "lua_strings": "lua", "lua_numeric": "lua", "speedtest1": "speedtest1"}
MB = 1024 * 1024


def med(xs):
    return statistics.median(xs)


def paired(a, b):
    return [a[k] - b[k] for k in sorted(a) if k in b]


def main(folder):
    folder = Path(folder)
    meta = json.loads((folder / "run.json").read_text())
    summary = dict(builds={}, shipping={}, startup={}, runtime={}, scaling={})

    total, link = defaultdict(lambda: defaultdict(float)), defaultdict(lambda: defaultdict(float))
    with (folder / "builds.csv").open() as f:
        for r in csv.DictReader(f):
            key, block, s = (r["program"], r["variant"]), int(r["block"]), int(r["wall_ns"]) / 1e9
            total[key][block] += s
            if r["step"] == "link":
                link[key][block] += s
    for (program, variant), blocks in total.items():
        base = (program, BASE[program])
        entry = dict(build_s=med(blocks.values()), link_s=med(link[(program, variant)].values()), blocks=len(blocks))
        if variant != BASE[program] and len(blocks) > 1:
            entry["extra_link_s"] = med(paired(link[(program, variant)], link[base]))
            entry["extra_build_s"] = med(paired(blocks, total[base]))
        summary["builds"][f"{program}/{variant}"] = entry

    for key, s in meta["shipping"].items():
        program, variant = key.split("/")
        base = meta["shipping"][f"{program}/{BASE[program]}"]
        s = dict(s, extra_shipped_bytes=s["shipped_bytes"] - base["shipped_bytes"])
        s["size_rule_prefers_static"] = (not s["shared_libraries"]) and s["extra_shipped_bytes"] <= MB
        summary["shipping"][key] = s

    startup = defaultdict(dict)
    with (folder / "startup.csv").open() as f:
        for r in csv.DictReader(f):
            startup[(r["program"], r["variant"])][int(r["round"])] = int(r["wall_ns"]) / 1e6
    for (program, variant), rounds in startup.items():
        base = startup[(program, BASE[program])]
        diff = paired(rounds, base)
        summary["startup"][f"{program}/{variant}"] = dict(
            median_ms=med(rounds.values()), p90_ms=statistics.quantiles(list(rounds.values()), n=10)[-1],
            saved_ms=-med(diff), faster_rounds=sum(d < 0 for d in diff), rounds=len(diff),
            matters=(-med(diff)) >= 0.1)

    runtime, peak = defaultdict(dict), defaultdict(list)
    with (folder / "runtime.csv").open() as f:
        for r in csv.DictReader(f):
            runtime[(r["workload"], r["variant"])][int(r["round"])] = int(r["wall_ns"]) / 1e9
            peak[(r["workload"], r["variant"])].append(int(r["peak_rss_kib"]))
    for (workload, variant), rounds in runtime.items():
        base = runtime[(workload, BASE[WORKLOAD_PROGRAM[workload]])]
        pct = [100 * (rounds[k] - base[k]) / base[k] for k in sorted(rounds) if k in base]
        change = med(pct)
        summary["runtime"][f"{workload}/{variant}"] = dict(
            median_s=med(rounds.values()), change_pct=change, slower_rounds=sum(p > 0 for p in pct), rounds=len(pct),
            peak_mib=med(peak[(workload, variant)]) / 1024,
            verdict="neutral" if abs(change) < 2 else ("flag: 5%+ slower" if change >= 5 else ("slower" if change > 0 else "faster")))

    scaling = defaultdict(list)
    with (folder / "scaling.csv").open() as f:
        for r in csv.DictReader(f):
            scaling[(int(r["libraries"]), r["kind"])].append(int(r["wall_ns"]) / 1e6)
    for (n, kind), xs in sorted(scaling.items()):
        summary["scaling"][f"{n}/{kind}"] = dict(median_ms=med(xs))

    (folder / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")

    print("BUILD  program/variant            build s   link s  +link s")
    for k, e in summary["builds"].items():
        print(f"       {k:30} {e['build_s']:7.2f} {e['link_s']:8.3f} {e.get('extra_link_s', 0):+8.3f}")
    print("SHIP   program/variant            binary KiB  shipped KiB  extra KiB  glibc  no-libc  static-ok")
    for k, e in summary["shipping"].items():
        print(f"       {k:30} {e['stripped_bytes']/1024:10.0f} {e['shipped_bytes']/1024:12.0f} "
              f"{e['extra_shipped_bytes']/1024:10.0f} {str(e['glibc_needed']):>6} {str(e['runs_without_libc']):>7} "
              f"{str(e['size_rule_prefers_static']):>9}")
    print("START  program/variant            median ms  saved ms  faster/rounds")
    for k, e in summary["startup"].items():
        print(f"       {k:30} {e['median_ms']:9.3f} {e['saved_ms']:+9.3f}  {e['faster_rounds']}/{e['rounds']}")
    print("RUN    workload/variant           median s  change %  slower/rounds  peak MiB  verdict")
    for k, e in summary["runtime"].items():
        print(f"       {k:30} {e['median_s']:8.3f} {e['change_pct']:+8.1f}  {e['slower_rounds']:>3}/{e['rounds']}  "
              f"{e['peak_mib']:8.1f}  {e['verdict']}")
    print("SCALE  libraries/kind             median ms")
    for k, e in summary["scaling"].items():
        print(f"       {k:30} {e['median_ms']:9.3f}")


if __name__ == "__main__":
    main(sys.argv[1])
