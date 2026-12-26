# Vivado: the overlay of the Ultra96-V2 (xczu3eg, 200 MHz).
#
#   vivado -mode batch -source hw/ultra96/overlay.tcl -tclargs <verilog> <out_dir>
#
#   <verilog>   the directory hw/ultra96/collect.py has filled: RTL, generated IPs, base engine, memory images, parameters.tcl
#   <out_dir>   project and results: accord.bit, accord.hwh, timing.json, timing_summary.rpt, utilization.rpt
#
# The clock is the paper's, 200 MHz. ACCORD_CLOCK_MHZ in the environment asks for another one, for a first try on a board say; the
# deadline stays the contract's number of cycles then, and lasts longer.
#
# ACCORD_MARKER=1 adds a cell that listens to the accelerator and brings two marks to the low-speed connector of the board, for an instrument
# that measures the power of the supply rails from outside (hw/rtl/accord_marker.v, hw/measure/README.md).
#
# The block design has three cells: the PS, its reset, and `accord`, the module hw/rtl/accord_ultra96.v, which holds the whole
# accelerator with its DMA. Two AXI connections join them: M_AXI_HPM0_FPD to the registers, and the DMA to S_AXI_HP0_FPD. The
# PS moves images and results and reads counters; nothing else leaves the programmable logic.
#
# Trust layers (paper Fig. 1) are hierarchy levels of `accord`, so the utilisation report shows what each of them takes:
#   accelerator/base_engine                         the Stable Base Engine
#   accelerator/relation_path/producer              speculative layer: trunk, admission, NRE, CA-ARCS
#   accelerator/relation_path/checker_ip            trusted gate: checker, GCT, replay, messages, shadow state, Commit
#   accelerator/relation_path/shell                 the queues, the payload buffer, the deadline timer, the probe
#
# The script ends with an error when the routed design misses timing, so a bitstream that violates the clock is never written.
if {$argc != 2} { puts "usage: vivado -mode batch -source overlay.tcl -tclargs <verilog> <out_dir>"; exit 2 }
set verilog   [file normalize [lindex $argv 0]]
set out_dir   [file normalize [lindex $argv 1]]
set part      xczu3eg-sbva484-1-e
set clock_mhz [expr {[info exists ::env(ACCORD_CLOCK_MHZ)] ? $::env(ACCORD_CLOCK_MHZ) : 200}]
if {![file exists [file join $verilog parameters.tcl]]} { puts "ERROR: $verilog holds no design (hw/ultra96/collect.py)"; exit 1 }
source [file join $verilog parameters.tcl]

file mkdir $out_dir
create_project -force accord_overlay [file join $out_dir project] -part $part
add_files -norecurse [glob -directory $verilog *.v]
# the memories read their initial contents by file name
add_files -norecurse [glob -directory $verilog *.mem]
set_property file_type {Memory Initialization Files} [get_files *.mem]
update_compile_order -fileset sources_1

create_bd_design accord_bd
# ---------------------------------------------------------------- the PS: one clock, one master port, one memory port
create_bd_cell -type ip -vlnv xilinx.com:ip:zynq_ultra_ps_e ps
set_property -dict [list CONFIG.PSU__CRL_APB__PL0_REF_CTRL__FREQMHZ $clock_mhz CONFIG.PSU__FPGA_PL0_ENABLE 1 \
    CONFIG.PSU__USE__M_AXI_GP0 1 CONFIG.PSU__MAXIGP0__DATA_WIDTH 32 CONFIG.PSU__USE__M_AXI_GP1 0 CONFIG.PSU__USE__M_AXI_GP2 0 \
    CONFIG.PSU__USE__S_AXI_GP2 1 CONFIG.PSU__SAXIGP2__DATA_WIDTH 64] [get_bd_cells ps]
create_bd_cell -type ip -vlnv xilinx.com:ip:proc_sys_reset rst
connect_bd_net [get_bd_pins ps/pl_clk0] [get_bd_pins rst/slowest_sync_clk]
connect_bd_net [get_bd_pins ps/pl_resetn0] [get_bd_pins rst/ext_reset_in]

# ---------------------------------------------------------------- the accelerator with its DMA
create_bd_cell -type module -reference accord_ultra96 accord
set config {}
foreach {name value} [array get P] { lappend config CONFIG.$name $value }
set_property -dict $config [get_bd_cells accord]
foreach pin {accord/clk ps/maxihpm0_fpd_aclk ps/saxihp0_fpd_aclk} { connect_bd_net [get_bd_pins ps/pl_clk0] [get_bd_pins $pin] }
connect_bd_net [get_bd_pins rst/peripheral_aresetn] [get_bd_pins accord/rst_n]
connect_bd_intf_net [get_bd_intf_pins ps/M_AXI_HPM0_FPD] [get_bd_intf_pins accord/s_ctl]
connect_bd_intf_net [get_bd_intf_pins accord/m_mem] [get_bd_intf_pins ps/S_AXI_HP0_FPD]

