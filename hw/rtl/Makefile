# The hand-written RTL with Icarus Verilog.
#   make -C hw/rtl lint    every module compiles without a warning: the shell, the base engine, the DMA and the control logic
#   make -C hw/rtl test    the testbench of the deadline timer
# The base engine against the integer model: hw/sbe. The accelerator: hw/path. The overlay from port to port: hw/ultra96. Proofs:
# hw/formal. Cell estimate: hw/synth.
BUILD ?= ../../build
SHELL_RTL = accord_pl_shell.v accord_axis_fifo.v accord_tdp_ram.v accord_probe.v accord_deadline_timer.v accord_frame_tap.v
ENGINE_RTL = accord_sbe_stage.v accord_sbe_sum.v accord_sbe_requant.v accord_axis_fifo.v
ENDS_RTL = accord_sbe_head.v accord_sbe_input.v accord_sbe_requant.v accord_axis_fifo.v
AROUND_RTL = accord_dma.v accord_dma_mm2s.v accord_dma_s2mm.v accord_axis_fifo.v accord_reg_bridge.v accord_axil_decoder.v accord_ip_regs.v accord_marker.v
LOG = $(BUILD)/lint.log
lint:
	mkdir -p $(BUILD)
	: > $(LOG)
	iverilog -g2005-sv -Wall -Wno-timescale -s accord_pl_shell -o $(BUILD)/lint_shell $(SHELL_RTL) 2>> $(LOG)
	iverilog -g2005-sv -Wall -Wno-timescale -s accord_sbe_stage -o $(BUILD)/lint_engine $(ENGINE_RTL) 2>> $(LOG)
	iverilog -g2005-sv -Wall -Wno-timescale -s accord_sbe_head -s accord_sbe_input -o $(BUILD)/lint_ends $(ENDS_RTL) 2>> $(LOG)
	iverilog -g2005-sv -Wall -Wno-timescale -s accord_dma -s accord_reg_bridge -s accord_axil_decoder -s accord_ip_regs -s accord_marker -o $(BUILD)/lint_around $(AROUND_RTL) 2>> $(LOG)
	if command -v verilator > /dev/null; then for t in accord_pl_shell accord_sbe_input accord_sbe_stage accord_sbe_head accord_dma \
	    accord_reg_bridge accord_axil_decoder accord_ip_regs accord_marker; do verilator --lint-only -Wall -Wno-UNUSEDSIGNAL -Wno-WIDTHEXPAND -y . --top-module $$t $$t.v 2>> $(LOG) || true; done; fi
	cat $(LOG); test ! -s $(LOG)
test:
	mkdir -p $(BUILD)
	iverilog -g2005 -Wall -o $(BUILD)/tb_deadline_timer accord_deadline_timer.v tb_deadline_timer.v
	vvp $(BUILD)/tb_deadline_timer | tee $(BUILD)/tb_deadline_timer.log
	grep -q '^PASS' $(BUILD)/tb_deadline_timer.log
.PHONY: lint test
