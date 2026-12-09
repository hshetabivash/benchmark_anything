"""Summarize a build-triangle run: python3 analyze.py <run folder>

Writes summary.json into the run folder and prints a table. Every
comparison is paired: a setting's build is compared with the -O2 build of
the same block, and its benchmark run with the -O2 run of the same round.
"""
import csv
from collections import defaultdict
import json
from pathlib import Path
import statistics
import sys


def paired(values, baseline):
    """Per-pair differences between two {pair_id: value} maps."""
    return [values[k] - baseline[k] for k in sorted(values) if k in baseline]


def spread(xs):
    return dict(median=statistics.median(xs), min=min(xs), max=max(xs))


def main(folder):
    folder = Path(folder)
    meta = json.loads((folder / "run.json").read_text())
    base = meta["baseline"]
    projects, settings = list(meta["projects"]), list(meta["settings"])

    builds = defaultdict(lambda: defaultdict(float))   # (project, setting) -> block -> seconds
    cpu = defaultdict(lambda: defaultdict(float))
    peak = defaultdict(int)
    steps = defaultdict(lambda: defaultdict(list))     # (project, setting) -> step -> [seconds]
    with (folder / "builds.csv").open() as f:
        for row in csv.DictReader(f):
            key, block = (row["project"], row["setting"]), int(row["block"])
            seconds = int(row["wall_ns"]) / 1e9
            builds[key][block] += seconds
            cpu[key][block] += (int(row["user_us"]) + int(row["system_us"])) / 1e6
            peak[key] = max(peak[key], int(row["peak_rss_kib"]))
            steps[key][row["step"]].append(seconds)

    runs = defaultdict(dict)                            # (project, setting) -> round -> seconds
    with (folder / "runtime.csv").open() as f:
        for row in csv.DictReader(f):
            runs[(row["project"], row["setting"])][int(row["round"])] = int(row["wall_ns"]) / 1e9

    phases = json.loads((folder / "phases.json").read_text())
    memtotal_mib = meta["memtotal_kib"] / 1024
    summary = {}
    for p in projects:
        for s in settings:
            key = (p, s)
            build = spread(list(builds[key].values()))
            runtime = spread(list(runs[key].values()))
            entry = dict(
                build_s=build, cpu_s=spread(list(cpu[key].values())),
                peak_build_mib=peak[key] / 1024,
                runtime_s=runtime,
                stripped_bytes=meta["sizes"][f"{p}/{s}"]["stripped_bytes"],
                steps_s={name: statistics.median(v) for name, v in steps[key].items()},
            )
            # build-phase breakdown: frontend share of each compile step from -ftime-trace,
            # applied to that step's median wall time; the link step is its own phase
            front = back = 0.0
            for name, seconds in entry["steps_s"].items():
                if name == "link":
                    continue
                share = phases[f"{p}/{s}"].get(name) or 0.0
                front += seconds * share
                back += seconds * (1 - share)
            entry["phases_s"] = dict(frontend=front, optimize_and_codegen=back, link=entry["steps_s"].get("link", 0.0))
            if s != base:
                db = paired(builds[key], builds[(p, base)])
                dr = paired(runs[key], runs[(p, base)])
                base_runtime = statistics.median(runs[(p, base)].values())
                entry["vs_baseline"] = dict(
                    extra_build_s=spread(db),
                    runtime_change_s=spread(dr),
                    runtime_change_pct=100 * statistics.median(dr) / base_runtime,
                    size_change_pct=100 * (entry["stripped_bytes"] / meta["sizes"][f"{p}/{base}"]["stripped_bytes"] - 1),
                    peak_change_pct=100 * (peak[key] / peak[(p, base)] - 1),
                )
                cut = -entry["vs_baseline"]["runtime_change_pct"]
                entry["release_threshold"] = dict(
                    runtime_cut_pct=cut, fits_memory=peak[key] / 1024 < memtotal_mib,
                    adopt=cut >= 5 and peak[key] / 1024 < memtotal_mib)
            summary[f"{p}/{s}"] = entry

    (folder / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(f"{'project/setting':22} {'build s':>8} {'+build s':>9} {'runtime s':>9} {'run %':>7} "
          f"{'size KiB':>9} {'size %':>7} {'peak MiB':>9} {'adopt':>6}")
    for key, e in summary.items():
        vs = e.get("vs_baseline", {})
        print(f"{key:22} {e['build_s']['median']:8.2f} "
              f"{vs.get('extra_build_s', {}).get('median', 0):9.2f} {e['runtime_s']['median']:9.3f} "
              f"{vs.get('runtime_change_pct', 0):7.1f} {e['stripped_bytes'] / 1024:9.0f} "
              f"{vs.get('size_change_pct', 0):7.1f} {e['peak_build_mib']:9.0f} "
              f"{str(e.get('release_threshold', {}).get('adopt', '-')):>6}")


if __name__ == "__main__":
    main(sys.argv[1])
