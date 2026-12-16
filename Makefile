PYTHON ?= python3
PANDOC ?= pandoc
PDF_ENGINE ?= xelatex

REPORTS := $(wildcard assignments/*/README.md)
PDFS := $(patsubst assignments/%/README.md,build/practice-%.pdf,$(REPORTS))

.DEFAULT_GOAL := pdf
.DELETE_ON_ERROR:
.SECONDEXPANSION:

.PHONY: pdf test-fast
pdf: $(PDFS)

test-fast:
	$(PYTHON) assignments/03/check_capacity.py
	$(MAKE) -C assignments/04 test-fast

build/practice-%.pdf: assignments/%/README.md Makefile assignments/tables.lua $$(wildcard assignments/$$*/diagrams/* assignments/$$*/evidence/*) | build
	$(PANDOC) --lua-filter=assignments/tables.lua --from=markdown-implicit_figures --pdf-engine="$(PDF_ENGINE)" \
		--resource-path="$(dir $<)" --metadata=lang:ru \
		--variable=papersize:a4 --variable=geometry:margin=20mm \
		--variable=fontfamily:libertinus --output="$@" "$<"

build:
	mkdir -p "$@"
