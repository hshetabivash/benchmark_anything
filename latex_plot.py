"""Render a saved run as a pgfplots chart: .tex -> .pdf -> .svg / .png / .jpg.

Needs pdflatex with the pgfplots and standalone packages, and pdftocairo
(from poppler-utils) for every format other than pdf and tex.
"""
from pathlib import Path
import shutil
import statistics
import subprocess
import tempfile

FORMATS = ("svg", "jpg", "png", "pdf", "tex")
DPI = 300

_SPECIAL = {
    "\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#",
    "_": r"\_", "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}",
    "·": r"\textperiodcentered{}", "µ": r"$\mu$",
}


def escape(text):
    return "".join(_SPECIAL.get(char, char) for char in str(text))


def document(chart):
    """Build a standalone LaTeX document for a dot-and-median chart."""
    groups = chart["groups"]
    names = list(groups)
    dots, medians = [], []
    for x, name in enumerate(names):
        points = " ".join(f"({x},{value:.6g})" for value in groups[name])
        dots.append(rf"\addplot[only marks, mark=*, mark size=2.2pt, mark options={{draw=dot, fill=dot, opacity=0.45}}] coordinates {{{points}}};")
        median = statistics.median(groups[name])
        medians.append(rf"\addplot[black, line width=1.4pt] coordinates {{({x - 0.25},{median:.6g}) ({x + 0.25},{median:.6g})}};")
    title = r" \\ ".join(escape(line) for line in chart["title"])
    return rf"""\documentclass[border=8pt]{{standalone}}
\usepackage[T1]{{fontenc}}
\usepackage{{lmodern}}
\renewcommand*\familydefault{{\sfdefault}}
\usepackage{{pgfplots}}
\pgfplotsset{{compat=1.18}}
\definecolor{{dot}}{{HTML}}{{2563A5}}
\begin{{document}}
\begin{{tikzpicture}}
\begin{{axis}}[
  width=13cm, height=7.5cm,
  xmin=-0.6, xmax={len(names) - 0.4}, ymin=0,
  xtick={{{",".join(str(x) for x in range(len(names)))}}},
  xticklabels={{{",".join("{" + escape(name) + "}" for name in names)}}},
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
\node[anchor=north west, font=\scriptsize, text=black!60, text width=13cm, align=left]
  at ([yshift=-2pt]current axis.outer south west) {{{escape(chart["footer"])}}};
\end{{tikzpicture}}
\end{{document}}
"""


def _require(tool, package):
    if not shutil.which(tool):
        raise OSError(f"LaTeX charts need {tool} on PATH ({package})")


def render(chart, stem, formats=("svg", "jpg")):
    """Write stem.<format> for each requested format and return the paths."""
    stem = Path(stem)
    unknown = set(formats) - set(FORMATS)
    if unknown:
        raise ValueError(f"Unknown formats {sorted(unknown)}; choose from {', '.join(FORMATS)}")
    source = document(chart)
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
