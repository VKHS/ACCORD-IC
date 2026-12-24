# Entry points for development. Python 3.10 or newer; run `pip install -e ".[dev]"` first.
#
#   make test       the test suite (integer model, statistics, export, C simulation; needs g++)
#   make csim       C simulation of the kernels and the two IP top levels on both design points, full vector suites
#   make csim-widths   the same with every narrowed signal range-checked and, if ap_int.h is found, with ap_int
#                   word lengths (ACCORD_AP_INCLUDE=<dir>, or XILINX_HLS set)
#   make demo       the PS driver and the bring-up comparison on the virtual board (no hardware, no extra tools)
#   make demo-rtl   24 frames through the PS driver on the RTL of the whole relation path, with the cycles of each
#                   (needs verilator, g++ and make; the first run builds the simulation, about a minute)
#   make path       every scenario of the whole path as RTL, compared with ledger/rtl_path.json (four minutes)
#   make zynq       the overlay of the PYNQ-Z2 as RTL, from the processor's ports to the path, compared with
#                   ledger/zynq_overlay.json (a minute)
#   make hls-open   both IPs through the open HLS tool again, compared with hw/gen (needs Bambu; BAMBU=<executable>)
#   make rtl        RTL: lint of the shell and the control blocks, and the testbench of the deadline timer (needs Icarus Verilog)
#   make cosim      co-simulation of the relation path on the RTL shell, compared with ledger/rtl_cosim.json
#                   (needs Icarus Verilog and `pip install -e ".[hw]"`); COSIM="--only smoke --waves" passes options
#   make formal     proofs of the shell's blocks and the cone check of its layers, compared with ledger/rtl_formal.json
#   make synth-estimate  Yosys cell estimate of the shell, compared with ledger/rtl_synth.json
#   make synth-path the same for the whole path with both IPs (ten minutes)
#   make hw-open    path, zynq, rtl, cosim, formal and synth-estimate: everything about the hardware that runs with open tools
#   make smoke      a short look at everything that moves: both demos, then the smoke and driver runs of the
#                   co-simulation (needs the tools of `make path` and `make cosim`)
#   make notebook   execute notebooks/relation_path.ipynb on the virtual board (needs `pip install -e ".[notebook]"`)
#   make mutation   the complete mutation suite (every mutant of the kernels, the top levels and the RTL; slower than `make test`)
#   make numbers    recompute the paper's derived numbers from ledger/paper_reported.json
#   make tables     rewrite docs/TABLES.md (the paper's tables with the derived columns recomputed)
#   make campaign   rerun the smoke campaigns of the C++ kernels and compare them with ledger/model_campaign.json
#   make campaign-full  the recorded campaigns (minutes); rewrites ledger/model_campaign.json
#   make studies    rerun the model studies; rewrites ledger/model_studies.json
#   make figures    regenerate the paper's figures as PNG with CSV under outputs/ (needs `pip install -e ".[plots]"`)
#   make docs-figures  redraw the committed figures of docs/figures (block diagrams and data figures)
#   make clean      remove build products and generated outputs (not runs/)
#
# GNNACC (gnnacc/, a separate accelerator; see gnnacc/README.md). Its C++ needs ap_int.h:
# GNNACC_AP_INCLUDE=/path/to/HLS_arbitrary_Precision_Types/include, or XILINX_HLS set.
#
#   make gnnacc-test      the GNNACC tests (C++ parts skipped without ap_int.h)
#   make gnnacc-csim      its three testbenches for Q = 1, 2, 4, 8 in both build modes
#   make gnnacc-figures   redraw gnnacc/docs/figures

PYTHON ?= python3
GNNACC_AP_INCLUDE ?= $(if $(XILINX_HLS),$(XILINX_HLS)/include,)
ACCORD_AP_INCLUDE ?= $(GNNACC_AP_INCLUDE)

.PHONY: test csim csim-widths path zynq hls-open rtl cosim formal synth-estimate synth-path hw-open demo demo-rtl smoke notebook mutation numbers tables campaign campaign-full studies figures docs-figures clean gnnacc-test gnnacc-csim gnnacc-figures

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

zynq:
	$(PYTHON) hw/pynq_z2/run.py --check

hls-open:
	$(PYTHON) hls/bambu/build.py --check

rtl:
	$(MAKE) -C hw/rtl lint test

cosim:
	$(PYTHON) hw/sim/run.py --check $(COSIM)

formal:
	$(PYTHON) hw/formal/run.py --check

synth-estimate:
	$(PYTHON) hw/synth/run.py --check

synth-path:
	$(PYTHON) hw/synth/run.py --check --path

hw-open: path zynq rtl cosim formal synth-estimate

demo:
	$(PYTHON) hw/ps/bringup.py --virtual --test-contract --synthetic 200

demo-rtl:
	$(PYTHON) hw/path/run.py --only smoke

smoke: demo demo-rtl
	$(PYTHON) hw/sim/run.py --check --only smoke driver

notebook:
	$(PYTHON) -m pytest tests/test_notebooks.py

mutation:
	ACCORD_FULL_MUTATION=1 ACCORD_FULL_COSIM=1 $(PYTHON) -m pytest tests/test_hls_csim.py tests/test_overlay_flow.py \
	    tests/test_formal.py tests/test_cosim.py tests/test_model_campaign.py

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

gnnacc-test:
	GNNACC_AP_INCLUDE=$(GNNACC_AP_INCLUDE) $(PYTHON) -m pytest tests/test_gnnacc_hls.py tests/test_gnnacc_driver.py \
	    tests/test_gnnacc_tools.py tests/test_gnnacc_notebook.py tests/test_gnnacc_overlay_flow.py

gnnacc-csim:
	$(MAKE) -C gnnacc/hls csim AP_INCLUDE=$(GNNACC_AP_INCLUDE) PYTHON=$(PYTHON)

gnnacc-figures:
	$(PYTHON) gnnacc/docs/figures/make_figures.py

clean:
	rm -rf build outputs gnnacc/hls/build
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
