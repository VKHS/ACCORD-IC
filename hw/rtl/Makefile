# Simulation of the RTL blocks of the trusted layer with Icarus Verilog.
#   make -C hw/rtl test
BUILD ?= ../../build
test:
	mkdir -p $(BUILD)
	iverilog -g2005 -Wall -o $(BUILD)/tb_deadline_timer accord_deadline_timer.v tb_deadline_timer.v
	vvp $(BUILD)/tb_deadline_timer | tee $(BUILD)/tb_deadline_timer.log
	grep -q '^PASS' $(BUILD)/tb_deadline_timer.log
.PHONY: test
