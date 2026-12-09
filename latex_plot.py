"""Render a saved run as a pgfplots chart: .tex -> .pdf -> .svg / .png / .jpg.

Needs pdflatex with the pgfplots and standalone packages, and pdftocairo
(from poppler-utils) for every format other than pdf and tex.

Styles:
- brand (default): a 16:9 card for posting, rendered at 2400 x 1350 px. A
  headline states the finding, each program is a bar labelled with its
  median and its ratio to the best, a thin line spans the middle 80% of
  runs, and the footer carries the toolchain and the @latentlambda mark.
  Themes: light (default) and dark.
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
    "·": r"\textperiodcentered{}", "µ": r"$\mu$", "×": r"\texttimes{}", "→": r"$\rightarrow$", "\u00a0": "~",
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
    if float(value).is_integer() and abs(value) >= 1:  # counts stay whole: 17, not 17.0
        return f"{int(value):,}"
    digits = max(0, 2 - int(math.floor(math.log10(abs(value)))))
    return f"{value:,.{digits}f}"


def _colours(names):
    return "\n".join(rf"\definecolor{{v{i}}}{{HTML}}{{{colour(name)}}}" for i, name in enumerate(names))


# ---------------------------------------------------------------------------
# Branded figures: fixed 16:9 cards for posting, rendered at 2400 x 1350 px.
#
# Every card shares one frame: a kicker, a headline that states the finding, a subtitle, the plot, a scale
# caption and a footer with the toolchain and the brand mark. TeX measures the
# headline and subtitle, and the plot fills whatever height is left.
#
# Kinds of plot inside the frame:
#   bars       one bar per program, value and ratio tag at the end of each bar
#   dots       every run as a dot, white line at the median (log scale)
#   tail       median, 90th and 99th percentile per program (log scale)
#   waterfall  how one program's total builds up from other programs' medians
#   code       the programs' source side by side, syntax-coloured, each panel
#              tagged with its measured median; canvas "16:9", "4:5", "1:1", or
#              "auto" (as tall as the code needs); "columns" forces side by side
# ---------------------------------------------------------------------------

BRAND = "@latentlambda"
NBSP = "\u00a0"  # keeps a number and its unit on one line
CANVAS_W, CANVAS_H = 16.0, 9.0          # cm
RASTER_W, RASTER_H = 2400, 1350         # px for jpg / png at 16:9
CANVASES = {"16:9": 9 / 16, "4:5": 5 / 4, "1:1": 1.0}  # height / width
MARGIN = 0.8
FOOTER_H, PLOT_BOTTOM = 0.72, 1.8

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

KICKERS = {"process": "Whole-program time", "rate": "Runs per second", "build": "Index build time",
           "lookup": "Lookup time", "memory": "Peak memory", "size": "Executable size",
           "syscalls": "System calls"}
BEST_WORD = {"process": "FASTEST", "rate": "MOST", "build": "FASTEST", "lookup": "FASTEST",
             "memory": "LOWEST", "size": "SMALLEST", "syscalls": "FEWEST"}
UNIT_WORDS = {"ms": "milliseconds", "µs": "microseconds", "ns/query": "nanoseconds per query",
              "MiB": "mebibytes (MiB)", "KiB": "kibibytes (KiB)", "calls": "system calls per run",
              "runs/s": "completed runs per second"}
DEFAULT_HEADLINES = {
    "rate": "{best} completes {ratio:.0f}× as many runs per second as {worst}",
    "memory": "{worst} uses {ratio:.0f}× the memory of {best}",
    "size": "{worst} is {ratio:.0f}× the size of {best}",
    "syscalls": "{worst} makes {ratio:.0f}× the system calls of {best}",
}
DEFAULT_HEADLINE = "{best} is fastest; {worst} takes {ratio:.0f}× as long"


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


def _ratio_text(ratio, fewer=False):
    text = f"{ratio:.1f}×" if ratio < 9.95 else f"{ratio:.0f}×"
    return text + " fewer" if fewer else text


def _tick_text(value, step):
    decimals = max(0, -math.floor(math.log10(step))) if step < 1 else 0
    return f"{value:,.{decimals}f}"


def _em(size):
    """Approximate width of one bold Helvetica character at `size` pt, in cm."""
    return 0.6 * size / 72.27 * 2.54


class _Scale:
    """Maps values to x positions (cm), linear from zero or logarithmic."""

    def __init__(self, x0, x1, low, high, log):
        self.x0, self.x1, self.log = x0, x1, log
        if log:
            self.low, self.high = math.log10(low), math.log10(high)
        else:
            self.low, self.high = 0.0, high

    def __call__(self, value):
        v = math.log10(max(value, 1e-12)) if self.log else value
        return self.x0 + (v - self.low) / (self.high - self.low) * (self.x1 - self.x0)

    def ticks(self):
        if self.log:
            out = []
            for e in range(math.floor(self.low) - 1, math.ceil(self.high) + 1):
                for m in (1, 2, 5):
                    v = m * 10 ** e
                    if 10 ** self.low <= v <= 10 ** self.high:
                        out.append((v, f"{v:g}"))
            return out
        step = _nice_step(self.high)
        return [(i * step, _tick_text(i * step, step)) for i in range(0, 60) if i * step <= self.high + 1e-9]


def _row_colours(names, t):
    langs = [n.split("_")[0] for n in names]
    if all(l in t["lang"] for l in langs):
        return [t["lang"][l] for l in langs]
    return [t["cats"][i % len(t["cats"])] for i in range(len(names))]


def _fields(chart, names, medians, higher, unit):
    """Values a headline or subtitle template may use."""
    label, groups = chart["labels"], chart["groups"]
    best, worst = names[0], names[-1]
    ratio = (medians[best] / medians[worst] if higher else medians[worst] / medians[best]) \
        if medians[best] and medians[worst] else float("inf")
    fields = dict(best=label[best], worst=label[worst], fastest=label[best], slowest=label[worst],
                  ratio=ratio, repeats=chart["repeats"],
                  best_value=f"{number(medians[best])}{NBSP}{unit}", worst_value=f"{number(medians[worst])}{NBSP}{unit}",
                  fastest_value=f"{number(medians[best])}{NBSP}{unit}", slowest_value=f"{number(medians[worst])}{NBSP}{unit}")
    for name, values in groups.items():
        fields[f"value_{name}"] = f"{number(statistics.median(values))}{NBSP}{unit}"
        fields[f"min_{name}"] = f"{number(min(values))}{NBSP}{unit}"
        fields[f"max_{name}"] = f"{number(max(values))}{NBSP}{unit}"
        fields[f"num_{name}"] = number(statistics.median(values))
        if len(values) >= 5:
            fields[f"p90_{name}"] = f"{number(_quantile(values, 0.9))}{NBSP}{unit}"
            fields[f"p99_{name}"] = f"{number(_quantile(values, 0.99))}{NBSP}{unit}"
    return fields


def brand_document(chart):
    t = THEMES[chart.get("theme", "light")]
    figure = chart.get("figure", {})
    kind = figure.get("kind", "bars")
    groups, metric = chart["groups"], chart["metric"]
    unit = figure.get("unit", chart["unit"])
    higher = chart.get("higher_better", False)
    label = dict(chart["labels"])
    medians = {n: statistics.median(v) for n, v in groups.items()}
    names = sorted(groups, key=medians.get, reverse=higher)
    if figure.get("order"):  # a fixed row order, e.g. baseline first; tags then compare with the first row
        names = [n for n in figure["order"] if n in groups]
    fields = _fields(chart, names, medians, higher, unit)
    # Named groups of variants: {min_group_<name>} and {max_group_<name>} span all their runs.
    for group, members in figure.get("groups", {}).items():
        runs = [v for m in members if m in chart["groups"] for v in chart["groups"][m]]
        if runs:
            fields[f"min_group_{group}"] = f"{number(min(runs))}{NBSP}{unit}"
            fields[f"max_group_{group}"] = f"{number(max(runs))}{NBSP}{unit}"
    if "caption" in figure:
        figure = dict(figure, caption=figure["caption"].format(**fields))

    headline = figure.get("headline", DEFAULT_HEADLINES.get(metric, DEFAULT_HEADLINE)).format(**fields)
    headline = headline[:1].upper() + headline[1:]
    kicker = figure.get("kicker", KICKERS.get(metric, chart["description"]))
    if "subtitle" in figure:
        subtitle = figure["subtitle"].format(**fields)
    else:
        subtitle = chart["description"] + (f" · {chart['settings']}" if chart["settings"] else "")
        if not chart["bars"]:
            subtitle += f" · median of {chart['repeats']} runs per program"

    canvas = figure.get("canvas", "16:9")
    head_lines = max(1, math.ceil(len(headline) / 34))
    sub_lines = max(1, math.ceil(len(subtitle) / 76))
    header_height = 0.62 + 0.42 + head_lines * 0.92 + 0.2 + sub_lines * 0.53 + 0.45
    code_bottom = FOOTER_H + (0.95 if figure.get("caption") else 0.45)
    if kind == "code" and canvas == "auto":
        # As tall as the code needs at the largest font its width allows: 16:9 up to 4:5.
        H = min(CANVAS_W * CANVASES["4:5"], max(CANVAS_W * CANVASES["16:9"],
                header_height + _code_height(chart, figure) + code_bottom))
    else:
        H = CANVAS_W * CANVASES[canvas]
    out = []
    add = out.append
    add(rf"\fill[bg] (0,0) rectangle ({CANVAS_W},{H});")
    y_kicker = H - 0.62
    add(rf"\fill[accent] ({MARGIN},{y_kicker - 0.17}) rectangle ({MARGIN + 0.14},{y_kicker + 0.17});")
    add(rf"\node[anchor=west, text=accent, font=\fontsize{{11}}{{13}}\selectfont\bfseries] at ({MARGIN + 0.3},{y_kicker}) {{{escape(kicker.upper())}}};")
    add(rf"\node[anchor=north west, inner sep=0, text=fg, text width={CANVAS_W - 2 * MARGIN}cm, align=left,"
        rf" font=\fontsize{{22}}{{26}}\selectfont\bfseries] (head) at ({MARGIN},{y_kicker - 0.42}) {{{escape(headline)}}};")
    add(rf"\node[anchor=north west, inner sep=0, text=muted, text width={CANVAS_W - 2 * MARGIN}cm, align=left,"
        rf" font=\fontsize{{12}}{{15}}\selectfont] (sub) at ([yshift=-0.2cm]head.south west) {{{escape(subtitle)}}};")
    add(r"\path let \p1 = (sub.south) in \pgfextra{\pgfmathparse{\y1/28.45274 - 0.45}\xdef\plottop{\pgfmathresult}};")

    extra = []
    if kind == "code":
        # Code panels are laid out in Python from a generous estimate of where the subtitle ends.
        colours, extra = _code(add, chart, figure, t, names, medians, unit, higher, label,
                               H - header_height, code_bottom)
    else:
        body = {"bars": _bars, "dots": _dots, "tail": _tail, "waterfall": _waterfall, "stacked": _stacked}[kind]
        colours = body(add, chart, figure, t, names, medians, unit, higher, label)

    add(rf"\fill[footer] (0,0) rectangle ({CANVAS_W},{FOOTER_H});")
    add(rf"\node[anchor=west, text=muted, font=\fontsize{{9.5}}{{11}}\selectfont] at ({MARGIN},{FOOTER_H / 2}) {{{escape(' · '.join(chart['tools']))}}};")
    add(rf"\node[anchor=east, text=fg, font=\fontsize{{12}}{{14}}\selectfont\bfseries] (brand) at ({CANVAS_W - MARGIN},{FOOTER_H / 2}) {{{escape(BRAND)}}};")
    for k, h in enumerate((0.16, 0.26, 0.36)):  # a small rising-bars mark
        add(rf"\fill[accent] ([xshift={-0.62 + k * 0.17}cm, yshift=-0.18cm]brand.west) rectangle +(0.11,{h});")

    defs = [rf"\definecolor{{{key}}}{{HTML}}{{{t[key]}}}" for key in
            ("bg", "footer", "fg", "muted", "grid", "chip", "accent")]
    defs += [rf"\definecolor{{l{i}}}{{HTML}}{{{fill}}}" for i, fill in enumerate(colours)] + extra
    return r"""\documentclass[border=0pt]{standalone}
