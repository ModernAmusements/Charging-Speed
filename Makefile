PYTHON ?= /usr/bin/python3
PREFIX ?= $(HOME)/.local

.PHONY: help run once json check test install uninstall

help:
	@echo "make run        live dashboard"
	@echo "make once       one snapshot"
	@echo "make json       JSON snapshot"
	@echo "make check      byte-compile the script"
	@echo "make test       run the unit tests"
	@echo "make install    symlink ./charge.py to $(PREFIX)/bin/charge"
	@echo "make uninstall  remove that symlink"

run:
	@$(PYTHON) charge.py

once:
	@$(PYTHON) charge.py --once

json:
	@$(PYTHON) charge.py --json

check:
	@$(PYTHON) -m py_compile charge.py
	@echo "syntax OK"

test:
	@$(PYTHON) -m unittest discover -s tests -v

install:
	@mkdir -p "$(PREFIX)/bin"
	@ln -sf "$(CURDIR)/charge.py" "$(PREFIX)/bin/charge"
	@echo "installed -> $(PREFIX)/bin/charge"
	@case ":$$PATH:" in *":$(PREFIX)/bin:"*) ;; \
		*) echo "note: add $(PREFIX)/bin to your PATH" ;; esac

uninstall:
	@rm -f "$(PREFIX)/bin/charge"
	@echo "removed $(PREFIX)/bin/charge"
