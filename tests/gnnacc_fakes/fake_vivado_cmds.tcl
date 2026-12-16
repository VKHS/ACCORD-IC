# Stand-ins for the Vivado Tcl commands that gnnacc/ultra96_overlay/create_overlay.tcl calls.
# Used only by tests/test_gnnacc_overlay_flow.py to exercise the script's control flow (argument
# checks, board/IP discovery, reset-polarity check, timing gate, output files) without Vivado.
# They do not model Vivado; behaviour is chosen with FAKE_* environment variables:
#   FAKE_WNS, FAKE_WHS        worst setup / hold slack (default 0.5 / 0.02)
#   FAKE_IMPL_STATUS          impl_1 STATUS (default "write_bitstream Complete!")
#   FAKE_NO_BOARD=1           no Ultra96 board part
#   FAKE_NO_IPDEF=1           no gnnacc IP in the catalog
#   FAKE_EXT_RESET_HIGH       value read back from proc_sys_reset (default 1)
#   FAKE_HANDOFF              top (default) | sub (the hw_handoff .hwh lacks the PS) | none
#   FAKE_FIXTURES             folder with hwh_top.hwh / hwh_subdesign.hwh

proc fenv {n d} { if {[info exists ::env($n)] && $::env($n) ne ""} { return $::env($n) }; return $d }
set ::fake_props [dict create]
set ::fake_log {}
proc flog {args} { lappend ::fake_log $args }

proc create_project {name dir args} { set ::fake_proj_dir $dir; set ::fake_proj_name $name; file mkdir $dir; flog create_project $name }
proc current_project {} { return proj }
proc get_param {n} { return "" }
proc set_param {n v} { }
proc update_board_part_repo {} { }
proc get_board_parts {args} {
  if {[fenv FAKE_NO_BOARD 0] eq "1"} { return {} }
  set pat [lindex $args end]
  set all {avnet.com:ultra96v2:part0:1.2}
  set r {}
  foreach b $all { if {[string match $pat $b]} { lappend r $b } }
  return $r
}
proc update_ip_catalog {} { }
proc get_ipdefs {args} { if {[fenv FAKE_NO_IPDEF 0] eq "1"} { return {} }; return {xilinx.com:hls:gnnacc:1.0} }
proc create_bd_design {n} { flog create_bd_design $n }
proc create_bd_cell {args} { set name [lindex $args end]; flog create_bd_cell $name; return $name }
proc apply_bd_automation {args} { }
proc set_property {args} {
  if {[lindex $args 0] eq "-dict"} {
    set d [lindex $args 1]; set obj [lindex $args 2]
    foreach {k v} $d { dict set ::fake_props $obj $k $v }
  } else {
    lassign $args k v obj
    dict set ::fake_props $obj $k $v
  }
}
proc get_property {k obj} {
  switch -- $k {
    CONFIG.PSU__CRL_APB__PL0_REF_CTRL__ACT_FREQMHZ { return [fenv GNNACC_PL_MHZ 100].0 }
    CONFIG.C_EXT_RESET_HIGH { return [fenv FAKE_EXT_RESET_HIGH 1] }
    STATUS { return [fenv FAKE_IMPL_STATUS "write_bitstream Complete!"] }
    STATS.WNS { return [fenv FAKE_WNS 0.5] }
    STATS.WHS { return [fenv FAKE_WHS 0.02] }
    STATS.TNS { return [expr {min(0.0, [fenv FAKE_WNS 0.5] * 10)}] }
    STATS.THS { return [expr {min(0.0, [fenv FAKE_WHS 0.02] * 10)}] }
    SLACK { if {$obj eq "path_max"} { return [fenv FAKE_WNS 0.5] } else { return [fenv FAKE_WHS 0.02] } }
    NAME - OFFSET - RANGE { return "seg" }
    default { if {[dict exists $::fake_props $obj $k]} { return [dict get $::fake_props $obj $k] }; return "" }
  }
}
set ::fake_intf_pins {ps/M_AXI_HPM0_FPD ps/M_AXI_HPM1_FPD ps/S_AXI_HPC0_FPD ps/S_AXI_HPC1_FPD ps/S_AXI_HP0_FPD
  ps/S_AXI_HP1_FPD ps/S_AXI_HP2_FPD ps/S_AXI_HP3_FPD ps/S_AXI_LPD
  gnnacc_0/s_axi_control gnnacc_0/m_axi_gmem0 gnnacc_0/m_axi_gmem1 gnnacc_0/m_axi_gmem2 gnnacc_0/m_axi_gmem3
  gnnacc_0/m_axi_gmem4 gnnacc_0/m_axi_gmem5 sc_ctrl/S00_AXI sc_ctrl/M00_AXI sc_ddr/M00_AXI
  sc_ddr/S00_AXI sc_ddr/S01_AXI sc_ddr/S02_AXI sc_ddr/S03_AXI sc_ddr/S04_AXI sc_ddr/S05_AXI}
