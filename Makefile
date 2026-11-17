# Entry points for development. Python 3.10 or newer; run `pip install -e ".[dev]"` first.
#
#   make test       the test suite (integer model, statistics, export, C simulation; needs g++)
#   make csim       C simulation of the kernels on both design points, full vector suites
#   make mutation   the complete mutation suite (all 28 kernel mutants; slower than `make test`)
#   make numbers    recompute the paper's derived numbers from ledger/paper_reported.json
#   make figures    regenerate the figures (needs `pip install -e ".[plots]"`)
#   make clean      remove build products and generated outputs (not runs/)

PYTHON ?= python3

.PHONY: test csim mutation numbers figures clean

test:
	$(PYTHON) -m pytest

csim:
	$(MAKE) -C hls csim PYTHON=$(PYTHON)

mutation:
	ACCORD_FULL_MUTATION=1 $(PYTHON) -m pytest tests/test_hls_csim.py

numbers:
	$(PYTHON) scripts/regenerate_numbers.py --json outputs/derived_numbers.json

figures:
	$(PYTHON) scripts/make_figures.py

clean:
	rm -rf build outputs
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
