#!/bin/sh
# Render question_card.tex to PDF, SVG and a 2400 px wide JPG for posting.
set -e
cd "$(dirname "$0")"
out=${1:-build}
mkdir -p "$out"
pdflatex -interaction=nonstopmode -halt-on-error -output-directory "$out" question_card.tex >/dev/null
pdftocairo -svg "$out/question_card.pdf" "$out/question_card.svg"
pdftocairo -jpeg -jpegopt quality=92 -singlefile -scale-to-x 2400 -scale-to-y -1 "$out/question_card.pdf" "$out/question_card"
echo "$out/question_card.jpg"
