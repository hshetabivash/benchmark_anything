"""Render a saved run as a pgfplots chart: .tex -> .pdf -> .svg / .png / .jpg.

Needs pdflatex with the pgfplots and standalone packages, and pdftocairo
(from poppler-utils) for every format other than pdf and tex.

Styles:
- ranked: one row per variant, fastest (smallest median) on top, each run a
  dot, the median a vertical line with its value printed at the right.
  Single-value metrics (such as executable size) are drawn as bars.
- columns: one column per variant in the run's order, dots and a median bar.
"""
from pathlib import Path
import math
import shutil
import statistics
import subprocess
import tempfile

FORMATS = ("svg", "jpg", "png", "pdf", "tex")
DPI = 300

# Okabe-Ito colours, which stay distinguishable for colour-blind readers.
LANGUAGE_COLOURS = {"c": "0072B2", "cpp": "CC79A7", "rust": "D55E00", "python": "009E73"}
DEFAULT_COLOUR = "2563A5"

_SPECIAL = {
    "\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#",
    "_": r"\_", "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}",
    "·": r"\textperiodcentered{}", "µ": r"$\mu$",
}

PREAMBLE = r"""\documentclass[border=10pt]{standalone}
\usepackage[T1]{fontenc}
\usepackage{lmodern}
\renewcommand*\familydefault{\sfdefault}
\usepackage{pgfplots}
\pgfplotsset{compat=1.18}
"""


def escape(text):
    return "".join(_SPECIAL.get(char, char) for char in str(text))


def colour(name):
    return LANGUAGE_COLOURS.get(name.split("_")[0], DEFAULT_COLOUR)


def number(value):
    """Short human formatting: 3 significant figures, no exponent."""
    if value == 0:
        return "0"
    digits = max(0, 2 - int(math.floor(math.log10(abs(value)))))
    return f"{value:,.{digits}f}"


def _colours(names):
    return "\n".join(rf"\definecolor{{v{i}}}{{HTML}}{{{colour(name)}}}" for i, name in enumerate(names))


def _footer(chart, width):
    return (rf"\node[anchor=north west, font=\scriptsize, text=black!55, text width={width}, align=left]"
            rf" at ([yshift=-4pt]current axis.outer south west) {{{escape(chart['footer'])}}};")


def columns_document(chart):
    groups = chart["groups"]
    names = list(groups)
    dots, medians = [], []
    for x, name in enumerate(names):
        points = " ".join(f"({x},{value:.6g})" for value in groups[name])
        dots.append(rf"\addplot[only marks, mark=*, mark size=2.2pt, mark options={{draw=v{x}, fill=v{x}, opacity=0.45}}] coordinates {{{points}}};")
        median = statistics.median(groups[name])
        medians.append(rf"\addplot[black, line width=1.4pt] coordinates {{({x - 0.25},{median:.6g}) ({x + 0.25},{median:.6g})}};")
    title = r" \\ ".join(escape(line) for line in chart["title"])
    labels = ",".join("{" + escape(chart["labels"][name]) + "}" for name in names)
    return PREAMBLE + _colours(names) + rf"""
\begin{{document}}
\begin{{tikzpicture}}
\begin{{axis}}[
  width=13cm, height=7.5cm,
  xmin=-0.6, xmax={len(names) - 0.4}, {"ymode=log, log ticks with fixed point," if chart["log"] else "ymin=0,"}
  xtick={{{",".join(str(x) for x in range(len(names)))}}}, xticklabels={{{labels}}},
  ylabel={{{escape(chart["ylabel"])}}},
  title={{{title}}}, title style={{align=center, font=\small}},
  ymajorgrids, grid style={{black!12}}, axis line style={{black!60}},
  tick style={{black!60}}, scaled y ticks=false,
  tick label style={{/pgf/number format/assume math mode=true}},
  yticklabel style={{/pgf/number format/fixed}},
  xticklabel style={{text height=1.6ex, text depth=0.3ex}},
]
{chr(10).join(dots)}
{chr(10).join(medians)}
\end{{axis}}
{_footer(chart, "13cm")}
\end{{tikzpicture}}
\end{{document}}
"""


