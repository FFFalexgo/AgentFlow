LATEX := lualatex -interaction=nonstopmode -halt-on-error

.PHONY: all clean
all: poster.pdf

poster.pdf: poster.tex beamerthemegemini.sty beamercolorthemeheriotwatt.sty \
            assets/results-table.tex assets/stage-architecture.png assets/long-procedures.pdf \
            assets/bmo-logo.png assets/apex-team-logo.png
	$(LATEX) $<
	$(LATEX) $<

clean:
	$(RM) poster.aux poster.log poster.nav poster.out poster.snm poster.toc poster.synctex.gz
