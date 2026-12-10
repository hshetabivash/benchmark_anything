"""Render the TypeScript 7 infographics: python3 figures.py results/<run id>

Reads summary.json (analyze.py) and writes figures/ in the run folder:
  01-claim-vs-measured   speed-up per project against Microsoft's 8–12×, and peak memory
  02-rewrite-vs-threads  the speed-up split into the rewrite alone and the threads on top
Each as PDF, SVG and a 2400 px JPG. Same frame and colours as the other
Benchmark Anything figures; the icons are drawn in TikZ.
"""
import json
import math
import statistics
from pathlib import Path
import subprocess
import sys

PREAMBLE = r"""\documentclass[border=0pt]{standalone}
\usepackage[T1]{fontenc}
\usepackage{textcomp}
\usepackage[scaled=1]{helvet}
\renewcommand*\familydefault{\sfdefault}
\renewcommand\ttdefault{txtt}
\usepackage{tikz}
\usetikzlibrary{calc,arrows.meta}
\hyphenpenalty=10000 \exhyphenpenalty=10000 \frenchspacing
\definecolor{bg}{HTML}{FFFFFF}
\definecolor{footer}{HTML}{F1F5F9}
\definecolor{fg}{HTML}{0F172A}
\definecolor{muted}{HTML}{64748B}
\definecolor{grid}{HTML}{E2E8F0}
\definecolor{accent}{HTML}{0891B2}
\definecolor{ts}{HTML}{3178C6}
\definecolor{thr}{HTML}{EA580C}
\definecolor{good}{HTML}{16A34A}
\definecolor{bad}{HTML}{DC2626}
\definecolor{claim}{HTML}{FEF3C7}
\definecolor{claimtext}{HTML}{B45309}
\tikzset{
  colhead/.style={anchor=west, inner sep=0, text=accent, font=\fontsize{9.5}{11}\selectfont\bfseries},
  rowname/.style={anchor=west, inner sep=0, text=fg, font=\fontsize{11.5}{13}\selectfont\bfseries},
  small/.style={anchor=west, inner sep=0, text=muted, font=\fontsize{8.5}{10}\selectfont},
  val/.style={inner sep=0, text=fg, font=\fontsize{12}{14}\selectfont\bfseries},
  tick/.style={inner sep=0, text=muted, font=\fontsize{8.5}{10}\selectfont},
}
% icons: \stopwatch{x}{y}, \memchip{x}{y}, \files{x}{y}, \cpuchip{x}{y}
\newcommand\stopwatch[2]{\begin{scope}[shift={(#1,#2)}]
  \draw[accent, line width=1.1pt] (0,0) circle (0.17);
  \fill[accent] (-0.05,0.2) rectangle (0.05,0.27); \fill[accent] (-0.09,0.26) rectangle (0.09,0.3);
  \draw[accent, line width=1.1pt, line cap=round] (0,0) -- (0.08,0.09);
  \draw[accent, line width=1.1pt, line cap=round] (0.15,0.16) -- (0.2,0.21);
\end{scope}}
\newcommand\memchip[2]{\begin{scope}[shift={(#1,#2)}]
  \draw[accent, line width=1.1pt, rounded corners=1pt] (-0.25,-0.1) rectangle (0.25,0.13);
  \foreach \i in {-0.15,-0.05,0.05,0.15} \fill[accent] (\i-0.025,-0.2) rectangle (\i+0.025,-0.1);
  \foreach \i in {-0.12,0,0.12} \fill[accent] (\i-0.035,-0.03) rectangle (\i+0.035,0.06);
\end{scope}}
\newcommand\files[2]{\begin{scope}[shift={(#1,#2)}, scale=0.9]
  \draw[muted, line width=0.6pt, fill=bg] (0.05,0.05) -- (0.05,0.27) -- (0.21,0.27) -- (0.21,0.05) -- cycle;
  \draw[muted, line width=0.6pt, fill=bg] (0,0) -- (0,0.22) -- (0.11,0.22) -- (0.16,0.17) -- (0.16,0) -- cycle;
\end{scope}}
\newcommand\cpuchip[2]{\begin{scope}[shift={(#1,#2)}]
  \draw[ts, line width=1.1pt, rounded corners=1pt] (-0.14,-0.14) rectangle (0.14,0.14);
  \fill[ts] (-0.06,-0.06) rectangle (0.06,0.06);
  \foreach \i in {-0.07,0,0.07} {\draw[ts, line width=0.8pt] (\i,0.14) -- (\i,0.21); \draw[ts, line width=0.8pt] (\i,-0.14) -- (\i,-0.21);
    \draw[ts, line width=0.8pt] (0.14,\i) -- (0.21,\i); \draw[ts, line width=0.8pt] (-0.14,\i) -- (-0.21,\i);}
\end{scope}}
\newcommand\threads[2]{\begin{scope}[shift={(#1,#2)}]
  \foreach \y in {-0.12,0,0.12} \draw[thr, line width=1.3pt, line cap=round, -{Latex[length=1.1mm]}] (-0.2,\y) -- (0.2,\y);
\end{scope}}
"""