def ranked_document(chart):
    groups = chart["groups"]
    medians = {name: statistics.median(values) for name, values in groups.items()}
    names = sorted(groups, key=medians.get)
    unit, log, bars = chart["unit"], chart["log"], chart["bars"]
    values = [v for name in names for v in groups[name]]
    low, high = min(values), max(values)
    ticks = ""
    if log:
        xmin, xmax = low / 1.6, high * 1.6
        steps = [m * 10 ** e for e in range(math.floor(math.log10(xmin)), math.ceil(math.log10(xmax)) + 1)
                 for m in (1, 2, 5)]
        ticks = "xtick={" + ",".join(f"{t:g}" for t in steps if xmin <= t <= xmax) + "},"
    else:
        xmin, xmax = 0, high * 1.08
    body = []
    for row, name in enumerate(names):
        c = f"v{row}"
        median = medians[name]
        if bars:
            body.append(rf"\fill[{c}, fill opacity=0.85] (axis cs:{xmin:.6g},{row - 0.32}) rectangle (axis cs:{median:.6g},{row + 0.32});")
        else:
            # Deterministic vertical spread so overlapping runs stay visible.
            ordered = sorted(groups[name])
            points = " ".join(f"({v:.6g},{row + ((i * 0.618034) % 1 - 0.5) * 0.5:.4f})"
                              for i, v in enumerate(ordered))
            body.append(rf"\addplot[only marks, mark=*, mark size=1.6pt, mark options={{draw={c}, fill={c}, opacity=0.28}}] coordinates {{{points}}};")
            body.append(rf"\draw[black, line width=1.6pt] (axis cs:{median:.6g},{row - 0.36}) -- (axis cs:{median:.6g},{row + 0.36});")
        body.append(rf"\node[anchor=west, font=\small\bfseries, text={c}!70!black] at (axis cs:{xmax:.6g},{row}) {{{escape(number(median))} {escape(unit)}}};")
    fastest = medians[names[0]]
    ratios = []
    for row, name in enumerate(names[1:], start=1):
        ratio = medians[name] / fastest if fastest else float("inf")
        ratios.append(rf"\node[anchor=north west, font=\scriptsize, text=black!55] at (axis cs:{xmax:.6g},{row + 0.12}) {{{ratio:.1f}$\times$ {escape(chart['labels'][names[0]])}}};")
    title = r" \\ ".join(escape(line) for line in chart["title"])
    labels = ",".join("{" + escape(chart["labels"][name]) + "}" for name in names)
    height = 1.15 * len(names) + 2.2
    return PREAMBLE + _colours(names) + rf"""
\begin{{document}}
\begin{{tikzpicture}}
\begin{{axis}}[
  width=13cm, height={height:.2f}cm, clip=false, {"xmode=log, log ticks with fixed point," if log else ""}
  xmin={xmin:.6g}, xmax={xmax:.6g}, {ticks}
  ymin=-0.6, ymax={len(names) - 0.4}, y dir=reverse,
  ytick={{{",".join(str(i) for i in range(len(names)))}}}, yticklabels={{{labels}}},
  yticklabel style={{font=\small\bfseries, text height=1.6ex, text depth=0.3ex}},
  xlabel={{{escape(chart["ylabel"])}{", log scale" if log else ""}}},
  xlabel style={{font=\small, text=black!70}},
  title={{{title}}}, title style={{align=center, font=\small}},
  xmajorgrids, grid style={{black!10}}, axis line style={{black!45}},
  tick style={{black!45}}, major tick length=0pt, scaled x ticks=false,
  tick label style={{/pgf/number format/assume math mode=true}},
  xticklabel style={{/pgf/number format/fixed, font=\small, text=black!70}},
  axis x line*=bottom, axis y line*=left, y axis line style={{draw=none}},
]
{chr(10).join(body)}
{chr(10).join(ratios)}
\end{{axis}}
{_footer(chart, "15cm")}
\end{{tikzpicture}}
\end{{document}}
"""


def _require(tool, package):
    if not shutil.which(tool):
        raise OSError(f"LaTeX charts need {tool} on PATH ({package})")


def render(chart, stem, formats=("svg", "jpg"), style="ranked"):
    """Write stem.<format> for each requested format and return the paths."""
    stem = Path(stem)
    unknown = set(formats) - set(FORMATS)
    if unknown:
        raise ValueError(f"Unknown formats {sorted(unknown)}; choose from {', '.join(FORMATS)}")
    source = ranked_document(chart) if style == "ranked" else columns_document(chart)
    written = []
    if "tex" in formats:
        stem.with_suffix(".tex").write_text(source)
        written.append(stem.with_suffix(".tex"))
    images = [fmt for fmt in formats if fmt != "tex"]
    if not images:
        return written
    _require("pdflatex", "TeX Live with pgfplots and standalone")
    if set(images) - {"pdf"}:
        _require("pdftocairo", "poppler-utils")
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "chart.tex").write_text(source)
        result = subprocess.run(
            ["pdflatex", "-interaction=nonstopmode", "-halt-on-error", "chart.tex"],
            cwd=work, capture_output=True, text=True)
        if result.returncode != 0:
            log = (work / "chart.log").read_text(errors="replace") if (work / "chart.log").exists() else result.stdout
            errors = [line for line in log.splitlines() if line.startswith("!")]
            raise ValueError("pdflatex failed: " + ("; ".join(errors[:3]) or "see chart.log"))
        pdf = work / "chart.pdf"
        for fmt in images:
            dest = stem.with_suffix("." + fmt)
            if fmt == "pdf":
                shutil.copyfile(pdf, dest)
            elif fmt == "svg":
                subprocess.run(["pdftocairo", "-svg", str(pdf), str(dest)], check=True)
            else:
                flag = ["-jpeg", "-jpegopt", "quality=95"] if fmt == "jpg" else ["-png"]
                subprocess.run(["pdftocairo", *flag, "-r", str(DPI), "-singlefile",
                                str(pdf), str(stem)], check=True)
            written.append(dest)
    return written
