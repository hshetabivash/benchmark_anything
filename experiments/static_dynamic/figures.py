"""Render the static vs dynamic figures: python3 figures.py <run> [--canvas 1:1]

Writes into <run>/figures/<theme>[-<canvas>]/. Numbers come from the run's
CSV files and summary.json (analyze.py).
"""
import argparse
import csv
from collections import defaultdict
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
C_ORDER = ["dyn_pie", "dyn_nopie", "dyn_lazy", "static", "static_pie", "musl_static"]
LABEL = {"dyn_pie": "glibc dynamic", "dyn_nopie": "dynamic, no PIE", "dyn_lazy": "dynamic, lazy",
         "static": "glibc static", "static_pie": "static PIE", "musl_static": "musl static",
         "cpp_dyn": "libstdc++ dynamic", "cpp_static_std": "libstdc++ static", "cpp_static": "fully static"}
TOOLS = ["gcc 13.3", "glibc 2.39", "musl 1.2.6", "Lua 5.5.1", "SQLite 3.55.0"]


def renderer():
    spec = importlib.util.spec_from_file_location("latex_plot", ROOT / "latex_plot.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def chart(groups, labels, unit, metric, figure, theme, repeats, single=False):
    return dict(groups=groups, labels=labels, unit=unit, metric=metric, repeats=repeats, higher_better=False,
                description="", settings="", tools=TOOLS, footer="; ".join(TOOLS), bars=single, figure=figure,
                theme=theme, sources={}, log=False, title=["", ""], ylabel=unit)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("run", type=Path)
    parser.add_argument("--canvas", choices=["16:9", "1:1"], default="16:9")
    parser.add_argument("--theme", choices=["light", "dark"], default="light")
    args = parser.parse_args()
    run, canvas = args.run, args.canvas
    meta = json.loads((run / "run.json").read_text())
    summary = json.loads((run / "summary.json").read_text())

    runtime = defaultdict(list)
    with (run / "runtime.csv").open() as f:
        for r in csv.DictReader(f):
            runtime[(r["workload"], r["variant"])].append(int(r["wall_ns"]) / 1e9)
    startup = defaultdict(list)
    with (run / "startup.csv").open() as f:
        for r in csv.DictReader(f):
            startup[(r["program"], r["variant"])].append(int(r["wall_ns"]) / 1e6)
    scaling = defaultdict(list)
    with (run / "scaling.csv").open() as f:
        for r in csv.DictReader(f):
            scaling[(int(r["libraries"]), r["kind"])].append(int(r["wall_ns"]) / 1e6)

    figures = []
    rounds = meta["runtime_rounds"]

    def runtime_figure(workload, kicker, subtitle, subject):
        change = summary["runtime"][f"{workload}/musl_static"]["change_pct"]
        headline = (f"{subject} {1 + change / 100:.1f}× slower on musl" if change >= 50
                    else f"{subject} {change:.0f}% slower on musl" if change >= 5
                    else "Every build runs at the same speed")
        return chart({v: runtime[(workload, v)] for v in C_ORDER}, {v: LABEL[v] for v in C_ORDER}, "s", "process",
                     dict(kind="bars", canvas=canvas, order=C_ORDER, best_chip="DEFAULT", kicker=kicker,
                          headline=headline, subtitle=f"{subtitle} · median of {rounds} runs",
                          caption="seconds · lower is better · tags compare with the default build"),
                     args.theme, rounds)

    figures.append(("speedtest1-runtime", runtime_figure(
        "speedtest1", "Static vs dynamic · SQLite run time", "speedtest1, in-memory database, size 50", "SQLite runs")))
    figures.append(("lua-strings-runtime", runtime_figure(
        "lua_strings", "Static vs dynamic · Lua string work", "Format, search and replace 1M strings", "Lua's string work runs")))
    figures.append(("lua-numeric-runtime", runtime_figure(
        "lua_numeric", "Static vs dynamic · Lua arithmetic", "Spectral norm, N = 800, almost no libc calls", "Lua's arithmetic runs")))

    s_rounds = meta["startup_rounds"]
    lua_start = {v: startup[("lua", v)] for v in C_ORDER}
    figures.append(("lua-startup", chart(
        lua_start, {v: LABEL[v] for v in C_ORDER}, "ms", "process",
        dict(kind="bars", canvas=canvas, order=C_ORDER, best_chip="DEFAULT",
             kicker="Static vs dynamic · Lua start-up",
             headline=f"Lua starts in {summary['startup']['lua/musl_static']['median_ms']:.2f} ms on musl",
             subtitle=f"Start, run an empty script, exit · median of {s_rounds} runs",
             caption="milliseconds · lower is better · tags compare with the default build"),
        args.theme, s_rounds)))

    # what has to be shipped: the binary plus every shared library it loads
    parts, totals = {}, {}
    for v in C_ORDER:
        s = summary["shipping"][f"lua/{v}"]
        binary = s["stripped_bytes"] / 1024 / 1024
        libs = sum(s["shared_libraries"].values()) / 1024 / 1024
        parts[v], totals[v] = [binary, libs], [binary + libs]
    figures.append(("lua-shipped", chart(
        totals, {v: LABEL[v] for v in C_ORDER}, "MiB", "size",
        dict(kind="stacked", canvas=canvas, order=C_ORDER, parts=parts,
             part_labels=["the binary", "shared libraries it loads"], part_colours=["2563EB", "94A3B8"],
             kicker="Static vs dynamic · what Lua needs on the target",
             headline=f"Static Lua ships {totals['dyn_pie'][0] / totals['static'][0]:.1f}× fewer bytes",
             subtitle="Stripped binary plus every shared library it loads, from ldd",
             caption="mebibytes (MiB)"),
        args.theme, 1, single=True)))

    # where musl's slowdown sits: by workload
    names = {"speedtest1": "SQLite speedtest1", "lua_strings": "Lua strings", "lua_alloc": "Lua allocation",
             "lua_numeric": "Lua arithmetic"}
    pct = {w: summary["runtime"][f"{w}/musl_static"]["change_pct"] for w in names}
    order = sorted(names, key=pct.get, reverse=True)
    figures.append(("musl-by-workload", chart(
        {w: [max(pct[w], 0.0)] for w in order}, {w: names[w] for w in order}, "%", "process",
        dict(kind="bars", canvas=canvas, order=order, tags=False,
             kicker="Static vs dynamic · musl's extra run time, by workload",
             headline="The slowdown follows the libc calls",
             subtitle="Extra run time of musl static vs glibc dynamic, median of paired runs",
             caption="percent slower than the default glibc build"),
        args.theme, rounds, single=True)))

    # C++: what static libstdc++ does to start-up
    cpp = ["cpp_dyn", "cpp_static_std", "cpp_static"]
    figures.append(("cpp-startup", chart(
        {v: startup[("hello_cpp", v)] for v in cpp}, {v: LABEL[v] for v in cpp}, "ms", "process",
        dict(kind="bars", canvas=canvas, order=cpp, best_chip="DEFAULT",
             kicker="Static vs dynamic · C++ hello world start-up",
             headline=f"Static libstdc++ saves {summary['startup']['hello_cpp/cpp_static_std']['saved_ms']:.1f} ms per start",
             subtitle=f"Start, print one line, exit · median of {s_rounds} runs",
             caption="milliseconds · lower is better · tags compare with the default build"),
        args.theme, s_rounds)))

    # loader cost against the number of shared libraries
    keys, groups, labels = [], {}, {}
    for n in meta["scaling"]["libraries"]:
        for kind, word in (("dyn_now", "dynamic"), ("static", "static")):
            key = f"{kind}_{n}"
            keys.append(key)
            groups[key] = scaling[(n, kind)]
            labels[key] = f"{n} {'library' if n == 1 else 'libraries'}, {word}"
    figures.append(("loader-scaling", chart(
        groups, labels, "ms", "process",
        dict(kind="bars", canvas=canvas, order=keys, best_chip="1 LIBRARY",
             colours={k: ("2563EB" if k.startswith("dyn") else "EA580C") for k in keys},
             kicker="Static vs dynamic · start-up against shared libraries",
             headline=f"200 shared libraries: {sorted(scaling[(200, 'dyn_now')])[len(scaling[(200, 'dyn_now')]) // 2]:.1f} ms to start",
             subtitle=f"A program calling one function in each of N libraries · median of {meta['scaling_rounds']} runs",
             caption="milliseconds · lower is better"),
        args.theme, meta["scaling_rounds"])))

    lp = renderer()
    suffix = "" if canvas == "16:9" else "-" + canvas.replace(":", "x")
    out = run / "figures" / (args.theme + suffix)
    out.mkdir(parents=True, exist_ok=True)
    for name, c in figures:
        for path in lp.render(c, out / name, ["jpg", "svg"], style="brand"):
            print(path)


if __name__ == "__main__":
    main()