FRAME_TOP = r"""\begin{document}
\begin{tikzpicture}[x=1cm, y=1cm]
\useasboundingbox (0,0) rectangle (16,9);
\fill[bg] (0,0) rectangle (16,9);
\fill[accent] (0.8,8.21) rectangle (0.94,8.55);
\node[anchor=west, text=accent, font=\fontsize{11}{13}\selectfont\bfseries] at (1.1,8.38) {%(kicker)s};
\node[anchor=north west, inner sep=0, text=fg, font=\fontsize{19}{23}\selectfont\bfseries] at (0.8,7.9) {%(headline)s};
\node[anchor=north west, inner sep=0, text=muted, font=\fontsize{10.5}{13}\selectfont] at (0.8,7.2) {%(subtitle)s};
"""

FRAME_BOTTOM = r"""\node[anchor=west, inner sep=0, text=muted, font=\fontsize{8.5}{10}\selectfont] at (0.8,1.12) {%(note)s};
\fill[footer] (0,0) rectangle (16,0.72);
\node[anchor=west, text=muted, font=\fontsize{9.5}{11}\selectfont] at (0.8,0.36) {%(tools)s};
\node[anchor=east, text=fg, font=\fontsize{12}{14}\selectfont\bfseries] (brand) at (15.2,0.36) {@latentlambda};
\foreach \k/\h in {0/0.16, 1/0.26, 2/0.36} \fill[accent] ([xshift={-0.62cm + \k*0.17cm}, yshift=-0.18cm]brand.west) rectangle +(0.11,\h);
\end{tikzpicture}
\end{document}
"""

LABEL = {"ky": "ky", "playwright": "Playwright", "bluesky": "Bluesky", "sentry": "Sentry"}
ORDER = ["ky", "playwright", "bluesky", "sentry"]


def files_label(n):
    return f"{n:,} files" if n < 10000 else f"{n / 1000:.0f}k files"


def fmt(x):
    return f"{x:.1f}" + r"\texttimes "


