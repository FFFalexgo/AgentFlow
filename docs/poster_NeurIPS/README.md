STAGE workshop poster
=====================

[Print-ready poster](poster.pdf) for the NeurIPS 2026 AABA4ET workshop (91 × 122 cm, portrait). Edit [poster.tex](poster.tex) for the text and layout and [results-table.tex](assets/results-table.tex) for the main results table.

Run `make` from this directory with LuaLaTeX, beamerposter, Raleway, and Lato installed. Without Make, run `lualatex -interaction=nonstopmode -halt-on-error poster.tex` twice. `make clean` removes intermediate files and keeps the print-ready PDF.

The layout is adapted from [Gemini Portrait](https://github.com/ishalyminov/gemini_portrait). The [MIT license](LICENSE.md) covers the template.
