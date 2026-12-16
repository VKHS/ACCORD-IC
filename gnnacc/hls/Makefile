# g++ C simulation of the GNNACC kernel and its testbenches (no Vitis needed).
#
#   make csim AP_INCLUDE=/path/to/include     every testbench x Q in {1,2,4,8} x {csim, synth}
#   make cora AP_INCLUDE=...                  Cora-sized single-layer case (GNNACC_TB_CORA=1)
#   make sanitize AP_INCLUDE=...              tb_gnnacc under AddressSanitizer + UBSan
#   make mutation AP_INCLUDE=...              kernel mutants must all be detected (slow)
#   make clean
#
# AP_INCLUDE is a directory that holds ap_int.h: the Vitis HLS include directory
# ($XILINX_HLS/include, used automatically when XILINX_HLS is set) or the include/ directory of
# a checkout of https://github.com/Xilinx/HLS_arbitrary_Precision_Types.
#
# Mode "csim" is what Vitis C simulation compiles (validation passes on). Mode "synth" compiles
# the kernel the way C synthesis sees it (GNNACC_ENABLE_VALIDATION=0); the testbenches must pass
# in both, which is what makes them valid for C/RTL co-simulation.
#
# The Vitis flow itself uses the hls_config_*.cfg files in this directory (see ../README.md).

AP_INCLUDE ?= $(if $(XILINX_HLS),$(XILINX_HLS)/include,)
CXX ?= g++
# -Wno-(maybe-)uninitialized / -Wno-int-in-bool-context: false positives inside the ap_int headers
# (checked with valgrind memcheck); -Wall -Wextra stay on for the GNNACC sources.
CXXFLAGS ?= -std=c++14 -O2 -Wall -Wextra -Wno-unknown-pragmas -Wno-maybe-uninitialized -Wno-uninitialized -Wno-int-in-bool-context
BUILD ?= build
QS ?= 1 2 4 8
TBS ?= tb_gnnacc tb_gnnacc_3layer tb_gnnacc_sweep
MODES ?= csim synth
PYTHON ?= python3

KERNEL := gnnacc_gcn_qbits_channels.cpp
HDRS := gnnacc.hpp tb_ref.hpp
MODE_FLAGS_csim :=
MODE_FLAGS_synth := -DGNNACC_ENABLE_VALIDATION=0

.PHONY: csim cora sanitize mutation clean check-ap runner

check-ap:
	@if [ -z "$(AP_INCLUDE)" ] || [ ! -f "$(AP_INCLUDE)/ap_int.h" ]; then \
	  echo "ap_int.h not found: set AP_INCLUDE (or XILINX_HLS); see the Makefile header" >&2; exit 2; fi

# $(1)=testbench $(2)=Q $(3)=mode
define TB_RULE
$(BUILD)/$(1)_q$(2)_$(3): $(KERNEL) $(1).cpp $(HDRS) | check-ap
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) -isystem "$(AP_INCLUDE)" -I. -DGNNACC_Q_BITS=$(2) $(MODE_FLAGS_$(3)) $(KERNEL) $(1).cpp -o $$@
CSIM_RUNS += run-$(1)-q$(2)-$(3)
.PHONY: run-$(1)-q$(2)-$(3)
run-$(1)-q$(2)-$(3): $(BUILD)/$(1)_q$(2)_$(3)
	@$$(abspath $$<) > $(BUILD)/$(1)_q$(2)_$(3).log 2>&1 || { tail -n 30 $(BUILD)/$(1)_q$(2)_$(3).log; echo "FAIL $(1) Q=$(2) $(3)"; exit 1; }
	@printf "%-18s Q=%s %-5s %s\n" $(1) $(2) $(3) "$$$$(tail -n 1 $(BUILD)/$(1)_q$(2)_$(3).log)"
endef
$(foreach tb,$(TBS),$(foreach q,$(QS),$(foreach m,$(MODES),$(eval $(call TB_RULE,$(tb),$(q),$(m))))))

csim: $(CSIM_RUNS)

cora: $(KERNEL) tb_gnnacc.cpp $(HDRS) | check-ap
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) -isystem "$(AP_INCLUDE)" -I. -DGNNACC_Q_BITS=8 -DMAX_NODES=4096 -DMAX_EDGES=65536 -DMAX_F_IN=1536 $(KERNEL) tb_gnnacc.cpp -o $(BUILD)/tb_gnnacc_cora
	GNNACC_TB_CORA=1 $(abspath $(BUILD))/tb_gnnacc_cora | tail -n 3

sanitize: $(KERNEL) tb_gnnacc.cpp $(HDRS) | check-ap
	@mkdir -p $(BUILD)
	$(CXX) -std=c++14 -O1 -g -fsanitize=address,undefined -fno-omit-frame-pointer -isystem "$(AP_INCLUDE)" -I. -DGNNACC_Q_BITS=8 $(KERNEL) tb_gnnacc.cpp -o $(BUILD)/tb_gnnacc_san
	ASAN_OPTIONS=detect_leaks=0 $(abspath $(BUILD))/tb_gnnacc_san > $(BUILD)/tb_gnnacc_san.log 2>&1; rc=$$?; \
	  n=$$(grep -E 'runtime error|AddressSanitizer' $(BUILD)/tb_gnnacc_san.log | grep -v 'ap_private.h' | wc -l); \
	  echo "exit $$rc, sanitizer reports outside the ap_int headers: $$n"; test $$rc -eq 0 -a $$n -eq 0

# Case runner used by the Python differential test (tests/test_gnnacc_hls.py).
runner: $(BUILD)/tb_case_runner_q1 $(BUILD)/tb_case_runner_q2 $(BUILD)/tb_case_runner_q4 $(BUILD)/tb_case_runner_q8
$(BUILD)/tb_case_runner_q%: $(KERNEL) tb_case_runner.cpp gnnacc.hpp | check-ap
	@mkdir -p $(BUILD)
	$(CXX) $(CXXFLAGS) -isystem "$(AP_INCLUDE)" -I. -DGNNACC_Q_BITS=$* $(KERNEL) tb_case_runner.cpp -o $@

mutation: | check-ap
	$(PYTHON) mutation_test.py --ap-include "$(AP_INCLUDE)" --workdir $(BUILD)/mutation

clean:
	rm -rf $(BUILD)
