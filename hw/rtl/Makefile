# The RTL of the relation-path shell with Icarus Verilog.
#   make -C hw/rtl lint    the shell and its blocks compile without a warning
#   make -C hw/rtl test    the testbench of the deadline timer
# Co-simulation of the whole shell: hw/sim. Proofs: hw/formal. Cell estimate: hw/synth.
BUILD ?= ../../build
SHELL_RTL = accord_pl_shell.v accord_axis_fifo.v accord_tdp_ram.v accord_probe.v accord_deadline_timer.v
lint:
	mkdir -p $(BUILD)
	iverilog -g2005 -Wall -o $(BUILD)/shell_lint $(SHELL_RTL) 2> $(BUILD)/shell_lint.log; cat $(BUILD)/shell_lint.log
	test ! -s $(BUILD)/shell_lint.log
test:
	mkdir -p $(BUILD)
	iverilog -g2005 -Wall -o $(BUILD)/tb_deadline_timer accord_deadline_timer.v tb_deadline_timer.v
	vvp $(BUILD)/tb_deadline_timer | tee $(BUILD)/tb_deadline_timer.log
	grep -q '^PASS' $(BUILD)/tb_deadline_timer.log
.PHONY: lint test
