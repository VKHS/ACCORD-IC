# Vivado block design of the ACCORD-IC relation-path overlay for the Ultra96-V2 (xczu3eg, 200 MHz).
#
#   vivado -mode batch -source hw/pl/accord_overlay.tcl -tclargs <ip_repo> <out_dir> [sbe_ip_repo]
#
#   <ip_repo>      where the two IPs come from: the directory with the exported Vitis HLS IPs
#                  (hls/scripts/run_hls.tcl ... export), or a directory with the Verilog of the open HLS flow (hw/gen,
#                  or what hls/bambu/build.py --out has written), which needs no Vitis HLS. The two come from the same
#                  sources and have the same pins; the rest of this script does not know which it was given
#   <out_dir>      project and results: accord.bit, accord.hwh, timing.json, utilization_by_layer.rpt
#   [sbe_ip_repo]  FINN stitched IP of the Stable Base Engine, added to the IP catalog for a full overlay; this
#                  script wires the relation-path overlay, in which the PS streams the base logits and the lattice
#
# The design has eight cells: the PS with its reset, two DMAs, the two HLS IPs, a constant, and `shell`, the
# RTL of hw/rtl/accord_pl_shell.v, which holds everything else. By trust layer (paper Fig. 1):
#   base         dma_base (base packets in, output packets out); in the shell base_fifo (the Base FIFO) and
#                out_fifo. Nothing of the producer is on this path: its copy of the base logits comes on its
#                own DMA channel
#   speculative  dma_producer, accord_producer; in the shell evidence_fifo, witness_fifo and payload_buffer,
#                the memory with the payload rows ("q8; guarded read port")
#   trusted      accord_checker (checker, GCT, replay, messages, shadow state, Commit); in the shell
#                deadline_timer
#   observer     in the shell: probe, which the PS reads over AXI4-Lite and which drives nothing else
# A grant has no net in this design: it is created and consumed inside accord_checker. The producer IP holds
# the write port of the payload buffer and the checker IP its read port, which it uses for granted rows only;
# payload reaches the trusted layer on no other way. The one signal from the trusted layer into the
# speculative one is the timer's count of retired frames, which the producer needs for its frame window.
#
# The shell is the same RTL that hw/sim simulates with cycle-level models of the two IPs, that hw/path simulates with
# the two IPs of the open HLS flow, and that hw/formal checks: its queues and its timer are proved, and the
# separation of its layers is read from its netlist.
#
# Queue depths are the paper's (Fig. 1), in packets, converted to words with the packet sizes of the contract.
# The design parameters come from the same manifest as the two IPs: contract/gen_contract.py --overlay-params
# writes them, and ACCORD_OVERLAY_PARAMS names that file. Without it the values of the paper's anchor are used.
# The script stops with an error when the routed design misses timing, so a bitstream that violates the
# clock is never written.
if {$argc < 2} { puts "usage: vivado -mode batch -source accord_overlay.tcl -tclargs <ip_repo> <out_dir> \[sbe_ip_repo\]"; exit 2 }
set ip_repo  [file normalize [lindex $argv 0]]
set out_dir  [file normalize [lindex $argv 1]]
set sbe_repo [expr {$argc > 2 ? [file normalize [lindex $argv 2]] : ""}]
set here     [file dirname [file normalize [info script]]]
set part     xczu3eg-sbva484-1-e

# packet sizes in 32-bit words (hls/include/accord_stream.h), queue depths in packets (Fig. 1), deadline in
# cycles (Table 4) and the number of frames the deadline timer can follow: the anchor of the paper
array set P {words_base 11 words_frame 523 words_evidence 257 words_witness 8 words_out 12 words_payload 512
             depth_base 4 depth_evidence 4 depth_witness 32 depth_out 4
             t_max 80000 t_guard 2032 timer_depth 8 hist_shift 12 clock_mhz 200}