def claim_vs_measured(s):
    p = s["projects"]
    lo, hi = s["microsoft_claim"]
    x0, x1, vmax = 3.3, 9.3, 12.0
    X = lambda v: x0 + (v - 1) / (vmax - 1) * (x1 - x0)
    rows = [name for name in ORDER if name in p]
    ys = [5.35, 4.42, 3.49, 2.56]
    speed = [p[n]["full"]["speedup"] for n in rows]
    ms_rows = [n for n in rows if "microsoft" in p[n]]
    ms_measured = [p[n]["full"]["speedup"] for n in ms_rows]
    b = []
    # speed panel
    b.append(r"\stopwatch{0.97}{6.22}")
    b.append(r"\node[colhead] at (1.35,6.25) {SPEED-UP OVER TYPESCRIPT 6};")
    b.append(rf"\fill[claim] ({X(lo):.3f},1.98) rectangle ({X(hi):.3f},5.95);")
    b.append(rf"\node[inner sep=0, text=claimtext, font=\fontsize{{9}}{{11}}\selectfont\bfseries] at ({(X(lo) + X(hi)) / 2:.3f},5.72) {{Microsoft: {lo}--{hi}\texttimes }};")
    for v in (1, 4, 8, 12):
        b.append(rf"\draw[grid, line width=0.6pt] ({X(v):.3f},1.98) -- ({X(v):.3f},5.5);")
        b.append(rf"\node[tick, anchor=north] at ({X(v):.3f},1.9) {{{v}\texttimes }};")
    for n, y in zip(rows, ys):
        q = p[n]
        b.append(rf"\node[rowname] at (0.8,{y + 0.13:.2f}) {{{LABEL[n]}}};")
        b.append(rf"\files{{0.8}}{{{y - 0.42:.2f}}}")
        extra = "" if "microsoft" in q else r" \textperiodcentered{} not in Microsoft's table"
        b.append(rf"\node[small] at (1.08,{y - 0.3:.2f}) {{{files_label(q['files'])}{extra}}};")
        m = q["full"]["speedup"]
        if "microsoft" in q:
            t = q["microsoft"]["speedup"]
            b.append(rf"\draw[muted, line width=0.9pt, dash pattern=on 2pt off 2pt] ({X(m) + 0.13:.3f},{y:.2f}) -- ({X(t) - 0.13:.3f},{y:.2f});")
            b.append(rf"\draw[claimtext, line width=1.4pt, fill=bg] ({X(t):.3f},{y:.2f}) circle (0.12);")
            b.append(rf"\node[inner sep=0, anchor=west, text=claimtext, font=\fontsize{{9}}{{11}}\selectfont\bfseries] at ({X(t) + 0.22:.3f},{y:.2f}) {{{fmt(t)}}};")
        b.append(rf"\fill[ts] ({X(1):.3f},{y - 0.05:.2f}) rectangle ({X(m):.3f},{y + 0.05:.2f});")
        b.append(rf"\fill[ts] ({X(m):.3f},{y:.2f}) circle (0.13);")
        b.append(rf"\node[val, anchor=east] at ({X(m) - 0.22:.3f},{y + 0.3:.2f}) {{{fmt(m)}}};")
    # memory panel
    mx, scale = 12.9, 2.2  # centre line, cm per 100 %
    mlo, mhi = s["microsoft_memory_change"]
    b.append(r"\draw[grid, line width=0.8pt] (9.85,6.35) -- (9.85,1.75);")
    b.append(r"\memchip{10.42}{6.24}")
    b.append(r"\node[colhead] at (10.83,6.25) {PEAK MEMORY VS TS6};")
    b.append(rf"\fill[claim] ({mx + mlo * scale:.3f},1.98) rectangle ({mx + mhi * scale:.3f},5.95);")
    b.append(rf"\node[inner sep=0, text=claimtext, font=\fontsize{{8.5}}{{10}}\selectfont\bfseries, ] at ({mx - 0.25:.3f},5.72) {{Microsoft: {round(-mhi * 100)}--{round(-mlo * 100)}\% less}};")
    b.append(rf"\draw[muted, line width=0.8pt] ({mx},1.98) -- ({mx},5.5);")
    for v in (-0.5, 0.5):
        b.append(rf"\node[tick, anchor=north] at ({mx + v * scale:.3f},1.9) {{{'+' if v > 0 else '\\textminus{}'}{abs(round(v * 100))}\%}};")
        b.append(rf"\draw[grid, line width=0.6pt] ({mx + v * scale:.3f},1.98) -- ({mx + v * scale:.3f},5.5);")
    b.append(rf"\node[tick, anchor=north] at ({mx},1.9) {{0}};")
    for n, y in zip(rows, ys):
        c = p[n]["full"]["memory_change"]
        colour = "good" if c < 0 else "bad"
        b.append(rf"\fill[{colour}, rounded corners=1.5pt] ({mx},{y - 0.17:.2f}) rectangle ({mx + c * scale:.3f},{y + 0.17:.2f});")
        sign = "+" if c > 0 else "\\textminus{}"
        anchor, dx = ("west", 0.12) if c > 0 else ("east", -0.12)
        b.append(rf"\node[inner sep=0, anchor={anchor}, text={colour}, font=\fontsize{{11}}{{13}}\selectfont\bfseries] at ({mx + c * scale + dx:.3f},{y:.2f}) {{{sign}{abs(round(c * 100))}\%}};")
    # legend: what each colour means
    b.append(r"\fill[ts] (0.95,1.2) circle (0.12);")
    b.append(r"\node[rowname, font=\fontsize{9.5}{11}\selectfont\bfseries, text=ts] at (1.17,1.2) {TypeScript 7, measured here};")
    b.append(r"\draw[claimtext, line width=1.4pt, fill=bg] (6.75,1.2) circle (0.11);")
    b.append(r"\node[rowname, font=\fontsize{9.5}{11}\selectfont\bfseries, text=claimtext] at (6.97,1.2) {Microsoft's own table};")
    b.append(rf"\node[rowname, anchor=east, font=\fontsize{{9.5}}{{11}}\selectfont\bfseries, text=good] at ({mx - 0.15:.3f},1.2) {{less memory}};")
    b.append(rf"\node[rowname, font=\fontsize{{9.5}}{{11}}\selectfont\bfseries, text=bad] at ({mx + 0.15:.3f},1.2) {{more memory}};")
    ms_table = [p[n]["microsoft"]["speedup"] for n in ms_rows]
    head = (f"TypeScript 7 speed-up: Microsoft {round(statistics.median(ms_table))}\\texttimes , "
            f"mine {round(statistics.median(ms_measured))}\\texttimes ")
    info = dict(
        kicker="TYPESCRIPT 7",
        headline=head,
        subtitle=r"\texttt{tsc -{}-noEmit} on real projects \textperiodcentered{} 4-core machine \textperiodcentered{} median of 5 paired runs",
        note="",
    )
    alt = ("Two-panel chart. Left: type-check speed-up of TypeScript 7.0.2 over TypeScript 6.0.3 on a 4-core machine, "
           "median of 5 paired runs, against Microsoft's claimed 8 to 12 times. "
           + "; ".join(f"{LABEL[n]} ({p[n]['files']} files): {p[n]['full']['speedup']:.1f}x measured"
                       + (f", {p[n]['microsoft']['speedup']:.1f}x in Microsoft's table" if 'microsoft' in p[n] else "")
                       for n in rows)
           + ". Right: change in peak memory, TypeScript 7 vs 6: "
           + "; ".join(f"{LABEL[n]} {p[n]['full']['memory_change']:+.0%}" for n in rows)
           + f". Microsoft reported {round(-mhi * 100)} to {round(-mlo * 100)} percent less memory.")
    return info, b, alt


