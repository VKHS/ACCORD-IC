# C simulation of the ACCORD-IC kernels against the Python reference.
#
#   make -C hls csim        generate contracts + golden vectors, build, run the testbenches
#   make -C hls golden      only regenerate the golden vectors
#   make -C hls campaign    seeded honest and fault-injection campaigns of tb/campaign.cpp on both design
#                           points (FRAMES=20000 SEED=7); exits non-zero on any identity or visibility event
#   make -C hls campaign-bin   only build the two campaign programs
#   make -C hls csim-manifest MANIFEST=contract.json
#                           the same for one deployed contract (Contract.to_json(), e.g. the output of
#                           python -m accord.export.cli): header, vectors for that contract, build, run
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
SRCS     := $(HLS)/src/accord_checker.cpp $(HLS)/src/accord_gate.cpp $(HLS)/src/accord_frame.cpp \
            $(HLS)/src/accord_sidecar_top.cpp $(HLS)/src/accord_checker_top.cpp $(HLS)/src/accord_gate_top.cpp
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
	$(CXX) $(CXXFLAGS) -I$(HLS)/include -I$(BUILD)/include_$(1) $(SRCS) $(TB) -o $$@
.PHONY: csim-$(1)
csim-$(1): $(BUILD)/tb_accord_$(1) $(BUILD)/golden_$(1).txt
	$(BUILD)/tb_accord_$(1) $(BUILD)/golden_$(1).txt
$(BUILD)/campaign_$(1): $(BUILD)/include_$(1)/accord_contract.h $(HDRS) $(KERNELS) $(CAMPAIGN)
	$(CXX) $(CXXFLAGS) -I$(HLS)/include -I$(BUILD)/include_$(1) $(KERNELS) $(CAMPAIGN) -o $$@
.PHONY: campaign-$(1)
campaign-$(1): $(BUILD)/campaign_$(1)
	$(BUILD)/campaign_$(1) honest --frames $(FRAMES) --seed $(SEED) > $(BUILD)/campaign_$(1)_honest.json
	$(BUILD)/campaign_$(1) attack --frames $(FRAMES) --seed $(SEED) > $(BUILD)/campaign_$(1)_attack.json
	@echo "campaign $(1): zero events in $(FRAMES) frames; results in $(BUILD)/campaign_$(1)_{honest,attack}.json"
endef
$(foreach k,$(KINDS),$(eval $(call KIND_RULES,$(k))))

# One deployed contract, given as a manifest file.
ifdef MANIFEST
MAN_ABS := $(abspath $(MANIFEST))
$(BUILD)/include_manifest/accord_contract.h: $(GEN) $(MAN_ABS)
	$(PYTHON) $(GEN) --manifest $(MAN_ABS) --out $@
$(BUILD)/golden_manifest.txt: $(BUILD)/include_manifest/accord_contract.h $(ROOT)/scripts/make_golden.py $(MAN_ABS) $(wildcard $(ROOT)/accord/*.py)
	$(PYTHON) $(ROOT)/scripts/make_golden.py --contract $(MAN_ABS) --out $@ --seed $(SEED) --scale $(SCALE) --stats $(BUILD)/golden_manifest_stats.json > /dev/null
$(BUILD)/tb_accord_manifest: $(BUILD)/include_manifest/accord_contract.h $(HDRS) $(SRCS) $(TB)
	$(CXX) $(CXXFLAGS) -I$(HLS)/include -I$(BUILD)/include_manifest $(SRCS) $(TB) -o $@
.PHONY: csim-manifest
csim-manifest: $(BUILD)/tb_accord_manifest $(BUILD)/golden_manifest.txt
	$(BUILD)/tb_accord_manifest $(BUILD)/golden_manifest.txt
else
.PHONY: csim-manifest
csim-manifest:
	@echo "usage: make -C hls csim-manifest MANIFEST=contract.json" >&2; exit 2
endif

.PHONY: csim golden contract clean campaign campaign-bin
csim: $(addprefix csim-,$(KINDS))
campaign: $(addprefix campaign-,$(KINDS))
campaign-bin: $(foreach k,$(KINDS),$(BUILD)/campaign_$(k))
golden: $(foreach k,$(KINDS),$(BUILD)/golden_$(k).txt)
contract: $(foreach k,$(KINDS),$(BUILD)/include_$(k)/accord_contract.h)
clean:
	rm -rf $(foreach k,$(KINDS) manifest,$(BUILD)/tb_accord_$(k) $(BUILD)/golden_$(k).txt $(BUILD)/golden_$(k)_stats.json $(BUILD)/include_$(k))