if {[info exists ::env(ACCORD_OVERLAY_PARAMS)] && $::env(ACCORD_OVERLAY_PARAMS) ne ""} {
    if {![file exists $::env(ACCORD_OVERLAY_PARAMS)]} { puts "ERROR: $::env(ACCORD_OVERLAY_PARAMS) not found"; exit 1 }
    source $::env(ACCORD_OVERLAY_PARAMS)
}
set clock_mhz $P(clock_mhz)
proc fifo_words {n} { set d 16; while {$d < $n} { set d [expr {$d * 2}] }; return $d }
proc log2 {n} { set b 0; while {(1 << $b) < $n} { incr b }; return $b }
foreach q {base evidence witness out} { set fifo($q) [fifo_words [expr {$P(depth_$q) * $P(words_$q)}]] }
# every frame in the system needs a counter of the deadline timer: the frames the Base FIFO can hold, one
# entering and one being served
set in_system [expr {$fifo(base) / $P(words_base) + 2}]
if {$P(timer_depth) < $in_system} { puts "ERROR: timer_depth $P(timer_depth) is below the $in_system frames that can be in the system"; exit 1 }

file mkdir $out_dir
create_project -force accord_overlay [file join $out_dir project] -part $part
set open_hls [file exists [file join $ip_repo accord_checker_hls.v]]
set repos {}
if {!$open_hls} { lappend repos $ip_repo }
if {$sbe_repo ne ""} { lappend repos $sbe_repo }
set_property ip_repo_paths $repos [current_project]
update_ip_catalog
if {$open_hls} {
    # the generated Verilog with the initial contents of its memories, the wrappers and their register blocks
    add_files -norecurse [glob -directory $ip_repo *.v *.mem]
    foreach f {accord_producer_ip.v accord_checker_ip.v accord_ip_regs.v} { add_files -norecurse [file join $here .. rtl $f] }
} else {
    foreach ip {accord:hls:accord_producer:1.0 accord:hls:accord_checker:1.0} {
        if {[llength [get_ipdefs $ip]] == 0} { puts "ERROR: $ip not found in $ip_repo (run hls/scripts/run_hls.tcl ... export)"; exit 1 }
    }
}
foreach f {accord_axis_fifo.v accord_tdp_ram.v accord_deadline_timer.v accord_probe.v accord_pl_shell.v} {
    add_files -norecurse [file join $here .. rtl $f]
}
update_compile_order -fileset sources_1

create_bd_design accord
# ---------------------------------------------------------------- processing system, clock, reset
create_bd_cell -type ip -vlnv xilinx.com:ip:zynq_ultra_ps_e ps
set_property -dict [list CONFIG.PSU__CRL_APB__PL0_REF_CTRL__FREQMHZ $clock_mhz CONFIG.PSU__USE__M_AXI_GP0 1 \
    CONFIG.PSU__USE__S_AXI_GP0 1] [get_bd_cells ps]
create_bd_cell -type ip -vlnv xilinx.com:ip:proc_sys_reset rst
connect_bd_net [get_bd_pins ps/pl_clk0] [get_bd_pins rst/slowest_sync_clk]
connect_bd_net [get_bd_pins ps/pl_resetn0] [get_bd_pins rst/ext_reset_in]

# ---------------------------------------------------------------- the two HLS IPs
if {$open_hls} {
    create_bd_cell -type module -reference accord_producer_ip accord_producer
    create_bd_cell -type module -reference accord_checker_ip accord_checker
    set_property -dict [list CONFIG.AW_PAYLOAD [log2 [fifo_words $P(words_payload)]]] [get_bd_cells accord_producer]
    set_property -dict [list CONFIG.AW_PAYLOAD [log2 [fifo_words $P(words_payload)]]] [get_bd_cells accord_checker]
} else {
    create_bd_cell -type ip -vlnv accord:hls:accord_producer:1.0 accord_producer
    create_bd_cell -type ip -vlnv accord:hls:accord_checker:1.0 accord_checker
}
create_bd_cell -type ip -vlnv xilinx.com:ip:xlconstant fault_none
set_property -dict [list CONFIG.CONST_WIDTH 1 CONFIG.CONST_VAL 0] [get_bd_cells fault_none]

# ---------------------------------------------------------------- DMA: the PS moves frames, nothing else
create_bd_cell -type ip -vlnv xilinx.com:ip:axi_dma dma_base
set_property -dict [list CONFIG.c_include_sg 0 CONFIG.c_sg_length_width 26 CONFIG.c_include_mm2s 1 CONFIG.c_include_s2mm 1 \
    CONFIG.c_m_axis_mm2s_tdata_width 32 CONFIG.c_s_axis_s2mm_tdata_width 32] [get_bd_cells dma_base]
