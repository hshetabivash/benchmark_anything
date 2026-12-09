"""Render the build-triangle figures from a run: python3 figures.py <run> [--canvas 1:1]

Writes into <run>/figures/<theme>[-<canvas>]/. Every number on a figure is
read from the run (builds.csv, runtime.csv, summary.json from analyze.py).
"""
import argparse
import csv
from collections import defaultdict
import importlib.util
import json
from pathlib import Path
import statistics

ROOT = Path(__file__).resolve().parents[2]
ORDER = ["O2", "O3", "thinlto", "fulllto"]
LABELS = {"O2": "-O2", "O3": "-O3", "thinlto": "ThinLTO", "fulllto": "full LTO"}
LANG = {"sqlite": "c", "simdjson": "cpp"}
NAME = {"sqlite": "SQLite", "simdjson": "simdjson"}


def load_renderer():
    spec = importlib.util.spec_from_file_location("latex_plot", ROOT / "latex_plot.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def chart(groups, labels, unit, metric, figure, tools, theme, repeats, single=False):
    return dict(groups=groups, labels=labels, unit=unit, metric=metric, repeats=repeats, higher_better=False,
                description="", settings="", tools=tools, footer="; ".join(tools), bars=single,
                figure=figure, theme=theme, sources={}, log=False, title=["", ""], ylabel=unit)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("run", type=Path)
    parser.add_argument("--canvas", choices=["16:9", "1:1"], default="16:9")
    parser.add_argument("--theme", choices=["light", "dark"], default="light")
    args = parser.parse_args()
    run = args.run
    meta = json.loads((run / "run.json").read_text())
    summary = json.loads((run / "summary.json").read_text())
    tools = ["clang 18.1.3", "lld 18.1.3", "SQLite 3.55.0", "simdjson 5.4.1"]

    builds = defaultdict(lambda: defaultdict(float))
    with (run / "builds.csv").open() as f:
        for row in csv.DictReader(f):
            builds[(row["project"], row["setting"])][int(row["block"])] += int(row["wall_ns"]) / 1e9
    runs = defaultdict(list)
    with (run / "runtime.csv").open() as f:
        for row in csv.DictReader(f):
            runs[(row["project"], row["setting"])].append(int(row["wall_ns"]) / 1e9)

    lp = load_renderer()
    suffix = "" if args.canvas == "16:9" else "-" + args.canvas.replace(":", "x")
    out = run / "figures" / (args.theme + suffix)
    out.mkdir(parents=True, exist_ok=True)
    figures = []

    for project in ("sqlite", "simdjson"):
        lang = LANG[project]
        keys = {s: f"{lang}_{s}" for s in ORDER}
        labels = {keys[s]: LABELS[s] for s in ORDER}
        order = [keys[s] for s in ORDER]
        extra = {s: summary[f"{project}/{s}"]["vs_baseline"]["extra_build_s"]["median"] for s in ORDER[1:]}
        worst = max(extra, key=extra.get)
        figures.append((f"{project}-build", chart(
            {keys[s]: list(builds[(project, s)].values()) for s in ORDER}, labels, "s", "build",
            dict(kind="bars", canvas=args.canvas, order=order, best_chip="BASELINE",
                 kicker=f"Build triangle · {NAME[project]} build time",
                 headline=f"{LABELS[worst]} adds {extra[worst]:.1f} s to every build",
                 subtitle=f"Clean build of {NAME[project]} and its benchmark · median of {meta['blocks']} builds per setting",
                 caption="seconds · lower is better · bars show the median of 5 clean builds"),
            tools, args.theme, meta["blocks"])))
        change = {s: summary[f"{project}/{s}"]["vs_baseline"]["runtime_change_pct"] for s in ORDER[1:]}
        best = min(change, key=change.get)
        figures.append((f"{project}-runtime", chart(
            {keys[s]: runs[(project, s)] for s in ORDER}, labels, "s", "process",
            dict(kind="bars", canvas=args.canvas, order=order, best_chip="BASELINE",
                 kicker=f"Build triangle · {NAME[project]} run time",
                 headline=f"At best {-change[best]:.1f}% faster to run",
                 subtitle=("speedtest1, in-memory database, size 50" if project == "sqlite"
                           else "Parse twitter.json 10,000 times") + f" · median of {meta['runtime_rounds']} runs",
                 caption="seconds · lower is better · bars show the median of 30 runs"),
            tools, args.theme, meta["runtime_rounds"])))

    # where SQLite's build time goes, per setting
    phases = {s: summary[f"sqlite/{s}"]["phases_s"] for s in ORDER}
    link_share = {s: phases[s]["link"] / sum(phases[s].values()) for s in ORDER}
    figures.append(("sqlite-phases", chart(
        {f"c_{s}": [sum(phases[s].values())] for s in ORDER}, {f"c_{s}": LABELS[s] for s in ORDER}, "s", "build",
        dict(kind="stacked", canvas=args.canvas, order=[f"c_{s}" for s in ORDER],
             parts={f"c_{s}": [phases[s]["frontend"], phases[s]["optimize_and_codegen"], phases[s]["link"]] for s in ORDER},
             part_labels=["parse and check", "optimize and generate code", "link"],
             part_colours=["94A3B8", "2563EB", "EA580C"],
             kicker="Build triangle · where SQLite's build time goes",
             headline="LTO moves half the build into the link" if min(link_share["thinlto"], link_share["fulllto"]) >= 0.5
             else f"LTO moves {100 * min(link_share['thinlto'], link_share['fulllto']):.0f}% of the build into the link",
             subtitle="Median of 5 clean builds · split from clang -ftime-trace",
             caption="seconds"),
        tools, args.theme, meta["blocks"], single=True)))

    # binary size per project (spare figures)
    for project in ("sqlite", "simdjson"):
        lang = LANG[project]
        keys = {st: f"{lang}_{st}" for st in ORDER}
        pct = {st: summary[f"{project}/{st}"]["vs_baseline"]["size_change_pct"] for st in ORDER[1:]}
        big = max(pct, key=lambda st: abs(pct[st]))
        word = "bigger" if pct[big] > 0 else "smaller"
        figures.append((f"{project}-size", chart(
            {keys[st]: [summary[f"{project}/{st}"]["stripped_bytes"] / 1024] for st in ORDER},
            {keys[st]: LABELS[st] for st in ORDER}, "KiB", "size",
            dict(kind="bars", canvas=args.canvas, order=[keys[st] for st in ORDER], best_chip="BASELINE",
                 kicker=f"Build triangle · {NAME[project]} binary size",
                 headline=f"{LABELS[big]} makes {NAME[project]} {abs(pct[big]):.0f}% {word}",
                 subtitle=f"Stripped binary of {NAME[project]} and its benchmark",
                 caption="kibibytes (KiB) · lower is smaller · tags compare with -O2"),
            tools, args.theme, 1, single=True)))

    for name, c in figures:
        for path in lp.render(c, out / name, ["jpg", "svg"], style="brand"):
            print(path)


if __name__ == "__main__":
    main()