set ::fake_pins {ps/pl_clk0 ps/pl_resetn0 ps/maxihpm0_fpd_aclk ps/saxihpc0_fpd_aclk rst_ps/slowest_sync_clk
  rst_ps/ext_reset_in rst_ps/interconnect_aresetn rst_ps/peripheral_aresetn rst_inv/Op1 rst_inv/Res
  sc_ctrl/aclk sc_ddr/aclk sc_ctrl/aresetn sc_ddr/aresetn gnnacc_0/ap_clk gnnacc_0/ap_rst_n}
proc _match {list pat} { set r {}; foreach p $list { if {[string match $pat $p]} { lappend r $p } }; return $r }
proc get_bd_intf_pins {args} { return [_match $::fake_intf_pins [lindex $args end]] }
proc get_bd_pins {args} { return [_match $::fake_pins [lindex $args end]] }
proc connect_bd_intf_net {a b} {
  if {$a eq "" || $b eq ""} { error "connect_bd_intf_net: empty pin" }
  flog connect_bd_intf_net $a $b
}
proc connect_bd_net {a b} { if {$a eq "" || $b eq ""} { error "connect_bd_net: empty pin" }; flog connect_bd_net $a $b }
proc assign_bd_address {args} { flog assign_bd_address }
proc validate_bd_design {args} { }
proc get_bd_addr_spaces {args} { return {} }
proc get_bd_addr_segs {args} { return {} }
proc save_bd_design {args} { }
proc get_files {f} { return $f }
proc make_wrapper {args} { }
proc add_files {args} { }
proc update_compile_order {args} { }
proc launch_runs {args} {
  flog launch_runs {*}$args
  set h [file join $::fake_proj_dir "$::fake_proj_name.gen" sources_1 bd design_1 hw_handoff]
  file mkdir $h
  set fx [fenv FAKE_FIXTURES .]
  switch -- [fenv FAKE_HANDOFF top] {
    top  { file copy -force [file join $fx hwh_top.hwh] [file join $h design_1.hwh] }
    sub  { file copy -force [file join $fx hwh_subdesign.hwh] [file join $h design_1.hwh] }
    none { }
  }
}
proc wait_on_run {r} { }
proc get_runs {r} { return $r }
proc open_run {r} { flog open_run $r }
proc report_timing_summary {args} {
  set f [lindex $args [expr {[lsearch $args -file] + 1}]]
  set fh [open $f w]; puts $fh "constructed timing summary (fake Vivado): WNS [fenv FAKE_WNS 0.5] WHS [fenv FAKE_WHS 0.02]"; close $fh
}
proc report_utilization {args} { set f [lindex $args end]; set fh [open $f w]; puts $fh "constructed (fake Vivado)"; close $fh }
proc get_timing_paths {args} {
  if {[lsearch $args max] >= 0} { return path_max }
  return path_min
}
proc write_bitstream {args} {
  set f [lindex $args end]; set fh [open $f w]; puts $fh "fake bitstream"; close $fh; flog write_bitstream $f
}
proc write_hw_platform {args} {
  set f [lindex $args end]
  set d [file join [file dirname $f] xsa_staging]
  file mkdir [file join $d ip sc]
  set fx [fenv FAKE_FIXTURES .]
  file copy -force [file join $fx hwh_subdesign.hwh] [file join $d ip sc design_1_sc_ctrl_0.hwh]
  file copy -force [file join $fx hwh_top.hwh] [file join $d design_1.hwh]
  set fh [open [file join $d design_1_wrapper.bit] w]; puts $fh "fake bitstream"; close $fh
  exec sh -c "cd '$d' && zip -q -r '$f' ."
  file delete -force $d
}
proc version {args} { return "fake" }