def rewrite_vs_threads(s, cores=4):
    p = s["projects"]
    rows = [n for n in ORDER if n in p and "microsoft" in p[n]]
    x0, x1, vmax = 3.55, 14.4, 12.0
    X = lambda v: x0 + math.log(v) / math.log(vmax) * (x1 - x0)
    ys = [4.85, 3.75, 2.65]
    lo, hi = s["microsoft_claim"]
    b = []
    b.append(rf"\fill[claim] ({X(lo):.3f},1.98) rectangle ({X(hi):.3f},5.95);")
    b.append(rf"\node[inner sep=0, text=claimtext, font=\fontsize{{9}}{{11}}\selectfont\bfseries] at ({(X(lo) + X(hi)) / 2:.3f},5.72) {{Microsoft: {lo}--{hi}\texttimes }};")
    for v in (1, 2, 3, 4, 6, 8, 12):
        b.append(rf"\draw[grid, line width=0.6pt] ({X(v):.3f},1.98) -- ({X(v):.3f},5.5);")
        b.append(rf"\node[tick, anchor=north] at ({X(v):.3f},1.9) {{{v}\texttimes }};")
    # legend: title on top, what it is underneath
    b.append(r"\cpuchip{1.02}{6.22}")
    b.append(r"\node[rowname, font=\fontsize{10}{12}\selectfont\bfseries, text=ts] at (1.38,6.25) {the rewrite alone};")
    b.append(r"\node[small] at (1.38,5.88) {TS7 with \texttt{-{}-singleThreaded}};")
    b.append(r"\threads{6.62}{6.25}")
    b.append(r"\node[rowname, font=\fontsize{10}{12}\selectfont\bfseries, text=thr] at (6.98,6.25) {its threads on top};")
    b.append(r"\node[small] at (6.98,5.88) {TS7 default: 4 checkers};")
    for n, y in zip(rows, ys):
        c = p[n]["cores"][str(cores)] if str(cores) in p[n]["cores"] else p[n]["cores"][cores]
        r, t, total = c["rewrite"], c["threads"], c["speedup"]
        b.append(rf"\node[rowname] at (0.8,{y + 0.13:.2f}) {{{LABEL[n]}}};")
        b.append(rf"\files{{0.8}}{{{y - 0.42:.2f}}}")
        b.append(rf"\node[small] at (1.08,{y - 0.3:.2f}) {{{files_label(p[n]['files'])}}};")
        b.append(rf"\fill[ts, rounded corners=2pt] ({X(1):.3f},{y - 0.25:.2f}) rectangle ({X(r):.3f},{y + 0.25:.2f});")
        b.append(rf"\node[inner sep=0, text=white, font=\fontsize{{11.5}}{{13}}\selectfont\bfseries] at ({(X(1) + X(r)) / 2:.3f},{y:.2f}) {{{fmt(r)}}};")
        b.append(rf"\fill[thr, rounded corners=2pt] ({X(r) + 0.04:.3f},{y - 0.25:.2f}) rectangle ({X(total):.3f},{y + 0.25:.2f});")
        b.append(rf"\node[inner sep=0, text=white, font=\fontsize{{11.5}}{{13}}\selectfont\bfseries] at ({(X(r) + X(total)) / 2 + 0.02:.3f},{y:.2f}) {{{fmt(t)}}};")
        b.append(rf"\node[val, anchor=west] at ({X(total) + 0.15:.3f},{y:.2f}) {{= {fmt(total)}}};")
        ms = p[n]["microsoft"]["speedup"]
        b.append(rf"\draw[claimtext, line width=1.4pt, fill=bg] ({X(ms):.3f},{y:.2f}) circle (0.12);")
        b.append(rf"\node[inner sep=0, anchor=south, text=claimtext, font=\fontsize{{8.5}}{{10}}\selectfont\bfseries] at ({X(ms):.3f},{y + 0.2:.2f}) {{{fmt(ms)}}};")
    reps = 3
    b.append(r"\draw[claimtext, line width=1.4pt, fill=bg] (0.95,1.2) circle (0.11);")
    b.append(r"\node[rowname, font=\fontsize{9.5}{11}\selectfont\bfseries, text=claimtext] at (1.17,1.2) {Microsoft's own table};")
    rewrites = [p[n]["cores"][str(cores)]["rewrite"] for n in rows]
    thr = [p[n]["cores"][str(cores)]["threads"] for n in rows]
    info = dict(
        kicker="TYPESCRIPT 7",
        headline=r"Most of the gain comes from the rewrite",
        subtitle=rf"Speed-up over TS6 \textperiodcentered{{}} 4-core machine \textperiodcentered{{}} log scale: the parts multiply \textperiodcentered{{}} {reps} runs each",
        note="",
    )
    alt = ("Bar chart on a log scale: TypeScript 7.0.2's type-check speed-up over TypeScript 6.0.3 on a 4-core machine, "
           "median of 3 runs, split into the rewrite running single-threaded and the gain from its default threads. "
           + "; ".join(f"{LABEL[n]}: {p[n]['cores'][str(cores)]['rewrite']:.1f}x from the rewrite times "
                       f"{p[n]['cores'][str(cores)]['threads']:.1f}x from threads = {p[n]['cores'][str(cores)]['speedup']:.1f}x, "
                       f"against {p[n]['microsoft']['speedup']:.1f}x in Microsoft's table" for n in rows) + ".")
    return info, b, alt


