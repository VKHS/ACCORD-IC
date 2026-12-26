# Entry points for development. Python 3.10 or newer; run `pip install -e ".[dev]"` first.
#
#   make test       the test suite (integer model, statistics, export, C simulation; needs g++)
#   make csim       C simulation of the kernels and the two IP top levels on both design points, full vector suites
#   make csim-widths   the same with every narrowed signal range-checked and, if ap_int.h is found, with ap_int
#                   word lengths (ACCORD_AP_INCLUDE=<dir>, or XILINX_HLS set)
#   make demo       the 297 test digits through the PS driver on the virtual board (no hardware, no extra tools)
#   make demo-rtl   digits through the complete accelerator as RTL, image to visible logits, with the cycles of each frame
#                   (needs verilator, g++ and make; the first run builds the simulation, about a minute)
#   make path       every scenario of the accelerator as RTL, compared with ledger/rtl_path.json (some minutes); RTLPATH="--only
#                   stream" passes options
#   make path-more  the same for the relation path of two more contracts, "stress" and "load", whose Verilog is generated first
#                   (needs Bambu; BAMBU=<executable>)
#   make points     the relation path with 16 to 96 tokens and lattice widths of 64 to 256, from the contract of each point to its cycles and
#                   cells, compared with ledger/rtl_points.json (an hour; needs Bambu and Yosys)
#   make ultra96    the overlay of the Ultra96-V2 as RTL, from the ports of the PS: registers, DMA, memory; compared with
#                   ledger/ultra96_overlay.json
#   make engine     the base engine alone as RTL, against the integer model, with 10 and with 100 classes, compared with
#                   ledger/base_engine.json
#   make hls-open   the IPs through the open HLS tool again, compared with hw/gen and models/digits/rtl (needs Bambu;
#                   BAMBU=<executable>)
#   make rtl        RTL: lint of every hand-written module, and the testbench of the deadline timer (needs Icarus Verilog)
#   make formal     proofs of the hand-written blocks and the cone check of the layers, compared with ledger/rtl_formal.json
#   make synth-estimate  Yosys cell estimate of the blocks around the engine and the IPs, compared with ledger/rtl_synth.json
#   make synth-all  the same for everything in the PL (ten minutes)
#   make overlay    the bitstream of the Ultra96-V2 for the digits, in build/overlay (needs Vivado); ACCORD_MARKER=1 adds two marks for an
#                   instrument that measures the power from outside (hw/measure/README.md)
#   make rehearsal  the measurement of the energy of a frame without a board: the marks from the simulated overlay, an invented power (needs
#                   verilator; a minute)
#   make hw-open    path, ultra96, engine, rtl, formal and synth-estimate: everything about the hardware that runs with open
#                   tools
#   make smoke      a short look at everything that moves: both demos, then digits through the overlay
#   make page       serve the page where a lie in Python meets the checker, http://localhost:8000/docs/, and the one with the clock
#                   of the accelerator in your hand, http://localhost:8000/docs/clock/
#   make clock      record the films of docs/clock from the RTL again and compare them with docs/clock/data (needs verilator;
#                   two minutes); CLOCK=--write replaces the recordings
#   make notebook   execute notebooks/accelerator.ipynb on the virtual board (needs `pip install -e ".[notebook]"`)
#   make mutation   the complete mutation suite (every mutant of the kernels, the top levels and the RTL; slower than `make test`)
#   make numbers    recompute the paper's derived numbers from ledger/paper_reported.json
#   make tables     rewrite docs/TABLES.md (the paper's tables with the derived columns recomputed)
#   make campaign   rerun the smoke campaigns of the C++ kernels and compare them with ledger/model_campaign.json
#   make campaign-full  the recorded campaigns (minutes); rewrites ledger/model_campaign.json
#   make studies    rerun the model studies; rewrites ledger/model_studies.json
#   make figures    regenerate the paper's figures as PNG with CSV under outputs/ (needs `pip install -e ".[plots]"`)
#   make docs-figures  redraw the committed figures of docs/figures (block diagrams and data figures) and the films of docs/clock
#   make clean      remove build products and generated outputs (not runs/)
#
# GNNACC (gnnacc/, a separate accelerator; see gnnacc/README.md). Its C++ needs ap_int.h:
# GNNACC_AP_INCLUDE=/path/to/HLS_arbitrary_Precision_Types/include, or XILINX_HLS set.
#
#   make gnnacc-test      the GNNACC tests (C++ parts skipped without ap_int.h)
#   make gnnacc-csim      its three testbenches for Q = 1, 2, 4, 8 in both build modes
#   make gnnacc-figures   redraw gnnacc/docs/figures and the film of gnnacc/docs/film

