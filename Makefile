PANDOC ?= pandoc
PDF_ENGINE ?= xelatex

REPORTS := $(wildcard assignments/*/README.md)
PDFS := $(patsubst assignments/%/README.md,build/practice-%.pdf,$(REPORTS))

.DEFAULT_GOAL := pdf
.DELETE_ON_ERROR:
.SECONDEXPANSION:

.PHONY: pdf
pdf: $(PDFS)

build/practice-%.pdf: assignments/%/README.md Makefile $$(wildcard assignments/$$*/diagrams/*) | build
	$(PANDOC) --from=markdown-implicit_figures --pdf-engine="$(PDF_ENGINE)" \
		--resource-path="$(dir $<)" --metadata=lang:ru \
		--variable=papersize:a4 --variable=geometry:margin=20mm \
		--variable=fontfamily:libertinus --output="$@" "$<"

build:
	mkdir -p "$@"
