"""Medians per case: python3 analyze.py results/<stamp>  -> summary.json, and a printed table."""
import csv, json, statistics, sys
from collections import defaultdict
from pathlib import Path

run = Path(sys.argv[1])
groups = defaultdict(list)
for r in csv.DictReader((run / "samples.csv").open()):
    groups[(r["build"], r["comparison"], r["variant"], r["param"])].append(float(r["ns"]))
out = []
for (b, c, v, p), xs in groups.items():
    q = statistics.quantiles(xs, n=4)
    out.append(dict(build=b, comparison=c, variant=v, param=int(p), median_ns=statistics.median(xs),
                    q1=q[0], q3=q[2], runs=len(xs)))
out.sort(key=lambda d: (d["comparison"], d["build"], d["param"], d["median_ns"]))
(run / "summary.json").write_text(json.dumps(out, indent=1) + "\n")
last = None
for d in out:
    key = (d["comparison"], d["build"], d["param"])
    if key != last:
        print(f"\n== {d['comparison']} {d['build']} n/size={d['param']}"); last = key; base = d["median_ns"]
    spread = (d["q3"] - d["q1"]) / d["median_ns"] * 100
    print(f"  {d['variant']:28} {d['median_ns']:14.1f} ns   x{d['median_ns']/base:5.2f}   IQR {spread:4.1f}%")
