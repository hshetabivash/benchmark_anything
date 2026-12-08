"""Render a saved run as a pgfplots chart: .tex -> .pdf -> .svg / .png / .jpg.

Needs pdflatex with the pgfplots and standalone packages, and pdftocairo
(from poppler-utils) for every format other than pdf and tex.

Styles:
- brand (default): a 16:9 card for posting, rendered at 2400 x 1350 px. A
  headline states the finding, each program is a bar labelled with its
  median and its ratio to the best, a thin line spans the middle 80% of
  runs, and the footer carries the toolchain and the @yab_dev mark.
  Themes: dark (default) and light.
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
    "·": r"\textperiodcentered{}", "µ": r"$\mu$", "×": r"\texttimes{}",
    "–": r"--", "—": r"---",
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


# ---------------------------------------------------------------------------
# Branded figure: a fixed 16:9 card for posting, rendered at 2400 x 1350 px.
# ---------------------------------------------------------------------------

BRAND = "@yab_dev"
CANVAS_W, CANVAS_H = 16.0, 9.0          # cm
RASTER_W, RASTER_H = 2400, 1350         # px for jpg / png

# One colour per language, tuned for each background. Every bar is also
# labelled in text, so colour is never the only way to tell rows apart.
THEMES = {
    "dark": dict(
        bg="0B1220", footer="111A2E", fg="F8FAFC", muted="94A3B8", grid="1E293B",
        chip="1E293B", accent="22D3EE",
        lang={"c": "60A5FA", "cpp": "C084FC", "rust": "FB923C", "python": "FACC15",
              "go": "2DD4BF", "zig": "F59E0B", "java": "F87171", "js": "FDE047"},
        other="A3E635", cats=["60A5FA", "FB923C", "A3E635", "C084FC", "F472B6", "2DD4BF", "FACC15", "F87171"]),
    "light": dict(
        bg="FFFFFF", footer="F1F5F9", fg="0F172A", muted="64748B", grid="E2E8F0",
        chip="E2E8F0", accent="0891B2",
        lang={"c": "2563EB", "cpp": "9333EA", "rust": "EA580C", "python": "CA8A04",
              "go": "0D9488", "zig": "D97706", "java": "DC2626", "js": "A16207"},
        other="65A30D", cats=["2563EB", "EA580C", "16A34A", "9333EA", "DB2777", "0D9488", "CA8A04", "DC2626"]),
}

KICKERS = {"process": "Whole-program time", "build": "Index build time", "lookup": "Lookup time",
           "memory": "Peak memory", "size": "Executable size"}
BEST_WORD = {"process": "FASTEST", "build": "FASTEST", "lookup": "FASTEST",
             "memory": "LOWEST", "size": "SMALLEST"}
UNIT_WORDS = {"ms": "milliseconds", "µs": "microseconds", "ns/query": "nanoseconds per query",
              "MiB": "mebibytes (MiB)", "KiB": "kibibytes (KiB)"}
DEFAULT_HEADLINES = {
    "memory": "{slowest} uses {ratio:.0f}× the memory of {fastest}",
    "size": "{slowest} is {ratio:.0f}× the size of {fastest}",
}
DEFAULT_HEADLINE = "{fastest} is fastest; {slowest} takes {ratio:.0f}× as long"


def _quantile(values, q):
    ordered = sorted(values)
    k = (len(ordered) - 1) * q
    f = math.floor(k)
    c = min(f + 1, len(ordered) - 1)
    return ordered[f] + (ordered[c] - ordered[f]) * (k - f)


def _nice_step(span, target=5):
    raw = span / target
    power = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        if m * power >= raw:
            return m * power
    return 10 * power


def _ratio_text(ratio):
    return f"{ratio:.1f}×" if ratio < 9.95 else f"{ratio:.0f}×"


def _tick_text(value, step):
    decimals = max(0, -math.floor(math.log10(step))) if step < 1 else 0
    return f"{value:,.{decimals}f}"


def brand_document(chart):
    t = THEMES[chart.get("theme", "dark")]
    groups, metric, unit = chart["groups"], chart["metric"], chart["unit"]
    medians = {n: statistics.median(v) for n, v in groups.items()}
    names = sorted(groups, key=medians.get)
    figure = chart.get("figure", {})
    # The spread line is opt-in: at a glance, labelled medians read faster than whiskers.
    spread = figure.get("spread", False) and not chart["bars"] and all(len(groups[n]) >= 5 for n in names)
    low = {n: _quantile(groups[n], 0.1) for n in names} if spread else {}
    high = {n: _quantile(groups[n], 0.9) for n in names} if spread else {}
    label = chart["labels"]
    fastest, slowest = names[0], names[-1]
    ratio = medians[slowest] / medians[fastest] if medians[fastest] else float("inf")

    fields = dict(fastest=label[fastest], slowest=label[slowest], ratio=ratio,
                  fastest_value=f"{number(medians[fastest])} {unit}",
                  slowest_value=f"{number(medians[slowest])} {unit}")
    headline = figure.get("headline", DEFAULT_HEADLINES.get(metric, DEFAULT_HEADLINE)).format(**fields)
    headline = headline[:1].upper() + headline[1:]
    kicker = figure.get("kicker", KICKERS.get(metric, chart["description"]))
    if "subtitle" in figure:
        subtitle = figure["subtitle"].format(repeats=chart["repeats"])
    else:
        subtitle = chart["description"] + (f" · {chart['settings']}" if chart["settings"] else "")
        if not chart["bars"]:
            subtitle += f" · median of {chart['repeats']} runs per program"
    bars_note = "" if chart["bars"] else f" · bars show the median of {chart['repeats']} runs"
    caption = f"{UNIT_WORDS.get(unit, unit)} · lower is better{bars_note}"
    if spread:
        caption += " · thin line spans the middle 80%"
    caption = figure.get("caption", caption)

    # Colour by language when every variant names one; otherwise one colour per row.
    langs = [n.split("_")[0] for n in names]
    if all(l in t["lang"] for l in langs):
        fills = [t["lang"][l] for l in langs]
    else:
        fills = [t["cats"][i % len(t["cats"])] for i in range(len(names))]

    margin, n = 0.8, len(names)
    footer_h, plot_bottom = 0.72, 1.8
    label_x, x0, x1 = 3.65, 3.9, CANVAS_W - margin
    label_size = 15 if n <= 6 else 12 if n <= 9 else 10
    value_size = label_size + 1
    # Scale so every bar plus its value label and ratio tag fits inside the canvas.
    em_cm = lambda size: size / 72.27 * 2.54
    ends = {m: high.get(m, medians[m]) for m in names}
    values = {m: f"{number(medians[m])} {unit}" for m in names}
    chips = {m: (BEST_WORD.get(metric, "BEST") if i == 0 else _ratio_text(medians[m] / medians[fastest]))
             for i, m in enumerate(names)}
    room = {m: 0.16 + 0.6 * em_cm(value_size) * len(values[m]) + 0.18 + 0.62 * em_cm(10) * len(chips[m]) + 0.4
            for m in names}
    peak = max(ends.values()) or 1
    scale = min([(x1 - x0) * 0.75 / peak] + [(x1 - x0 - room[m]) / ends[m] for m in names if ends[m] > 0])
    X = lambda v: x0 + v * scale
    step = _nice_step((x1 - x0) / scale)
    ticks = [i * step for i in range(0, 60) if X(i * step) <= x1 + 1e-9]

    out = []
    add = out.append
    add(rf"\fill[bg] (0,0) rectangle ({CANVAS_W},{CANVAS_H});")
    y_kicker = CANVAS_H - 0.62
    add(rf"\fill[accent] ({margin},{y_kicker - 0.17}) rectangle ({margin + 0.14},{y_kicker + 0.17});")
    add(rf"\node[anchor=west, text=accent, font=\fontsize{{11}}{{13}}\selectfont\bfseries] at ({margin + 0.3},{y_kicker}) {{{escape(kicker.upper())}}};")
    # Headline and subtitle stack; TeX measures them, so wrapped lines never collide.
    add(rf"\node[anchor=north west, inner sep=0, text=fg, text width={CANVAS_W - 2 * margin}cm, align=left,"
        rf" font=\fontsize{{22}}{{26}}\selectfont\bfseries] (head) at ({margin},{y_kicker - 0.42}) {{{escape(headline)}}};")
    add(rf"\node[anchor=north west, inner sep=0, text=muted, text width={CANVAS_W - 2 * margin}cm, align=left,"
        rf" font=\fontsize{{12}}{{15}}\selectfont] (sub) at ([yshift=-0.2cm]head.south west) {{{escape(subtitle)}}};")
    # Plot area: from below the subtitle down to the scale.
    add(r"\path let \p1 = (sub.south) in \pgfextra{\pgfmathparse{\y1/28.45274 - 0.45}\xdef\plottop{\pgfmathresult}};")
    add(rf"\pgfmathsetmacro{{\pitch}}{{(\plottop - {plot_bottom}) / {n}}}")
    add(r"\pgfmathsetmacro{\barh}{min(0.62, \pitch * 0.58)}")
    for tick in ticks:
        add(rf"\draw[grid, line width=0.6pt] ({X(tick):.4f},{plot_bottom}) -- ({X(tick):.4f},\plottop);")
        add(rf"\node[anchor=north, text=muted, font=\fontsize{{10}}{{12}}\selectfont] at ({X(tick):.4f},{plot_bottom - 0.08}) {{{escape(_tick_text(tick, step))}}};")
    add(rf"\node[anchor=north west, inner sep=0, text=muted, font=\fontsize{{10}}{{12}}\selectfont] at ({x0},{plot_bottom - 0.6}) {{{escape(caption)}}};")
    for i, name in enumerate(names):
        c = f"l{i}"
        med = medians[name]
        end = max(X(med), x0 + 0.08)
        add(rf"\pgfmathsetmacro{{\rowy}}{{\plottop - \pitch * {i + 0.5}}}")
        add(rf"\node[anchor=east, text=fg, font=\fontsize{{{label_size}}}{{{label_size + 2}}}\selectfont\bfseries] at ({label_x},\rowy) {{{escape(label[name])}}};")
        add(rf"\fill[{c}, rounded corners=2.5pt] ({x0},\rowy-\barh/2) rectangle ({end:.4f},\rowy+\barh/2);")
        right = end
        if spread:
            lo, hi = X(low[name]), X(high[name])
            for colour_name, width in (("bg", 3.2), ("fg", 1.3)):
                add(rf"\draw[{colour_name}, line width={width}pt, line cap=round] ({lo:.4f},\rowy) -- ({hi:.4f},\rowy)"
                    rf" ({lo:.4f},\rowy-\barh*0.22) -- ({lo:.4f},\rowy+\barh*0.22) ({hi:.4f},\rowy-\barh*0.22) -- ({hi:.4f},\rowy+\barh*0.22);")
            right = max(right, hi)
        add(rf"\node[anchor=west, text={c}, font=\fontsize{{{value_size}}}{{{value_size + 2}}}\selectfont\bfseries] (val{i}) at ({right + 0.16:.4f},\rowy) {{{escape(values[name])}}};")
        chip_fill, chip_text = ("accent", "bg") if i == 0 else ("chip", "muted")
        add(rf"\node[anchor=west, fill={chip_fill}, text={chip_text}, rounded corners=3pt, inner xsep=5pt, inner ysep=3pt,"
            rf" font=\fontsize{{10}}{{10}}\selectfont\bfseries] at ([xshift=5pt]val{i}.east) {{{escape(chips[name])}}};")
    # Footer band: toolchain on the left, brand on the right.
    add(rf"\fill[footer] (0,0) rectangle ({CANVAS_W},{footer_h});")
    add(rf"\node[anchor=west, text=muted, font=\fontsize{{9.5}}{{11}}\selectfont] at ({margin},{footer_h / 2}) {{{escape(' · '.join(chart['tools']))}}};")
    add(rf"\node[anchor=east, text=fg, font=\fontsize{{12}}{{14}}\selectfont\bfseries] (brand) at ({CANVAS_W - margin},{footer_h / 2}) {{{escape(BRAND)}}};")
    for k, h in enumerate((0.16, 0.26, 0.36)):  # a small rising-bars mark
        add(rf"\fill[accent] ([xshift={-0.62 + k * 0.17}cm, yshift=-0.18cm]brand.west) rectangle +(0.11,{h});")

    colours = [rf"\definecolor{{{key}}}{{HTML}}{{{t[key]}}}" for key in
               ("bg", "footer", "fg", "muted", "grid", "chip", "accent")]
    colours += [rf"\definecolor{{l{i}}}{{HTML}}{{{fill}}}" for i, fill in enumerate(fills)]
    return r"""\documentclass[border=0pt]{standalone}
\usepackage[T1]{fontenc}
\usepackage[scaled=1]{helvet}
\renewcommand*\familydefault{\sfdefault}
\usepackage{tikz}
\usetikzlibrary{calc}
\hyphenpenalty=10000 \exhyphenpenalty=10000
""" + "\n".join(colours) + rf"""
\begin{{document}}
\begin{{tikzpicture}}[x=1cm, y=1cm]
\useasboundingbox (0,0) rectangle ({CANVAS_W},{CANVAS_H});
""" + "\n".join(out) + r"""
\end{tikzpicture}
\end{document}
"""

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
    documents = {"brand": brand_document, "ranked": ranked_document, "columns": columns_document}
    source = documents[style](chart)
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
                size = (["-scale-to-x", str(RASTER_W), "-scale-to-y", str(RASTER_H)]
                        if style == "brand" else ["-r", str(DPI)])
                subprocess.run(["pdftocairo", *flag, *size, "-singlefile", str(pdf), str(stem)], check=True)
            written.append(dest)
    return written
