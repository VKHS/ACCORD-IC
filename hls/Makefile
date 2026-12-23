# C simulation of the ACCORD-IC kernels and the two IP top levels against the Python reference.
#
#   make -C hls csim        generate contracts + golden vectors, build, run the testbenches
#   make -C hls csim-range  the same with every narrowed signal checked against the width derived for it
#   make -C hls csim-apint AP_INCLUDE=<dir with ap_int.h>
#                           the same with the signals passed through ap_int<W>, as in synthesis
#   make -C hls golden      only regenerate the golden vectors
#   make -C hls campaign    seeded honest and fault-injection campaigns of tb/campaign.cpp on both design
#                           points (FRAMES=20000 SEED=7); exits non-zero on any identity or visibility event
#   make -C hls campaign-bin   only build the two campaign programs
#   make -C hls csim-manifest MANIFEST=contract.json [CHECK=range | CHECK=apint AP_INCLUDE=<dir>]
#                           the same for one deployed contract (Contract.to_json(), e.g. the output of
#                           python -m accord.export.cli): header, vectors for that contract, build, run;
#                           CHECK selects the range-checked or the ap_int build
#   make -C hls clean
#
# Nothing here needs Vitis: the kernels are plain C++17, compiled with g++ for the C simulation.
# Two design points are simulated: "test" (the anchor dimensions, N = 16, D = 128) and "stress"
# (other dimensions, sigma = 0, s_msg = 0, a 20-bit shadow state), each with its own generated
# contract header and its own golden vectors. SEED / SCALE change the vector suites.
ROOT     := $(abspath $(dir $(lastword $(MAKEFILE_LIST)))/..)
HLS      := $(ROOT)/hls
BUILD    ?= $(ROOT)/build
PYTHON   ?= python3
CXX      ?= g++
SEED     ?= 7
SCALE    ?= 1.0
CXXFLAGS ?= -std=c++17 -O2 -Wall -Wextra -Wno-unknown-pragmas -Wno-unused-label
SIMINC   := -I$(HLS)/sim          # hls::stream for a plain compiler; Vitis HLS brings its own
SRCS     := $(HLS)/src/accord_checker.cpp $(HLS)/src/accord_gate.cpp $(HLS)/src/accord_frame.cpp \
            $(HLS)/src/accord_producer_top.cpp $(HLS)/src/accord_checker_top.cpp