create_bd_cell -type ip -vlnv xilinx.com:ip:axi_dma dma_producer
set_property -dict [list CONFIG.c_include_sg 0 CONFIG.c_sg_length_width 26 CONFIG.c_include_mm2s 1 CONFIG.c_include_s2mm 0 \
    CONFIG.c_m_axis_mm2s_tdata_width 32] [get_bd_cells dma_producer]

# ---------------------------------------------------------------- the shell: queues, payload buffer, timer, probe
# Queue depths of Fig. 1 as address widths (a queue of the shell holds 2**AW + 1 words). The timer expires
# T_GUARD cycles before T_MAX: the longest step of the checker IP between two looks at it, and the output packet
# (accord/shell.py, guard()).
create_bd_cell -type module -reference accord_pl_shell shell
set_property -dict [list CONFIG.AW_BASE [log2 $fifo(base)] CONFIG.AW_EVIDENCE [log2 $fifo(evidence)] \
    CONFIG.AW_WITNESS [log2 $fifo(witness)] CONFIG.AW_OUT [log2 $fifo(out)] \
    CONFIG.AW_PAYLOAD [log2 [fifo_words $P(words_payload)]] CONFIG.T_MAX $P(t_max) CONFIG.T_GUARD $P(t_guard) \
    CONFIG.BASE_WORDS $P(words_base) CONFIG.OUT_WORDS $P(words_out) CONFIG.TIMER_DEPTH $P(timer_depth) \
    CONFIG.HIST_SHIFT $P(hist_shift)] [get_bd_cells shell]

# ---------------------------------------------------------------- streams
# base logits: PS -> Base FIFO -> checker. Nothing of the speculative layer is on this path.
connect_bd_intf_net [get_bd_intf_pins dma_base/M_AXIS_MM2S] [get_bd_intf_pins shell/s_base]
connect_bd_intf_net [get_bd_intf_pins shell/m_base] [get_bd_intf_pins accord_checker/s_base]
# the producer's packets (a copy of the base logits, then the lattice): PS -> producer, on its own channel
connect_bd_intf_net [get_bd_intf_pins dma_producer/M_AXIS_MM2S] [get_bd_intf_pins accord_producer/s_frame]
# evidence (score words) and witness records: producer -> queue -> checker
connect_bd_intf_net [get_bd_intf_pins accord_producer/m_evidence] [get_bd_intf_pins shell/s_evidence]
connect_bd_intf_net [get_bd_intf_pins shell/m_evidence] [get_bd_intf_pins accord_checker/s_evidence]
connect_bd_intf_net [get_bd_intf_pins accord_producer/m_witness] [get_bd_intf_pins shell/s_witness]
connect_bd_intf_net [get_bd_intf_pins shell/m_witness] [get_bd_intf_pins accord_checker/s_witness]
# visible logits: checker -> output queue -> PS
connect_bd_intf_net [get_bd_intf_pins accord_checker/m_out] [get_bd_intf_pins shell/s_out]
connect_bd_intf_net [get_bd_intf_pins shell/m_out] [get_bd_intf_pins dma_base/S_AXIS_S2MM]

# ---------------------------------------------------------------- payload buffer (speculative layer)
# Both IPs address the memory through an HLS bram interface (32-bit byte addresses). Port A of the shell is
# the write port, held by the producer IP. Port B is the guarded read port, held by the checker IP: the shell
# has no write enable and no data input on that side, so the two pins of the checker's interface that could
# write stay unconnected. The PS has no port to the memory.
connect_bd_net [get_bd_pins accord_producer/payload_Addr_A] [get_bd_pins shell/pa_addr]
connect_bd_net [get_bd_pins accord_producer/payload_EN_A] [get_bd_pins shell/pa_en]
connect_bd_net [get_bd_pins accord_producer/payload_WEN_A] [get_bd_pins shell/pa_we]
connect_bd_net [get_bd_pins accord_producer/payload_Din_A] [get_bd_pins shell/pa_din]
connect_bd_net [get_bd_pins shell/pa_dout] [get_bd_pins accord_producer/payload_Dout_A]
connect_bd_net [get_bd_pins accord_checker/payload_Addr_A] [get_bd_pins shell/pb_addr]
connect_bd_net [get_bd_pins accord_checker/payload_EN_A] [get_bd_pins shell/pb_en]
connect_bd_net [get_bd_pins shell/pb_dout] [get_bd_pins accord_checker/payload_Dout_A]