\usepackage[T1]{fontenc}
\usepackage[scaled=1]{helvet}
\renewcommand*\familydefault{\sfdefault}
\renewcommand\ttdefault{txtt}
\usepackage{tikz}
\usetikzlibrary{calc}
\newlength\cw
\hyphenpenalty=10000 \exhyphenpenalty=10000 \frenchspacing
""" + "\n".join(defs) + rf"""
\begin{{document}}
\begin{{tikzpicture}}[x=1cm, y=1cm]
\useasboundingbox (0,0) rectangle ({CANVAS_W},{H});
""" + "\n".join(out) + r"""
\end{tikzpicture}
\end{document}
"""


# -- shared pieces of the plot area -----------------------------------------

def _rows(add, n):
    add(rf"\pgfmathsetmacro{{\pitch}}{{(\plottop - {PLOT_BOTTOM}) / {n}}}")
    add(r"\pgfmathsetmacro{\barh}{min(0.62, \pitch * 0.58)}")


def _label_column(labels, size, minimum=3.65, maximum=8.0):
    widest = max(len(text) for text in labels) * _em(size) * 0.92
    return min(maximum, max(minimum, MARGIN + widest + 0.1))


def _grid(add, scale, caption):
    for value, text in scale.ticks():
        x = scale(value)
        add(rf"\draw[grid, line width=0.6pt] ({x:.4f},{PLOT_BOTTOM}) -- ({x:.4f},\plottop);")
        add(rf"\node[anchor=north, text=muted, font=\fontsize{{10}}{{12}}\selectfont] at ({x:.4f},{PLOT_BOTTOM - 0.08}) {{{escape(text)}}};")
    x = scale.x0 if scale.x0 + len(caption) * _em(10) * 0.85 <= CANVAS_W - MARGIN else MARGIN
    add(rf"\node[anchor=north west, inner sep=0, text=muted, font=\fontsize{{10}}{{12}}\selectfont] at ({x},{PLOT_BOTTOM - 0.6}) {{{escape(caption)}}};")


def _row_label(add, i, x, text, size):
    add(rf"\pgfmathsetmacro{{\rowy}}{{\plottop - \pitch * {i + 0.5}}}")
    add(rf"\node[anchor=east, text=fg, font=\fontsize{{{size}}}{{{size + 2}}}\selectfont\bfseries] at ({x - 0.25:.4f},\rowy) {{{escape(text)}}};")


def _chip(add, anchor, text, best):
    fill, ink = ("accent", "bg") if best else ("chip", "muted")
    add(rf"\node[anchor=west, fill={fill}, text={ink}, rounded corners=3pt, inner xsep=5pt, inner ysep=3pt,"
        rf" font=\fontsize{{10}}{{10}}\selectfont\bfseries] at ([xshift=5pt]{anchor}.east) {{{escape(text)}}};")


def _sizes(n):
    size = 15 if n <= 6 else 12 if n <= 9 else 10
    return size, size + 1


def _caption(chart, unit, higher, extra=""):
    direction = "higher is better" if higher else "lower is better"
    return f"{UNIT_WORDS.get(unit, unit)} · {direction}{extra}"


# -- kinds --------------------------------------------------------------------

def _bars(add, chart, figure, t, names, medians, unit, higher, label):
    n = len(names)
    size, value_size = _sizes(n)
    x0 = _label_column([label[m] for m in names], size)
    x1 = CANVAS_W - MARGIN
    best = medians[names[0]]
    values = {m: f"{number(medians[m])} {unit}" for m in names}
    chips = {}
    for i, m in enumerate(names):
        if i == 0:
            chips[m] = figure.get("best_chip", BEST_WORD.get(chart["metric"], "BEST"))
        elif higher:
            chips[m] = _ratio_text(best / medians[m], fewer=True) if medians[m] else "—"
        else:
            chips[m] = _ratio_text(medians[m] / best) if best else "—"
    if figure.get("tags") is False:  # no ratio tags, e.g. when the values are already percentages
        chips = {m: "" for m in names}
    room = {m: 0.16 + _em(value_size) * len(values[m]) + 0.18 + _em(10) * 1.05 * len(chips[m]) + 0.4 for m in names}
    peak = max(medians.values()) or 1
    # Widest bar that still leaves room for every value label and tag.
    width = min([(x1 - x0) * 0.75] + [(x1 - x0 - room[m]) * peak / medians[m] for m in names if medians[m] > 0])
    scale = _Scale(x0, x0 + width, 0, peak, log=False)
    _rows(add, n)
    note = "" if chart["bars"] else f" · bars show the median of {chart['repeats']} runs"
    _grid(add, _ExtendedScale(scale, x1), figure.get("caption", _caption(chart, unit, higher, note)))
    for i, m in enumerate(names):
        _row_label(add, i, x0, label[m], size)
        end = max(scale(medians[m]), x0 + 0.08)
        add(rf"\fill[l{i}, rounded corners=2.5pt] ({x0},\rowy-\barh/2) rectangle ({end:.4f},\rowy+\barh/2);")
        add(rf"\node[anchor=west, text=l{i}, font=\fontsize{{{value_size}}}{{{value_size + 2}}}\selectfont\bfseries] (val{i}) at ({end + 0.16:.4f},\rowy) {{{escape(values[m])}}};")
        if chips[m]:
            _chip(add, f"val{i}", chips[m], i == 0)
    if figure.get("colours"):  # {row id: "RRGGBB"}, e.g. one colour per kind of build
        return [figure["colours"][m] for m in names]
    return _row_colours(names, t)


def _stacked(add, chart, figure, t, names, medians, unit, higher, label):
    """One horizontal bar per row, split into parts (figure["parts"][row] = [values],
    figure["part_labels"] = names of the parts), with the total at the end and a legend."""
    parts, part_labels = figure["parts"], figure["part_labels"]
    n = len(names)
    size, value_size = _sizes(n)
    x0 = _label_column([label[m] for m in names], size)
    x1 = CANVAS_W - MARGIN
    totals = {m: sum(parts[m]) for m in names}
    values = {m: f"{number(totals[m])} {unit}" for m in names}
    room = {m: 0.16 + _em(value_size) * len(values[m]) + 0.3 for m in names}
    peak = max(totals.values()) or 1
    width = min([(x1 - x0) * 0.8] + [(x1 - x0 - room[m]) * peak / totals[m] for m in names if totals[m] > 0])
    scale = _Scale(x0, x0 + width, 0, peak, log=False)
    _rows(add, n)
    extended = _ExtendedScale(scale, x1)
    for value, text in extended.ticks():
        x = extended(value)
        add(rf"\draw[grid, line width=0.6pt] ({x:.4f},{PLOT_BOTTOM}) -- ({x:.4f},\plottop);")
        add(rf"\node[anchor=north, text=muted, font=\fontsize{{10}}{{12}}\selectfont] at ({x:.4f},{PLOT_BOTTOM - 0.08}) {{{escape(text)}}};")
    colours = figure.get("part_colours") or [t["cats"][k % len(t["cats"])] for k in range(len(part_labels))]
    for i, m in enumerate(names):
        _row_label(add, i, x0, label[m], size)
        start = 0.0
        for k, v in enumerate(parts[m]):
            if v <= 0:
                continue
            a, b = scale(start), scale(start + v)
            add(rf"\fill[l{k}] ({a:.4f},\rowy-\barh/2) rectangle ({max(b, a + 0.03):.4f},\rowy+\barh/2);")
            start += v
        add(rf"\node[anchor=west, text=fg, font=\fontsize{{{value_size}}}{{{value_size + 2}}}\selectfont\bfseries] at ({scale(start) + 0.16:.4f},\rowy) {{{escape(values[m])}}};")
    # legend in the caption line: a coloured square before each part's name
    entries = r"\hspace{0.9em}".join(rf"\textcolor{{l{k}}}{{\rule{{0.7em}}{{0.7em}}}}\,{escape(name)}"
                                     for k, name in enumerate(part_labels))
    caption = figure.get("caption", _caption(chart, unit, higher))
    add(rf"\node[anchor=north west, inner sep=0, text=muted, font=\fontsize{{10}}{{12}}\selectfont] at ({MARGIN},{PLOT_BOTTOM - 0.6}) {{{entries}\hspace{{1.4em}}{escape(caption)}}};")
    return colours


class _ExtendedScale(_Scale):
    """A linear scale whose gridlines continue to the right edge of the plot."""

    def __init__(self, base, right):
        self.x0, self.log = base.x0, False
        self.low = 0.0
        self.high = (right - base.x0) / (base.x1 - base.x0) * base.high
        self.x1 = right


def _value_column(add, i, x, text, size):
    add(rf"\node[anchor=west, text=l{i}, font=\fontsize{{{size}}}{{{size + 2}}}\selectfont\bfseries] at ({x:.4f},\rowy) {{{escape(text)}}};")


def _dots(add, chart, figure, t, names, medians, unit, higher, label):
    groups, n = chart["groups"], len(names)
    size, value_size = _sizes(n)
    x0 = _label_column([label[m] for m in names], size)
    values = {m: f"{number(medians[m])} {unit}" for m in names}
    right = max(_em(value_size) * len(v) for v in values.values()) + 0.45
    x1 = CANVAS_W - MARGIN - right
    every = [v for m in names for v in groups[m]]
    log = figure.get("log", True)
    scale = _Scale(x0, x1, min(every) / 1.15, max(every) * 1.15, log) if log else \
        _Scale(x0, x1, 0, max(every) * 1.05, False)
    _rows(add, n)
    caption = figure.get("caption", f"{UNIT_WORDS.get(unit, unit)}{', log scale' if log else ''} · "
                                    f"each dot is one run · the line marks the median")
    _grid(add, scale, caption)
    for i, m in enumerate(names):
        _row_label(add, i, x0, label[m], size)
        for k, v in enumerate(sorted(groups[m])):
            offset = ((k * 0.618034) % 1 - 0.5) * 1.3
            add(rf"\fill[l{i}, opacity=0.35] ({scale(v):.4f},\rowy+\barh*{offset:.3f}) circle (0.034);")
        xm = scale(medians[m])
        add(rf"\draw[fg, line width=2pt] ({xm:.4f},\rowy-\barh*0.8) -- ({xm:.4f},\rowy+\barh*0.8);")
        _value_column(add, i, x1 + 0.3, values[m], value_size)
    return _row_colours(names, t)


def _tail(add, chart, figure, t, names, medians, unit, higher, label):
    groups, n = chart["groups"], len(names)
    size, value_size = _sizes(n)
    x0 = _label_column([label[m] for m in names], size)
    p = {m: (statistics.median(groups[m]), _quantile(groups[m], 0.9), _quantile(groups[m], 0.99)) for m in names}
    texts = {m: f"{number(p[m][0])} → {number(p[m][2])} {unit}" for m in names}
    right = max(_em(value_size - 2) * len(v) for v in texts.values()) + 0.45
    x1 = CANVAS_W - MARGIN - right
    low = min(v[0] for v in p.values()) / 1.25
    high = max(v[2] for v in p.values()) * 1.2
    log = figure.get("log", True)
    scale = _Scale(x0, x1, low, high, log) if log else _Scale(x0, x1, 0, high, False)
    _rows(add, n)
    for value, text in scale.ticks():
        x = scale(value)
        add(rf"\draw[grid, line width=0.6pt] ({x:.4f},{PLOT_BOTTOM}) -- ({x:.4f},\plottop);")
        add(rf"\node[anchor=north, text=muted, font=\fontsize{{10}}{{12}}\selectfont] at ({x:.4f},{PLOT_BOTTOM - 0.08}) {{{escape(text)}}};")
    # Legend drawn with the same marks as the plot.
    y = PLOT_BOTTOM - 0.78
    add(rf"\node[anchor=west, inner sep=0, text=muted, font=\fontsize{{10}}{{12}}\selectfont] (cap) at ({x0},{y}) {{{escape(UNIT_WORDS.get(unit, unit) + (', log scale' if log else '') + ' ·')}}};")
    add(rf"\fill[muted] ([xshift=0.25cm]cap.east) circle (0.09);")
    add(rf"\node[anchor=west, inner sep=0, text=muted, font=\fontsize{{10}}{{12}}\selectfont] (k1) at ([xshift=0.42cm]cap.east) {{median}};")
    add(rf"\draw[muted, line width=1.4pt] ([xshift=0.3cm]k1.east) circle (0.085);")
    add(rf"\node[anchor=west, inner sep=0, text=muted, font=\fontsize{{10}}{{12}}\selectfont] (k2) at ([xshift=0.47cm]k1.east) {{slowest 10\%}};")
    add(rf"\draw[muted, line width=2.2pt] ([xshift=0.3cm, yshift=-0.13cm]k2.east) -- +(0,0.26);")
    add(rf"\node[anchor=west, inner sep=0, text=muted, font=\fontsize{{10}}{{12}}\selectfont] at ([xshift=0.45cm]k2.east) {{slowest 1\%}};")
    for i, m in enumerate(names):
        _row_label(add, i, x0, label[m], size)
        a, b, c = (scale(v) for v in p[m])
        add(rf"\draw[l{i}, line width=2.4pt, opacity=0.45, line cap=round] ({a:.4f},\rowy) -- ({c:.4f},\rowy);")
        add(rf"\fill[l{i}] ({a:.4f},\rowy) circle (0.13);")
        add(rf"\fill[bg] ({b:.4f},\rowy) circle (0.12); \draw[l{i}, line width=1.8pt] ({b:.4f},\rowy) circle (0.11);")
        add(rf"\draw[l{i}, line width=3pt] ({c:.4f},\rowy-\barh*0.45) -- ({c:.4f},\rowy+\barh*0.45);")
        _value_column(add, i, x1 + 0.3, texts[m], value_size - 2)
    return _row_colours(names, t)


def _waterfall(add, chart, figure, t, names, medians, unit, higher, label):
    """figure["steps"]: [(row label, variant), ...]; each row adds that variant's
    median minus the previous one. figure["total"]: label for the final full bar."""
    steps = figure["steps"]
    rows = [(text, variant) for text, variant in steps] + [(figure.get("total", "Total"), steps[-1][1])]
    n = len(rows)
    size, value_size = _sizes(n)
    size = min(size, 14)
    x0 = _label_column([text for text, _ in rows], size, maximum=8.2)
    x1 = CANVAS_W - MARGIN
    total = medians[steps[-1][1]]
    room = 0.16 + _em(value_size) * 9 + 0.2 + _em(10) * 7 + 0.3
    scale = _Scale(x0, x0 + min((x1 - x0) * 0.75, x1 - x0 - room), 0, total, False)
    _rows(add, n)
    _grid(add, _ExtendedScale(scale, x1), figure.get(
        "caption", f"{UNIT_WORDS.get(unit, unit)} · each step is the difference between two programs' medians"))
    colours, start = [], 0.0
    for i, (text, variant) in enumerate(rows):
        last = i == n - 1
        end = medians[variant]
        lo, hi = (0.0, end) if last else (start, end)
        lang = variant.split("_")[0]
        colours.append(t["accent"] if last else t["lang"].get(lang, t["other"]))
        _row_label(add, i, x0, text, size)
        add(rf"\fill[l{i}, rounded corners=2.5pt] ({scale(lo):.4f},\rowy-\barh/2) rectangle ({max(scale(hi), scale(lo) + 0.08):.4f},\rowy+\barh/2);")
        if not last:
            add(rf"\draw[muted, dashed, line width=0.8pt] ({scale(hi):.4f},\rowy-\barh/2) -- ({scale(hi):.4f},\rowy-\pitch+\barh/2);")
        value = f"{number(end)} {unit}" if last else f"+{number(hi - lo)} {unit}"
        add(rf"\node[anchor=west, text=l{i}, font=\fontsize{{{value_size}}}{{{value_size + 2}}}\selectfont\bfseries] (val{i}) at ({scale(hi) + 0.16:.4f},\rowy) {{{escape(value)}}};")
        if last:
            _chip(add, f"val{i}", "TOTAL", True)
        else:
            _chip(add, f"val{i}", f"{(hi - lo) / total * 100:.0f}%", False)
        start = end
    return colours



# -- code: programs side by side ------------------------------------------------

CODE_THEMES = {
    "dark": dict(panel="0F1A2E", border="22304A", code="E2E8F0", kw="F472B6", type="22D3EE",
                 fn="60A5FA", str="A3E635", com="64748B", num="FB923C", pre="F59E0B", punct="94A3B8"),
    "light": dict(panel="F8FAFC", border="E2E8F0", code="0F172A", kw="BE185D", type="0E7490",
                  fn="1D4ED8", str="4D7C0F", com="94A3B8", num="C2410C", pre="B45309", punct="64748B"),
}
CODE_EM = 0.525           # txtt character width, in em
CODE_LEAD = 1.4           # line height, in multiples of the font size
CODE_HEADER, CODE_PADX, CODE_PADY, CODE_GAP = 0.72, 0.32, 0.26, 0.32


def _code_style(token):
    from pygments import token as T
    for kind, style in ((T.Comment.Preproc, "pre"), (T.Comment.PreprocFile, "str"), (T.Comment, "com"),
                        (T.Keyword.Type, "type"), (T.Keyword, "kw"), (T.Name.Builtin, "type"),
                        (T.Name.Class, "type"), (T.Name.Namespace, "type"), (T.Name.Function, "fn"),
                        (T.Name.Decorator, "pre"), (T.String, "str"), (T.Number, "num"),
                        (T.Operator, "punct"), (T.Punctuation, "punct")):
        if token in kind:
            return style
    return "code"


def _code_lines(text, filename):
    """[(style, text), ...] per line, syntax-coloured with Pygments when it is installed."""
    text = text.expandtabs(4).rstrip("\n")
    try:
        from pygments.lexers import get_lexer_for_filename
        tokens = [(_code_style(kind), value) for kind, value in
                  get_lexer_for_filename(filename, stripnl=False).get_tokens(text)]
    except Exception:  # no Pygments, or an unknown extension: plain text
        tokens = [("code", text)]
    lines, line = [], []
    for style, value in tokens:
        parts = value.split("\n")
        for k, part in enumerate(parts):
            if k:
                lines.append(line)
                line = []
            if part:
                line.append((style, part))
    lines.append(line)
    while lines and not lines[-1]:
        lines.pop()
    return lines


_CODE_SPECIAL = {"\\": r"\textbackslash{}", "{": r"\{", "}": r"\}", "#": r"\#", "$": r"\$", "%": r"\%",
                 "&": r"\&", "_": r"\_", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}",
                 "'": r"\textquotesingle{}", "`": r"\textasciigrave{}", "-": r"-{}", "<": r"<{}", ">": r">{}"}


def _code_tex(line):
    out = []
    for style, text in line:
        chunk, spaces = [], 0
        for ch in text + "\0":
            if ch == " ":
                spaces += 1
                continue
            if spaces:
                chunk.append(rf"\hspace*{{{spaces}\cw}}")
                spaces = 0
            if ch != "\0":
                chunk.append(_CODE_SPECIAL.get(ch, ch))
        body = "".join(chunk)
        if style == "kw":
            body = rf"\textbf{{{body}}}"
        out.append(rf"\textcolor{{c{style}}}{{{body}}}")
    return "".join(out) or r"\strut"


def _code_layout(blocks, width, height, columns=None):
    """Pick the grid (columns x rows) that gives the largest font; side by side wins ties."""
    pt = 2.54 / 72.27
    best = None
    for cols in ([columns] if columns else range(1, len(blocks) + 1)):
        rows = [blocks[r:r + cols] for r in range(0, len(blocks), cols)]
        panel_w = (width - (cols - 1) * CODE_GAP) / cols
        chars = max(max((sum(len(t) for _, t in line) for line in b["lines"]), default=1) for b in blocks)
        fs_w = (panel_w - 2 * CODE_PADX - 0.15) / (chars * CODE_EM * pt)
        row_lines = [max(len(b["lines"]) for b in row) for row in rows]
        fixed = len(rows) * (CODE_HEADER + 2 * CODE_PADY) + (len(rows) - 1) * CODE_GAP
        fs_h = (height - fixed) / (sum(row_lines) * CODE_LEAD * pt)
        size = min(fs_w, fs_h, 15)
        if size < 7 and best is not None and not columns:
            continue  # unreadable; keep the layout we have
        if best is None or size > best[0] * 1.12 or (size >= best[0] * 0.88 and cols > best[1]):
            best = (size, cols, rows, row_lines, panel_w)
    return best


def _code_blocks(chart, figure):
    order = figure.get("variants") or list(chart["sources"])
    return [dict(name=n, file=chart["sources"][n][0],
                 lines=_code_lines(chart["sources"][n][1], chart["sources"][n][0])) for n in order]


def _code_height(chart, figure):
    """Grid height (cm) at the largest font the canvas width allows."""
    blocks = _code_blocks(chart, figure)
    size, cols, rows, row_lines, _ = _code_layout(blocks, CANVAS_W - 2 * MARGIN, 1000, figure.get("columns"))
    lead = math.floor(size * 2) / 2 * CODE_LEAD * 2.54 / 72.27
    return sum(CODE_HEADER + 2 * CODE_PADY + n * lead for n in row_lines) + (len(rows) - 1) * CODE_GAP + 0.05


def _code(add, chart, figure, t, names, medians, unit, higher, label, top_estimate, bottom):
    c = CODE_THEMES[chart.get("theme", "light")]
    blocks = _code_blocks(chart, figure)
    width = CANVAS_W - 2 * MARGIN
    size, cols, rows, row_lines, panel_w = _code_layout(blocks, width, top_estimate - bottom, figure.get("columns"))
    size = math.floor(size * 2) / 2
    lead = size * CODE_LEAD * 2.54 / 72.27
    shown = [b["name"] for b in blocks if b["name"] in medians]
    fastest = min(shown, key=medians.get) if shown else None
    # Panels hang from the measured bottom of the subtitle (\plottop).
    add(rf"\begin{{scope}}[yshift={{(\plottop - {top_estimate:.4f})*1cm}}]")
    add(rf"\setlength{{\cw}}{{{size * CODE_EM:.4f}pt}}")
    colours, y, k = [], top_estimate, 0
    for r, row in enumerate(rows):
        h = CODE_HEADER + 2 * CODE_PADY + row_lines[r] * lead
        for col, b in enumerate(row):
            i, x = k, MARGIN + col * (panel_w + CODE_GAP)
            k += 1
            lang = b["name"].split("_")[0]
            colours.append(t["lang"].get(lang, t["cats"][i % len(t["cats"])]))
            box = rf"({x:.4f},{y - h:.4f}) rectangle ({x + panel_w:.4f},{y:.4f})"
            add(rf"\fill[cpanel, rounded corners=6pt] {box};")
            add(rf"\begin{{scope}}\clip[rounded corners=6pt] {box}; \fill[l{i}] ({x:.4f},{y - h:.4f}) rectangle ({x + 0.1:.4f},{y:.4f}); \end{{scope}}")
            add(rf"\draw[cborder, rounded corners=6pt, line width=0.7pt] {box};")
            add(rf"\draw[cborder, line width=0.7pt] ({x + 0.1:.4f},{y - CODE_HEADER:.4f}) -- ({x + panel_w:.4f},{y - CODE_HEADER:.4f});")
            name_text = label.get(b["name"], b["name"])
            chip_text = None
            if figure.get("tags", True) and b["name"] in medians:  # "tags": False hides results
                best = b["name"] == fastest
                chip_text = f"{number(medians[b['name']])}{NBSP}{unit}"
                if best and len(shown) > 1 and panel_w > 6:
                    chip_text += " · FASTEST"
            # Header: language, file name, time tag. Drop the file name, then shrink, until it fits.
            room = panel_w - 2 * CODE_PADX - 0.2
            label_pt, show_file = 13, True
            def header_width(label_pt, show_file):
                w = len(name_text) * _em(label_pt) * 1.05
                w += (0.25 + len(b["file"]) * CODE_EM * 11 * 2.54 / 72.27) if show_file else 0
                w += (0.45 + len(chip_text) * _em(10)) if chip_text else 0
                return w
            if header_width(label_pt, show_file) > room:
                show_file = False
            while header_width(label_pt, show_file) > room and label_pt > 9:
                label_pt -= 1
            add(rf"\node[anchor=west, inner sep=0, text=l{i}, font=\fontsize{{{label_pt}}}{{{label_pt + 2}}}\selectfont\bfseries] (lang{i}) at ({x + CODE_PADX + 0.08:.4f},{y - CODE_HEADER / 2:.4f}) {{{escape(name_text)}}};")
            if show_file:
                add(rf"\node[anchor=west, inner sep=0, text=muted, font=\ttfamily\fontsize{{11}}{{13}}\selectfont] at ([xshift=7pt]lang{i}.east) {{{_code_tex([('plain', b['file'])]).replace(r'\textcolor{cplain}', '')}}};")
            if chip_text:
                fill, ink = ("accent", "bg") if best else ("chip", f"l{i}")
                text = chip_text
                add(rf"\node[anchor=east, fill={fill}, text={ink}, rounded corners=3pt, inner xsep=5pt, inner ysep=3pt,"
                    rf" font=\fontsize{{10}}{{10}}\selectfont\bfseries] at ({x + panel_w - CODE_PADX:.4f},{y - CODE_HEADER / 2:.4f}) {{{escape(text)}}};")
            for n_line, line in enumerate(b["lines"]):
                base = y - CODE_HEADER - CODE_PADY - (n_line + 0.78) * lead
                add(rf"\node[anchor=base west, inner sep=0, font=\ttfamily\fontsize{{{size}}}{{{size * CODE_LEAD:.2f}}}\selectfont] at ({x + CODE_PADX + 0.1:.4f},{base:.4f}) {{{_code_tex(line)}}};")
        y -= h + CODE_GAP
    add(r"\end{scope}")
    caption = figure.get("caption")
    if caption:
        add(rf"\node[anchor=north west, inner sep=0, text=muted, font=\fontsize{{10}}{{12}}\selectfont] at ({MARGIN},{bottom - 0.25}) {{{escape(caption)}}};")
    return colours, [rf"\definecolor{{c{k}}}{{HTML}}{{{v}}}" for k, v in c.items()] + [rf"\definecolor{{cplain}}{{HTML}}{{{t['muted']}}}"]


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
                size = (["-scale-to-x", str(RASTER_W), "-scale-to-y", "-1"]
                        if style == "brand" else ["-r", str(DPI)])
                subprocess.run(["pdftocairo", *flag, *size, "-singlefile", str(pdf), str(stem)], check=True)
            written.append(dest)
    return written