TB       := $(HLS)/tb/tb_accord.cpp
KERNELS  := $(HLS)/src/accord_checker.cpp $(HLS)/src/accord_gate.cpp $(HLS)/src/accord_frame.cpp
CAMPAIGN := $(HLS)/tb/campaign.cpp
FRAMES   ?= 20000
HDRS     := $(wildcard $(HLS)/include/*.h)
GEN      := $(ROOT)/contract/gen_contract.py
PYSRC    := $(ROOT)/accord/demo.py $(ROOT)/accord/contract.py $(ROOT)/accord/config.py

KINDS    := test stress
define KIND_RULES
$(BUILD)/include_$(1)/accord_contract.h: $(GEN) $(PYSRC)
	$(PYTHON) $(GEN) --$(1)-contract --out $$@
$(BUILD)/golden_$(1).txt: $(BUILD)/include_$(1)/accord_contract.h $(ROOT)/scripts/make_golden.py $(wildcard $(ROOT)/accord/*.py)
	$(PYTHON) $(ROOT)/scripts/make_golden.py --contract $(1) --out $$@ --seed $(SEED) --scale $(SCALE) --stats $(BUILD)/golden_$(1)_stats.json > /dev/null
$(BUILD)/tb_accord_$(1): $(BUILD)/include_$(1)/accord_contract.h $(HDRS) $(SRCS) $(TB)
	$(CXX) $(CXXFLAGS) -I$(HLS)/include $(SIMINC) -I$(BUILD)/include_$(1) $(SRCS) $(TB) -o $$@
.PHONY: csim-$(1)
csim-$(1): $(BUILD)/tb_accord_$(1) $(BUILD)/golden_$(1).txt
	$(BUILD)/tb_accord_$(1) $(BUILD)/golden_$(1).txt
# the same testbench with every narrowed signal checked against its derived width (accord/widths.py)
$(BUILD)/tb_accord_range_$(1): $(BUILD)/include_$(1)/accord_contract.h $(HDRS) $(SRCS) $(TB)
	$(CXX) $(CXXFLAGS) -DACCORD_RANGE_CHECK -I$(HLS)/include $(SIMINC) -I$(BUILD)/include_$(1) $(SRCS) $(TB) -o $$@
.PHONY: csim-range-$(1)
csim-range-$(1): $(BUILD)/tb_accord_range_$(1) $(BUILD)/golden_$(1).txt
	$(BUILD)/tb_accord_range_$(1) $(BUILD)/golden_$(1).txt
# ... and with the signals passed through ap_int<W> (AP_INCLUDE: directory holding ap_int.h)
$(BUILD)/tb_accord_apint_$(1): $(BUILD)/include_$(1)/accord_contract.h $(HDRS) $(SRCS) $(TB)
	$(CXX) $(CXXFLAGS) -Wno-unused-parameter -Wno-deprecated-declarations -DACCORD_AP_INT -I$(AP_INCLUDE) -I$(HLS)/include $(SIMINC) \
	    -I$(BUILD)/include_$(1) $(SRCS) $(TB) -o $$@
.PHONY: csim-apint-$(1)
csim-apint-$(1): $(BUILD)/tb_accord_apint_$(1) $(BUILD)/golden_$(1).txt
	$(BUILD)/tb_accord_apint_$(1) $(BUILD)/golden_$(1).txt
$(BUILD)/campaign_$(1): $(BUILD)/include_$(1)/accord_contract.h $(HDRS) $(KERNELS) $(CAMPAIGN)
	$(CXX) $(CXXFLAGS) -I$(HLS)/include -I$(BUILD)/include_$(1) $(KERNELS) $(CAMPAIGN) -o $$@
.PHONY: campaign-$(1)
campaign-$(1): $(BUILD)/campaign_$(1)
	$(BUILD)/campaign_$(1) honest --frames $(FRAMES) --seed $(SEED) > $(BUILD)/campaign_$(1)_honest.json
	$(BUILD)/campaign_$(1) attack --frames $(FRAMES) --seed $(SEED) > $(BUILD)/campaign_$(1)_attack.json
	@echo "campaign $(1): zero events in $(FRAMES) frames; results in $(BUILD)/campaign_$(1)_{honest,attack}.json"
endef
$(foreach k,$(KINDS),$(eval $(call KIND_RULES,$(k))))

# One deployed contract, given as a manifest file. What is built for it carries the digest of the file in its name, so
# that another manifest never meets what was built for this one.
ifdef MANIFEST
MAN_ABS := $(abspath $(MANIFEST))
MAN_KEY := manifest_$(shell $(PYTHON) -c "import hashlib, sys; print(hashlib.sha256(open(sys.argv[1], 'rb').read()).hexdigest()[:12])" $(MAN_ABS))
$(BUILD)/include_$(MAN_KEY)/accord_contract.h: $(GEN) $(MAN_ABS)
	$(PYTHON) $(GEN) --manifest $(MAN_ABS) --out $@
$(BUILD)/golden_$(MAN_KEY).txt: $(BUILD)/include_$(MAN_KEY)/accord_contract.h $(ROOT)/scripts/make_golden.py $(wildcard $(ROOT)/accord/*.py)
	$(PYTHON) $(ROOT)/scripts/make_golden.py --contract $(MAN_ABS) --out $@ --seed $(SEED) --scale $(SCALE) --stats $(BUILD)/golden_$(MAN_KEY)_stats.json > /dev/null
CHECK ?= none
CHECK_FLAGS_none  :=
CHECK_FLAGS_range := -DACCORD_RANGE_CHECK
CHECK_FLAGS_apint := -DACCORD_AP_INT -Wno-unused-parameter -Wno-deprecated-declarations -I$(AP_INCLUDE)
ifeq ($(filter $(CHECK),none range apint),)
$(error CHECK must be range or apint)
endif
$(BUILD)/tb_accord_$(MAN_KEY)_$(CHECK): $(BUILD)/include_$(MAN_KEY)/accord_contract.h $(HDRS) $(SRCS) $(TB)
	$(CXX) $(CXXFLAGS) $(CHECK_FLAGS_$(CHECK)) -DACCORD_ANY_CONTRACT -I$(HLS)/include $(SIMINC) -I$(BUILD)/include_$(MAN_KEY) $(SRCS) $(TB) -o $@
.PHONY: csim-manifest
csim-manifest: $(BUILD)/tb_accord_$(MAN_KEY)_$(CHECK) $(BUILD)/golden_$(MAN_KEY).txt
	$(BUILD)/tb_accord_$(MAN_KEY)_$(CHECK) $(BUILD)/golden_$(MAN_KEY).txt
else
.PHONY: csim-manifest
csim-manifest:
	@echo "usage: make -C hls csim-manifest MANIFEST=contract.json" >&2; exit 2
endif

.PHONY: csim csim-range csim-apint golden contract clean campaign campaign-bin
csim: $(addprefix csim-,$(KINDS))
csim-range: $(addprefix csim-range-,$(KINDS))
csim-apint: $(addprefix csim-apint-,$(KINDS))
campaign: $(addprefix campaign-,$(KINDS))
campaign-bin: $(foreach k,$(KINDS),$(BUILD)/campaign_$(k))
golden: $(foreach k,$(KINDS),$(BUILD)/golden_$(k).txt)
contract: $(foreach k,$(KINDS),$(BUILD)/include_$(k)/accord_contract.h)
clean:
	rm -rf $(foreach k,$(KINDS),$(BUILD)/tb_accord_$(k) $(BUILD)/golden_$(k).txt $(BUILD)/golden_$(k)_stats.json $(BUILD)/include_$(k)) \
	    $(foreach k,$(KINDS),$(BUILD)/tb_accord_range_$(k) $(BUILD)/tb_accord_apint_$(k) $(BUILD)/campaign_$(k)) \
	    $(wildcard $(BUILD)/tb_accord_manifest_*) $(wildcard $(BUILD)/golden_manifest_*) $(wildcard $(BUILD)/include_manifest_*)