# ---------------------------------------------------------------- deadline, fault input, retired frames
connect_bd_net [get_bd_pins shell/expired] [get_bd_pins accord_checker/deadline_expired]
connect_bd_net [get_bd_pins fault_none/dout] [get_bd_pins accord_checker/fault_in]
# frames that have left the gate: the producer's frame window keeps it from writing a slot that is still in use
connect_bd_net [get_bd_pins shell/retired] [get_bd_pins accord_producer/retired]

# ---------------------------------------------------------------- clock, reset, AXI4-Lite and DMA memory
foreach c {accord_producer/ap_clk accord_checker/ap_clk shell/clk dma_base/s_axi_lite_aclk dma_base/m_axi_mm2s_aclk
           dma_base/m_axi_s2mm_aclk dma_producer/s_axi_lite_aclk dma_producer/m_axi_mm2s_aclk
           ps/maxihpm0_fpd_aclk ps/saxihpc0_fpd_aclk} {
    connect_bd_net [get_bd_pins ps/pl_clk0] [get_bd_pins $c]
}
foreach r {accord_producer/ap_rst_n accord_checker/ap_rst_n shell/rst_n dma_base/axi_resetn dma_producer/axi_resetn} {
    connect_bd_net [get_bd_pins rst/peripheral_aresetn] [get_bd_pins $r]
}
# the PS reaches the control registers of the DMAs and the IPs, and the probe of the shell
foreach s {dma_base/S_AXI_LITE dma_producer/S_AXI_LITE accord_producer/s_axi_control accord_checker/s_axi_control shell/s_axi} {
    apply_bd_automation -rule xilinx.com:bd_rule:axi4 -config [list Master /ps/M_AXI_HPM0_FPD Clk_master Auto Clk_slave Auto \
        Clk_xbar Auto intc_ip {New AXI SmartConnect} master_apm 0] [get_bd_intf_pins $s]
}
foreach m {dma_base/M_AXI_MM2S dma_base/M_AXI_S2MM dma_producer/M_AXI_MM2S} {
    apply_bd_automation -rule xilinx.com:bd_rule:axi4 -config [list Master /$m Clk_master Auto Clk_slave Auto Clk_xbar Auto \
        intc_ip {New AXI SmartConnect} master_apm 0] [get_bd_intf_pins ps/S_AXI_HPC0_FPD]
}
assign_bd_address
validate_bd_design
save_bd_design

# ---------------------------------------------------------------- implementation
make_wrapper -files [get_files accord.bd] -top
add_files -norecurse [file join $out_dir project accord_overlay.gen sources_1 bd accord hdl accord_wrapper.v]
update_compile_order -fileset sources_1
launch_runs impl_1 -to_step write_bitstream -jobs 4
wait_on_run impl_1
open_run impl_1
report_timing_summary -file [file join $out_dir timing_summary.rpt]
# ownership by trust layer, as the paper's Table 4 reports it (the queues, the memory and the timer are one
# level below the shell)
report_utilization -hierarchical -hierarchical_depth 3 -file [file join $out_dir utilization_by_layer.rpt]
set wns [get_property SLACK [get_timing_paths -max_paths 1 -nworst 1 -setup]]
set fh [open [file join $out_dir timing.json] w]
puts $fh "{\"clock_mhz\": $clock_mhz, \"wns_ns\": $wns, \"timing_met\": [expr {$wns >= 0 ? "true" : "false"}]}"
close $fh
if {$wns < 0} { puts "ERROR: timing not met at $clock_mhz MHz (WNS $wns ns); no bitstream is delivered"; exit 1 }
file copy -force [file join $out_dir project accord_overlay.runs impl_1 accord_wrapper.bit] [file join $out_dir accord.bit]
file copy -force [file join $out_dir project accord_overlay.gen sources_1 bd accord hw_handoff accord.hwh] [file join $out_dir accord.hwh]
puts "overlay written to $out_dir (WNS $wns ns at $clock_mhz MHz)"
