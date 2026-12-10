"""Summarise a TypeScript 7 run: python3 analyze.py results/<run id>

Writes summary.json next to the project folders. Medians of the paired runs;
every ratio is TypeScript 6 time divided by TypeScript 7 time on the same runner.
Microsoft's figures are from the TypeScript 7.0 announcement (full builds,
default --checkers 4, machine not stated).
"""
import csv
import json
from pathlib import Path
import statistics
import sys

MICROSOFT = {  # project: (TS6 s, TS7 s) from the announcement's table
    "vscode": (125.7, 10.6), "sentry": (139.8, 15.7), "bluesky": (24.3, 2.8), "playwright": (12.8, 1.47),
}
MICROSOFT_CLAIM = (8, 12)
MICROSOFT_MEMORY = (-0.26, -0.06)


def main():
    run = Path(sys.argv[1])
    out = {"microsoft_claim": MICROSOFT_CLAIM, "microsoft_memory_change": MICROSOFT_MEMORY, "projects": {}}
    for folder in sorted(p for p in run.iterdir() if (p / "runs.csv").exists()):
        meta = json.loads((folder / "run.json").read_text())
        rows = list(csv.DictReader((folder / "runs.csv").open()))

        def med(scenario, compiler, key="wall_s", cpus=None):
            values = [float(r[key]) for r in rows if r["scenario"] == scenario and r["compiler"] == compiler
                      and (cpus is None or int(r["cpus"]) == cpus)]
            return statistics.median(values) if values else None

        def count(scenario, compiler):
            return sum(1 for r in rows if r["scenario"] == scenario and r["compiler"] == compiler)

        p = dict(
            status=meta["status"], files=meta["program_files"], project_files=meta["project_files"],
            cpu=meta["machine"]["cpu"], cpus=meta["machine"]["cpus"], versions=meta["versions"],
            errors={k: v["errors"] for k, v in meta["diagnostics"].items()},
            full=dict(runs=count("full", "ts6"), ts6=med("full", "ts6"), ts7=med("full", "ts7"),
                      ts6_mib=med("full", "ts6", "peak_mib"), ts7_mib=med("full", "ts7", "peak_mib"),
                      ts6_cpu=med("full", "ts6", "cpu_s"), ts7_cpu=med("full", "ts7", "cpu_s")),
            cores={}, incremental={},
        )
        f = p["full"]
        f["speedup"] = f["ts6"] / f["ts7"]
        f["memory_change"] = f["ts7_mib"] / f["ts6_mib"] - 1
        for c in sorted({int(r["cpus"]) for r in rows if r["scenario"] == "cores"}):
            ts6, ts7, single = (med("cores", x, cpus=c) for x in ("ts6", "ts7", "ts7_single"))
            p["cores"][c] = dict(ts6=ts6, ts7=ts7, ts7_single=single, speedup=ts6 / ts7,
                                 speedup_single=ts6 / single, rewrite=ts6 / single, threads=single / ts7)
        for s in ("incr_first", "incr_nochange", "incr_edit"):
            ts6, ts7 = med(s, "ts6"), med(s, "ts7")
            if ts6:
                p["incremental"][s] = dict(ts6=ts6, ts7=ts7, speedup=ts6 / ts7,
                                           ts6_mib=med(s, "ts6", "peak_mib"), ts7_mib=med(s, "ts7", "peak_mib"))
        if folder.name in MICROSOFT:
            a, b = MICROSOFT[folder.name]
            p["microsoft"] = dict(ts6=a, ts7=b, speedup=a / b)
        out["projects"][folder.name] = p
    (run / "summary.json").write_text(json.dumps(out, indent=2) + "\n")
    for name, p in out["projects"].items():
        f = p["full"]
        ms = p.get("microsoft", {}).get("speedup")
        line = (f"{name:11} full {f['ts6']:7.2f} -> {f['ts7']:6.2f} s  {f['speedup']:4.1f}x"
                f"  (MS {ms:.1f}x)" if ms else f"{name:11} full {f['ts6']:7.2f} -> {f['ts7']:6.2f} s  {f['speedup']:4.1f}x  (MS -)")
        line += f"  mem {f['ts6_mib']:.0f}->{f['ts7_mib']:.0f} MiB ({f['memory_change']:+.0%})  errors {p['errors']}"
        print(line)
        for c, v in p["cores"].items():
            print(f"   {c} cores: default {v['speedup']:.2f}x  single {v['speedup_single']:.2f}x  threads {v['threads']:.2f}x")
        for s, v in p["incremental"].items():
            print(f"   {s:13} {v['ts6']:7.2f} -> {v['ts7']:6.2f} s  {v['speedup']:.2f}x  mem {v['ts6_mib']:.0f}->{v['ts7_mib']:.0f}")


if __name__ == "__main__":
    main()