def render(stem, info, body, tools):
    tex = PREAMBLE + (FRAME_TOP % info) + "\n".join(body) + "\n" + (FRAME_BOTTOM % dict(info, tools=tools))
    stem.parent.mkdir(parents=True, exist_ok=True)
    stem.with_suffix(".tex").write_text(tex)
    subprocess.run(["pdflatex", "-interaction=nonstopmode", "-halt-on-error", "-output-directory", str(stem.parent),
                    str(stem.with_suffix(".tex"))], check=True, stdout=subprocess.DEVNULL)
    subprocess.run(["pdftocairo", "-svg", str(stem.with_suffix(".pdf")), str(stem.with_suffix(".svg"))], check=True)
    subprocess.run(["pdftocairo", "-jpeg", "-jpegopt", "quality=92", "-singlefile", "-scale-to-x", "2400",
                    "-scale-to-y", "-1", str(stem.with_suffix(".pdf")), str(stem)], check=True)
    for ext in (".aux", ".log"):
        stem.with_suffix(ext).unlink(missing_ok=True)


def main():
    run = Path(sys.argv[1])
    s = json.loads((run / "summary.json").read_text())
    v = next(iter(s["projects"].values()))["versions"]
    tools = (f"TypeScript {v['ts6'].split()[-1]} \\textperiodcentered{{}} TypeScript {v['ts7'].split()[-1]} "
             f"\\textperiodcentered{{}} Node {v['node'].lstrip('v')}")
    out = run / "figures"
    for name, make in (("01-claim-vs-measured", claim_vs_measured), ("02-rewrite-vs-threads", rewrite_vs_threads)):
        info, body, alt = make(s)
        render(out / name, info, body, tools)
        (out / f"{name}.alt.txt").write_text(alt + "\n")
        print(out / f"{name}.jpg")


if __name__ == "__main__":
    main()