# ---------------------------------------------------------------- the marks for an instrument on the supply rails, if they are wanted
set marked [expr {[info exists ::env(ACCORD_MARKER)] && $::env(ACCORD_MARKER) eq "1"}]
if {$marked} {
    add_files -norecurse [file join [file dirname [file normalize [info script]]] .. rtl accord_marker.v]
    update_compile_order -fileset sources_1
    create_bd_cell -type module -reference accord_marker marker
    set_property -dict [list CONFIG.IMAGE_WORDS $P(IMAGE_WORDS) CONFIG.OUT_WORDS $P(OUT_WORDS)] [get_bd_cells marker]
    connect_bd_net [get_bd_pins ps/pl_clk0] [get_bd_pins marker/clk]
    connect_bd_net [get_bd_pins rst/peripheral_aresetn] [get_bd_pins marker/rst_n]
    connect_bd_net [get_bd_pins accord/moving] [get_bd_pins marker/moving]
    # Bank 26 of the ZU3EG, 1.8 V. The pins are HD_GPIO_6 and HD_GPIO_13 of the Ultra96-V2, pins 29 and 30 of its low-speed connector
    set constraints [open [file join $out_dir marker.xdc] w]
    foreach {mark pin} {busy A6 frame C7} {
        create_bd_port -dir O mark_$mark
        connect_bd_net [get_bd_pins marker/$mark] [get_bd_ports mark_$mark]
        puts $constraints "set_property -dict {PACKAGE_PIN $pin IOSTANDARD LVCMOS18} \[get_ports mark_$mark\]"
        puts $constraints "set_false_path -to \[get_ports mark_$mark\]"
    }
    close $constraints
    add_files -fileset constrs_1 -norecurse [file join $out_dir marker.xdc]
}

# the registers where accord/ultra96.py looks for them, and the DDR memory for the DMA
assign_bd_address -offset 0xA0000000 -range 64K -target_address_space [get_bd_addr_spaces ps/Data] [get_bd_addr_segs accord/s_ctl/*]
assign_bd_address
validate_bd_design
save_bd_design

# ---------------------------------------------------------------- implementation
make_wrapper -files [get_files accord_bd.bd] -top
add_files -norecurse [glob [file join $out_dir project accord_overlay.gen sources_1 bd accord_bd hdl accord_bd_wrapper.v]]
set_property top accord_bd_wrapper [current_fileset]
update_compile_order -fileset sources_1
# One synthesis run for everything, so that its options reach the accelerator as well. It optimises across the hierarchy and names
# the cells after it, so the report can still say what each layer takes. Registers may move through logic, and the implementation
# goes on improving paths after routing.
set_property synth_checkpoint_mode None [get_files accord_bd.bd]
set_property STEPS.SYNTH_DESIGN.ARGS.RETIMING true [get_runs synth_1]
set_property strategy Performance_ExplorePostRoutePhysOpt [get_runs impl_1]
launch_runs impl_1 -to_step write_bitstream -jobs 4
wait_on_run impl_1
open_run impl_1
report_timing_summary -file [file join $out_dir timing_summary.rpt]
report_utilization -hierarchical -hierarchical_depth 6 -file [file join $out_dir utilization.rpt]
set wns [get_property SLACK [get_timing_paths -max_paths 1 -nworst 1 -setup]]
set fh [open [file join $out_dir timing.json] w]
set extra [expr {$marked ? {, "marker": true} : {}}]
puts $fh "{\"clock_mhz\": $clock_mhz, \"wns_ns\": $wns, \"timing_met\": [expr {$wns >= 0 ? "true" : "false"}]$extra}"
close $fh
if {$wns < 0} { puts "ERROR: timing not met at $clock_mhz MHz (WNS $wns ns); no bitstream is delivered"; exit 1 }
file copy -force [file join $out_dir project accord_overlay.runs impl_1 accord_bd_wrapper.bit] [file join $out_dir accord.bit]
file copy -force [file join $out_dir project accord_overlay.gen sources_1 bd accord_bd hw_handoff accord_bd.hwh] [file join $out_dir accord.hwh]
puts "overlay written to $out_dir (WNS $wns ns at $clock_mhz MHz)"
