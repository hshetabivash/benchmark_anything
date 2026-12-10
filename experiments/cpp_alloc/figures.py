"""One chart per post: python3 figures.py results/<stamp>  ->  results/<stamp>/figures/
Uses the TypeScript 7 figures' frame (same colours, fonts, footer)."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "typescript7"))
from figures import render  # noqa: E402

TOOLS = r"g++ 13.3 \textperiodcentered{} glibc 2.39 \textperiodcentered{} 2-vCPU VM \textperiodcentered{} median of 21 rounds"


def tt(s):
    return r"\texttt{" + s.replace("_", r"\_").replace("<", r"{<}").replace(">", r"{>}") + "}"


def load(run):
    rows = json.loads((run / "summary.json").read_text())
    return {(r["build"], r["comparison"], r["variant"], r["param"]): r["median_ns"] for r in rows}


def legend_item(x, y, colour, text):
    return [rf"\fill[{colour}] ({x:.2f},{y:.2f}) circle (0.1);",
            rf"\node[rowname, font=\fontsize{{10}}{{12}}\selectfont\bfseries, text={colour}] at ({x + 0.2:.2f},{y:.2f}) {{{text}}};"]


# ---------- 1. new vs malloc: three lines over block size ----------
def fig_new_vs_malloc(m):
    sizes = [16, 64, 256, 1024, 4096, 65536, 262144, 1048576]
    names = ["16 B", "64 B", "256 B", "1 KB", "4 KB", "64 KB", "256 KB", "1 MB"]
    series = [("malloc", "ts", "malloc"), ("operator new", "thr", "operator new"), ("new char[]", "fg", "new char[]")]
    x0, x1 = 2.35, 14.5
    X = lambda i: x0 + i * (x1 - x0) / (len(sizes) - 1)
    ymax, ya, yb = 40.0, 1.95, 5.75
    Y = lambda v: ya + v / ymax * (yb - ya)
    b = []
    b.append(rf"\fill[claim] ({X(0) - 0.45:.2f},{ya:.2f}) rectangle ({(X(3) + X(4)) / 2:.2f},{yb + 0.15:.2f});")
    b.append(rf"\node[inner sep=0, text=claimtext, font=\fontsize{{9.5}}{{11}}\selectfont\bfseries] at ({(X(0) - 0.45 + (X(3) + X(4)) / 2) / 2:.2f},{yb - 0.05:.2f}) {{glibc's per-thread cache: blocks up to 1 KB}};")
    for v in (0, 10, 20, 30):
        b.append(rf"\draw[grid, line width=0.6pt] (1.75,{Y(v):.2f}) -- (14.85,{Y(v):.2f});")
        b.append(rf"\node[tick, anchor=east] at (1.65,{Y(v):.2f}) {{{v} ns}};")
    for i, n in enumerate(names):
        b.append(rf"\node[tick, anchor=north] at ({X(i):.2f},{ya - 0.12:.2f}) {{{n}}};")
    for var, col, _ in series:
        pts = " -- ".join(f"({X(i):.2f},{Y(m[('O2', 'new_vs_malloc', var, s)]):.3f})" for i, s in enumerate(sizes))
        b.append(rf"\draw[{col}, line width=1.6pt, line join=round] {pts};")
        for i, s in enumerate(sizes):
            b.append(rf"\fill[{col}] ({X(i):.2f},{Y(m[('O2', 'new_vs_malloc', var, s)]):.3f}) circle (0.07);")
    # callout in the empty lower right
    g = lambda v, sz: m[("O2", "new_vs_malloc", v, sz)]
    big = [g(v, sz) for v in ("malloc", "operator new", "new char[]") for sz in sizes[4:]]
    b.append(rf"\node[small, font=\fontsize{{10.5}}{{13}}\selectfont, anchor=north west, align=left] at (9.3,3.35) {{"
             rf"up to 1 KB: \textcolor{{ts}}{{\textbf{{{g('malloc', 1024):.1f}}}}} vs "
             rf"\textcolor{{thr}}{{\textbf{{{g('operator new', 1024):.1f}}}}} vs \textbf{{{g('new char[]', 1024):.1f}}} ns\\"
             rf"4 KB and up: {min(big):.0f}--{max(big):.0f} ns for all three}};")
    x = 2.35
    for var, col, label in series:
        b += legend_item(x, 6.35, col, tt(label))
        x += 3.4
    info = dict(kicker="C++ MEMORY", headline="Block size matters more than new vs malloc",
                subtitle="Allocate one block and free it, by block size \\textperiodcentered{} nanoseconds per pair", note="")
    small = [m[("O2", "new_vs_malloc", v, s)] for v in ("malloc", "operator new", "new char[]") for s in sizes[:4]]
    alt = ("Line chart: time to allocate and free one block, by block size from 16 bytes to 1 MB, for malloc, operator new "
           "and new char[]. Up to 1 KB: malloc about "
           f"{m[('O2', 'new_vs_malloc', 'malloc', 1024)]:.1f} ns, operator new {m[('O2', 'new_vs_malloc', 'operator new', 1024)]:.1f} ns, "
           f"new char[] {m[('O2', 'new_vs_malloc', 'new char[]', 1024)]:.1f} ns. From 4 KB up all three cost 25 to 34 ns. "
           "The shaded region up to 1 KB is served by glibc's per-thread cache.")
    return info, b, alt


# ---------- table of mini bars (posts 2, 3, 4) ----------
def bar_table(rows, cols, values, fmt, colour_of, vmax, col_title=None, cx0=6.0, cw=3.05):
    """rows: list of labels; cols: list of column labels; values[r][c]."""
    b = []
    left, top, rowh = 0.8, 5.75, 0.9
    for j, c in enumerate(cols):
        b.append(rf"\node[colhead, anchor=west] at ({cx0 + j * cw:.2f},{top + 0.55:.2f}) {{{c}}};")
    if col_title:
        b.append(rf"\node[small] at ({left:.2f},{top + 0.55:.2f}) {{{col_title}}};")
    for i, r in enumerate(rows):
        y = top - i * rowh
        b.append(rf"\draw[grid, line width=0.6pt] ({left:.2f},{y - rowh / 2:.2f}) -- (15.2,{y - rowh / 2:.2f});")
        b.append(rf"\node[rowname, font=\fontsize{{12}}{{14}}\selectfont] at ({left:.2f},{y:.2f}) {{{r}}};")
        for j in range(len(cols)):
            v = values[i][j]
            col = colour_of(i, v)
            w = max(0.06, min(v, vmax) / vmax * (cw - 1.25))
            x = cx0 + j * cw
            b.append(rf"\fill[{col}, rounded corners=1.5pt] ({x:.2f},{y - 0.16:.2f}) rectangle ({x + w:.2f},{y + 0.16:.2f});")
            b.append(rf"\node[inner sep=0, anchor=west, text={col}, font=\fontsize{{12}}{{14}}\selectfont\bfseries] at ({x + w + 0.12:.2f},{y:.2f}) {{{fmt(v)}}};")
    return b


def fig_zeroed(m):
    ns = [1024, 65536, 1048576]
    variants = ["vector<int>(n)", "new int[n]()", "malloc + memset", "calloc", "make_unique_for_overwrite"]
    vals = [[(m[("O2", "zeroed_buffer", v, n)] / m[("O2", "zeroed_buffer", "new int[n]", n)] - 1) * 100 for n in ns] for v in variants]
    b = bar_table([tt(v) for v in variants], ["4 KB", "256 KB", "4 MB"], vals,
                  lambda v: ("+" if v >= 0.5 else ("\\textminus{}" if v <= -0.5 else "")) + rf"{abs(v):.0f}\%",
                  lambda i, v: "good" if i == 4 else "thr", 70, cx0=7.3, cw=2.65)
    info = dict(kicker="C++ MEMORY", headline=rf"Zeroing memory you'll overwrite: up to +{max(max(r) for r in vals[:4]):.0f}\%",
                subtitle=r"Get n ints, write every one, free \textperiodcentered{} extra time vs an uninitialized " + tt("new int[n]"), note="")
    alt = ("Table of bars: extra time to get a buffer of ints, write every element and free it, compared with an uninitialized new int[n]. "
           + "; ".join(f"{v}: " + ", ".join(f"{s} {x:+.0f}%" for s, x in zip(['4 KB', '256 KB', '4 MB'], row)) for v, row in zip(variants, vals)) + ".")
    return info, b, alt


def fig_growth(m):
    ns = [1024, 65536, 1048576]
    variants = ["push_back", "reserve + push_back", "resize + v[i]"]
    vals = [[m[("O2", "growth", v, n)] / m[("O2", "growth", "new int[n] + p[i]", n)] for n in ns] for v in variants]
    b = bar_table([tt(v) for v in variants], ["4 KB", "256 KB", "4 MB"], vals, lambda v: f"{v:.1f}$\\times$",
                  lambda i, v: "thr" if i < 2 else "ts", 5.2)
    info = dict(kicker="C++ MEMORY", headline=tt("reserve") + " doesn't make " + tt("push_back") + " fast",
                subtitle=r"Fill n ints into a new vector, then free \textperiodcentered{} time vs filling a raw " + tt("new int[n]"), note="")
    alt = ("Table of bars: time to fill a new vector with n ints, relative to filling a raw new int[n]. "
           + "; ".join(f"{v}: " + ", ".join(f"{s} {x:.1f}x" for s, x in zip(['4 KB', '256 KB', '4 MB'], row)) for v, row in zip(variants, vals)) + ".")
    return info, b, alt


def fig_reading(m):
    builds = ["O0", "O2", "O3"]
    variants = ["vector v[i]", "vector range-for", "std::array"]
    vals = [[m[(bd, "reading", v, 65536)] / m[(bd, "reading", "raw pointer", 65536)] for bd in builds] for v in variants]
    b = bar_table([tt(v) for v in variants], ["-O0 (debug)", "-O2", "-O3"], vals,
                  lambda v: f"{v:.1f}$\\times$", lambda i, v: "good" if v < 0.8 else ("thr" if v > 1.25 else "muted"), 3.3)
    info = dict(kicker="C++ MEMORY", headline=r"At -O2, std::array reads 2$\times$ faster than vector".replace("std::array", tt("std::array")).replace(" vector", " " + tt("vector")),
                subtitle=r"Sum 65,536 ints \textperiodcentered{} time vs a raw pointer with a runtime length, same build \textperiodcentered{} 1.0$\times$ = no cost", note="")
    alt = ("Table of bars: time to sum 65,536 ints, relative to a raw pointer loop in the same build. "
           + "; ".join(f"{v}: " + ", ".join(f"{bd} {x:.1f}x" for bd, x in zip(['-O0', '-O2', '-O3'], row)) for v, row in zip(variants, vals))
           + ". vector matches the raw pointer at -O2 and -O3; std::array is about 2x faster at -O2 because its length is a compile-time constant; at -O0 vector is 1.8 to 3.1x slower.")
    return info, b, alt


def fig_small_objects(m):
    k = lambda v: m[("O2", "small_objects", v, 1000000)] / 1e6
    panels = [("BUILD 1,000,000 OBJECTS", [("one " + tt("vector<Particle>"), k("build: vector<Particle>"), "ts"),
                                           ("one " + tt("new") + " per object", k("build: vector<unique_ptr>"), "thr")]),
              ("READ ONE FIELD FROM EACH", [("one " + tt("vector<Particle>"), k("read: vector<Particle>"), "ts"),
                                            ("pointers, in allocation order", k("read: pointers in order"), "thr"),
                                            ("pointers, shuffled", k("read: pointers shuffled"), "bad")])]
    b = []
    y = 6.2
    lx, bx, scale = 0.8, 6.4, 5.4 / 45.0
    for title, bars in panels:
        b.append(rf"\node[colhead] at ({lx:.2f},{y:.2f}) {{{title}}};")
        y -= 0.62
        base = bars[0][1]
        for label, v, col in bars:
            b.append(rf"\node[rowname, font=\fontsize{{12}}{{14}}\selectfont] at ({lx:.2f},{y:.2f}) {{{label}}};")
            w = max(0.05, v * scale)
            b.append(rf"\fill[{col}, rounded corners=1.5pt] ({bx:.2f},{y - 0.17:.2f}) rectangle ({bx + w:.2f},{y + 0.17:.2f});")
            ratio = "" if v == base else rf" \textperiodcentered{{}} {v / base:.1f}$\times$"
            b.append(rf"\node[inner sep=0, anchor=west, text={col}, font=\fontsize{{12}}{{14}}\selectfont\bfseries] at ({bx + w + 0.12:.2f},{y:.2f}) {{{v:.1f} ms{ratio}}};")
            y -= 0.62
        y -= 0.3
    bb = k("build: vector<unique_ptr>") / k("build: vector<Particle>")
    info = dict(kicker="C++ MEMORY", headline=rf"One new per object: {bb:.1f}$\times$ slower to build".replace(" new ", " " + tt("new") + " "),
                subtitle=r"1,000,000 objects of 32 bytes (4 doubles) \textperiodcentered{} build = allocate, fill, free", note="")
    alt = (f"Bar chart in milliseconds. Building 1,000,000 32-byte objects: one vector<Particle> {k('build: vector<Particle>'):.1f} ms, "
           f"one new per object {k('build: vector<unique_ptr>'):.1f} ms. Reading one field from each: vector<Particle> {k('read: vector<Particle>'):.1f} ms, "
           f"pointers in allocation order {k('read: pointers in order'):.1f} ms, pointers shuffled {k('read: pointers shuffled'):.1f} ms.")
    return info, b, alt


def fig_cheatsheet(m):
    z = m[("O2", "zeroed_buffer", "vector<int>(n)", 1048576)] / m[("O2", "zeroed_buffer", "new int[n]", 1048576)]
    g = [m[("O2", "growth", "reserve + push_back", n)] / m[("O2", "growth", "new int[n] + p[i]", n)] for n in (1024, 65536, 1048576)]
    so = m[("O2", "small_objects", "build: vector<unique_ptr>", 1000000)] / m[("O2", "small_objects", "build: vector<Particle>", 1000000)]
    rd = m[("O2", "reading", "raw pointer", 65536)] / m[("O2", "reading", "std::array", 65536)]
    o0 = m[("O0", "reading", "vector range-for", 65536)] / m[("O0", "reading", "raw pointer", 65536)]
    nm = m[("O2", "new_vs_malloc", "operator new", 1024)] - m[("O2", "new_vs_malloc", "malloc", 1024)]
    gp = [m[("O2", "growth", "push_back", n)] / m[("O2", "growth", "new int[n] + p[i]", n)] for n in (1024, 65536, 1048576)]
    rows = [
        ("many objects of one type", tt("vector<T>"), tt("new") + rf" each: {so:.1f}$\times$ slower build"),
        ("a size known up front", tt("resize") + " + index", tt("push_back") + rf": {min(g):.1f}--{max(gp):.1f}$\times$ slower"),
        ("a buffer you'll overwrite", tt("make_unique_for_overwrite"), rf"zeroing: +{(z - 1) * 100:.0f}\% at 4 MB"),
        ("a small fixed length", tt("std::array"), rf"{rd:.1f}$\times$ faster reads at -O2"),
        ("hot loops in debug builds", "an index or a raw pointer", rf"range-for {o0:.1f}$\times$ slower at -O0"),
        (tt("new") + " vs " + tt("malloc"), "either one", rf"{nm:.1f} ns apart"),
    ]
    b = []
    xs = (0.8, 5.35, 10.35)
    for x, h in zip(xs, ("IF YOU HAVE", "REACH FOR", "MEASURED")):
        b.append(rf"\node[colhead] at ({x:.2f},6.35) {{{h}}};")
    y = 5.75
    for a, c, d in rows:
        b.append(rf"\node[rowname, font=\fontsize{{10.5}}{{12.5}}\selectfont] at ({xs[0]:.2f},{y:.2f}) {{{a}}};")
        b.append(rf"\node[rowname, font=\fontsize{{10.5}}{{12.5}}\selectfont\bfseries, text=ts] at ({xs[1]:.2f},{y:.2f}) {{{c}}};")
        b.append(rf"\node[rowname, font=\fontsize{{10.5}}{{12.5}}\selectfont, text=muted] at ({xs[2]:.2f},{y:.2f}) {{{d}}};")
        b.append(rf"\draw[grid, line width=0.6pt] (0.8,{y - 0.4:.2f}) -- (15.2,{y - 0.4:.2f});")
        y -= 0.8
    info = dict(kicker="C++ MEMORY", headline="What to reach for, measured",
                subtitle=r"Five comparisons, one table \textperiodcentered{} g++ 13 -O2 unless noted", note="")
    alt = "Cheat sheet table with three columns, if you have, reach for, measured. " + " ".join(
        f"{a}: {c}; {d}." for a, c, d in rows).replace(r"\texttt{", "").replace("}", "").replace("{", "").replace("$\\times$", "x").replace("\\%", "%").replace("--", " to ").replace("\\_", "_")
    return info, b, alt


def main():
    run = Path(sys.argv[1])
    m = load(run)
    out = run / "figures"
    for name, make in (("1-new-vs-malloc", fig_new_vs_malloc), ("2-zeroed-buffer", fig_zeroed), ("3-growth", fig_growth),
                       ("4-reading", fig_reading), ("5-small-objects", fig_small_objects), ("6-cheat-sheet", fig_cheatsheet)):
        info, body, alt = make(m)
        render(out / name, info, body, TOOLS)
        (out / f"{name}.alt.txt").write_text(alt + "\n")
        for ext in (".tex", ".pdf"):
            (out / name).with_suffix(ext).unlink(missing_ok=True)
        print(out / f"{name}.jpg")


if __name__ == "__main__":
    main()