PYTHON ?= python3
GNNACC_AP_INCLUDE ?= $(if $(XILINX_HLS),$(XILINX_HLS)/include,)
ACCORD_AP_INCLUDE ?= $(GNNACC_AP_INCLUDE)

.PHONY: clock test csim csim-widths path path-more points ultra96 engine hls-open rtl formal synth-estimate synth-all overlay rehearsal hw-open demo demo-rtl smoke page notebook mutation numbers tables campaign campaign-full studies figures docs-figures clean gnnacc-test gnnacc-csim gnnacc-figures

test:
	$(PYTHON) -m pytest

csim:
	$(MAKE) -C hls csim PYTHON=$(PYTHON)

csim-widths:
	$(MAKE) -C hls csim-range PYTHON=$(PYTHON)
ifneq ($(ACCORD_AP_INCLUDE),)
	$(MAKE) -C hls csim-apint PYTHON=$(PYTHON) AP_INCLUDE=$(ACCORD_AP_INCLUDE)
endif

path:
	$(PYTHON) hw/path/run.py --check $(RTLPATH)

path-more:
	for c in stress load; do \
	    $(PYTHON) hls/bambu/build.py --contract $$c && \
	    $(PYTHON) hw/path/run.py --contract $$c --gen build/bambu/$$c/verilog --check || exit 1; done

points:
	$(PYTHON) hw/path/points.py --check

ultra96:
	$(PYTHON) hw/ultra96/run.py --check

engine:
	$(PYTHON) hw/sbe/run.py --check

hls-open:
	$(PYTHON) hls/bambu/build.py --check
	$(PYTHON) hls/bambu/build.py --check --contract digits

rtl:
	$(MAKE) -C hw/rtl lint test

formal:
	$(PYTHON) hw/formal/run.py --check

synth-estimate:
	$(PYTHON) hw/synth/run.py --check

synth-all:
	$(PYTHON) hw/synth/run.py --check --all

overlay:
	hw/ultra96/build_overlay.sh --digits build/overlay

rehearsal:
	$(PYTHON) hw/measure/rehearse.py

hw-open: path ultra96 engine rtl formal synth-estimate

demo:
	$(PYTHON) hw/ultra96/bringup.py --virtual

demo-rtl:
	$(PYTHON) hw/path/run.py --only images

smoke: demo demo-rtl
	$(PYTHON) hw/ultra96/run.py --only smoke

page:
	@echo "open http://localhost:8000/docs/ (Ctrl-C stops it)"
	@$(PYTHON) -m http.server 8000 --bind 127.0.0.1

notebook:
	$(PYTHON) -m pytest tests/test_notebooks.py

mutation:
	ACCORD_FULL_MUTATION=1 $(PYTHON) -m pytest tests/test_hls_csim.py tests/test_overlay_flow.py tests/test_formal.py \
	    tests/test_model_campaign.py tests/test_sbe.py tests/test_points.py

numbers:
	$(PYTHON) scripts/regenerate_numbers.py --json outputs/derived_numbers.json

tables:
	$(PYTHON) scripts/make_tables.py

campaign:
	$(PYTHON) scripts/run_campaign.py --check

campaign-full:
	$(PYTHON) scripts/run_campaign.py --full

studies:
	$(PYTHON) scripts/run_studies.py

figures:
	$(PYTHON) scripts/make_figures.py

docs-figures:
	$(PYTHON) docs/figures/make_hero.py
	$(PYTHON) docs/figures/make_diagrams.py
	$(PYTHON) scripts/make_figures.py --docs
	$(PYTHON) docs/clock/films.py

clock:
	$(PYTHON) docs/clock/record.py $(CLOCK)

gnnacc-test:
	GNNACC_AP_INCLUDE=$(GNNACC_AP_INCLUDE) $(PYTHON) -m pytest tests/test_gnnacc_hls.py tests/test_gnnacc_driver.py \
	    tests/test_gnnacc_tools.py tests/test_gnnacc_notebook.py tests/test_gnnacc_overlay_flow.py

gnnacc-csim:
	$(MAKE) -C gnnacc/hls csim AP_INCLUDE=$(GNNACC_AP_INCLUDE) PYTHON=$(PYTHON)

gnnacc-figures:
	$(PYTHON) gnnacc/docs/figures/make_figures.py
	$(PYTHON) gnnacc/docs/film/make_film.py

clean:
	rm -rf build outputs gnnacc/hls/build
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
