BLOOD ?= $(if $(wildcard $(HOME)/.blood/bin/blood),$(HOME)/.blood/bin/blood,blood)
PREFIX ?= $(HOME)/.local
VERSION := $(shell awk -F'"' '/version:/ {print $$2; exit}' package.blood)
TARGET ?= $(shell uname -s)-$(shell uname -m)
ARCHIVE := dist/ish-$(VERSION)-$(TARGET).tar.gz
SOURCES := main.blood package.blood package.lock $(wildcard src/*.blood)
SHA256 := $(shell if command -v sha256sum >/dev/null 2>&1; then echo "sha256sum"; else echo "shasum -a 256"; fi)

.PHONY: all check test integration install package
all: ish

ish: $(SOURCES)
	"$(BLOOD)" build --release -o ish.new
	mv -f ish.new ish

check:
	"$(BLOOD)" check
	"$(BLOOD)" lint
	"$(BLOOD)" lint --dead

test: check
	"$(BLOOD)" test --engine native

integration: ish
	zsh -f tests/prompt.zsh "$(CURDIR)/ish"
	zsh -f tests/plugins.zsh "$(CURDIR)/ish"
	python3 tests/session.py "$(CURDIR)/ish"
	python3 tests/update.py "$(CURDIR)/ish"
	python3 tests/install.py "$(CURDIR)/ish" "$(CURDIR)/install.sh"

install: ish
	install -d "$(DESTDIR)$(PREFIX)/bin"
	install -m 755 ish "$(DESTDIR)$(PREFIX)/bin/ish.new"
	mv -f "$(DESTDIR)$(PREFIX)/bin/ish.new" "$(DESTDIR)$(PREFIX)/bin/ish"

package: ish
	mkdir -p dist
	COPYFILE_DISABLE=1 tar -czf "$(ARCHIVE)" ish README.md LICENSE
	cd dist && $(SHA256) "$(notdir $(ARCHIVE))" > "$(notdir $(ARCHIVE)).sha256"
