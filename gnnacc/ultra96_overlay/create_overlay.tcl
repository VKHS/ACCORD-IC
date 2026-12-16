# create_overlay.tcl - Ultra96(-V2) PYNQ overlay for the GNNACC HLS IP (Vivado batch mode)
#
#   vivado -mode batch -source create_overlay.tcl -tclargs <hls_work_dir> <qbits> [out_dir]
#
# Block design (docs/ARCHITECTURE.md, figure "SoC"):
#   zynq_ultra_ps_e (Ultra96-V2 board preset)  pl_clk0 = GNNACC_PL_MHZ (default 100 MHz)
#     M_AXI_HPM0_FPD -> sc_ctrl (SmartConnect 1x1) -> gnnacc_0/s_axi_control   (AXI-Lite registers)
#     gnnacc_0/m_axi_gmem0..5 -> sc_ddr (SmartConnect 6x1) -> S_AXI_HPC0_FPD   (PS DDR)
#     pl_resetn0 -> NOT -> proc_sys_reset (active-high ext reset) -> aresetn / ap_rst_n
#
# Outputs in <out_dir> (only when implementation completed and timing is met):
#   gnnacc_q<Q>.bit, gnnacc_q<Q>.hwh (the top-level block-design handoff PYNQ needs),
#   gnnacc_q<Q>.xsa, timing_summary.rpt, utilization.rpt, timing.json
# A design with negative setup or hold slack stops the build with an error and no .bit in
# <out_dir>; GNNACC_ALLOW_TIMING_FAIL=1 writes the files anyway (timing.json then says so).
#
# Environment: GNNACC_PL_MHZ (PL clock, MHz; must match the HLS clock= of the IP),
#              GNNACC_JOBS (parallel implementation jobs, default 4), GNNACC_ALLOW_TIMING_FAIL.

proc die {msg} {
  puts "ERROR: $msg"
  exit 1
}
proc env_or {name default} {
  if {[info exists ::env($name)] && $::env($name) ne ""} { return $::env($name) }
  return $default
}

if { $argc < 2 } {
  puts "Usage: vivado -mode batch -source create_overlay.tcl -tclargs <hls_work_dir> <qbits> \[out_dir\]"
  exit 2
}
set hls_workdir [file normalize [lindex $argv 0]]
set qbits [lindex $argv 1]
if { [lsearch -exact {1 2 4 8} $qbits] < 0 } { die "qbits must be one of 1, 2, 4, 8 (got '$qbits')" }
if { $argc >= 3 } {
  set out_dir [file normalize [lindex $argv 2]]
} else {
  set out_dir [file normalize [format "./overlay_out_q%s" $qbits]]
}
file mkdir $out_dir

set PART "xczu3eg-sbva484-1-i"     ;# Ultra96 / Ultra96-V2: Zynq UltraScale+ ZU3EG
set PL_MHZ [env_or GNNACC_PL_MHZ 100]
set JOBS [env_or GNNACC_JOBS 4]
set ALLOW_TIMING_FAIL [expr {[env_or GNNACC_ALLOW_TIMING_FAIL 0] eq "1"}]

# ----------------------------------------------------------------------------- board files
# The Ultra96-V2 board preset configures DDR, MIO and the PS-PL AXI ports. ensure_board_files.sh
# clones Avnet's board definitions into ultra96_overlay/board_files/bdf.
set _script_dir [file normalize [file dirname [info script]]]
set _local_board_repo [file normalize [file join $_script_dir "board_files" "bdf"]]
if { [file isdirectory $_local_board_repo] } {
  puts "INFO: Using local Vivado board repo: $_local_board_repo"
  set _rp {}
  catch { set _rp [get_param board.repoPaths] }
  catch { set_param board.repoPaths [lsort -unique [concat $_rp [list $_local_board_repo]]] }
  catch { update_board_part_repo }
} else {
  puts "WARNING: Local board repo not found at $_local_board_repo (run ultra96_overlay/ensure_board_files.sh)"
}

set proj_name [format "gnnacc_q%s" $qbits]
set proj_dir [file normalize [file join $out_dir [format "vivado_%s" $proj_name]]]
if { [file exists $proj_dir] } { file delete -force $proj_dir }
# Remove the deliverables of an earlier build first, so a failed build leaves none behind.
foreach f [list "$proj_name.bit" "$proj_name.hwh" "$proj_name.xsa" timing.json timing_summary.rpt utilization.rpt] {
  file delete -force [file join $out_dir $f]
}

puts "[clock format [clock seconds]] : Creating project $proj_name ($PART)"
create_project $proj_name $proj_dir -part $PART -force

set board_candidates [get_board_parts -quiet *ultra96v2*]
if { [llength $board_candidates] == 0 } { set board_candidates [get_board_parts -quiet *ultra96*] }
set filtered {}
foreach bp $board_candidates {
  if { [string match "avnet.com:*" $bp] || [string match "em.avnet.com:*" $bp] } { lappend filtered $bp }
}
if { [llength $filtered] > 0 } { set board_candidates $filtered }
if { [llength $board_candidates] == 0 } {
  die "Ultra96(-V2) Vivado board files were not found. Run: bash ultra96_overlay/ensure_board_files.sh"
}
set board_part [lindex $board_candidates 0]
puts "INFO: Using board_part '$board_part'"
set_property board_part $board_part [current_project]

# ----------------------------------------------------------------------------- HLS IP
set ip_repo [file normalize [file join $hls_workdir "hls" "impl" "ip"]]
if { ![file exists $ip_repo] } { die "HLS IP repo not found: $ip_repo (run the HLS C synthesis first)" }
set_property ip_repo_paths $ip_repo [current_project]
update_ip_catalog
set candidates [get_ipdefs -all -filter {NAME =~ *gnnacc*}]
if { [llength $candidates] == 0 } { die "No gnnacc IP definition in $ip_repo" }
set ip_vlnv [lindex $candidates 0]
puts "INFO: Using IP: $ip_vlnv"

# ----------------------------------------------------------------------------- block design
set bd_name "design_1"
create_bd_design $bd_name
set ps [create_bd_cell -type ip -vlnv xilinx.com:ip:zynq_ultra_ps_e:3.5 ps]
if { [catch { apply_bd_automation -rule xilinx.com:bd_rule:zynq_ultra_ps_e -config {apply_board_preset "1"} $ps } err] } {
  die "Failed to apply the Ultra96 board preset: $err"
}
catch { apply_bd_automation -rule xilinx.com:bd_rule:zynq_ultra_ps_e -config {make_external "FIXED_IO, DDR"} $ps } _

# PL clock 0. The HLS IP was scheduled for clock=10ns (100 MHz); a different GNNACC_PL_MHZ must
# come with a matching HLS clock, and the timing check below decides whether it closes.
if { [catch { set_property CONFIG.PSU__CRL_APB__PL0_REF_CTRL__FREQMHZ $PL_MHZ $ps } err] } {
  puts "WARNING: could not set the PL0 clock frequency: $err"
}
catch { set_property CONFIG.PSU__FPGA_PL0_ENABLE {1} $ps } _
set pl0_actual ""
catch { set pl0_actual [get_property CONFIG.PSU__CRL_APB__PL0_REF_CTRL__ACT_FREQMHZ $ps] }
puts "INFO: PL0 clock requested $PL_MHZ MHz, configured '$pl0_actual' MHz"

# PS slave ports for PL -> DDR traffic (PSU__USE__S_AXI_GP0..6 = HPC0/1, HP0..3, LPD; PG201),
# 128-bit wide. Only one is connected below (the first S_AXI_HPC*_FPD found).
foreach i {0 1 2 3 4 5 6} {
  catch { set_property -dict [list CONFIG.PSU__USE__S_AXI_GP$i {1} CONFIG.PSU__SAXIGP${i}__DATA_WIDTH {128}] $ps } _
}
puts "INFO: PS S_AXI* interfaces: [get_bd_intf_pins -quiet "$ps/S_AXI*"]"

set gnn [create_bd_cell -type ip -vlnv $ip_vlnv gnnacc_0]

proc pick_bd_intf_pin {cell candidates} {
  foreach n $candidates {
    set p [get_bd_intf_pins -quiet [format "%s/%s" $cell $n]]
    if { [llength $p] > 0 } { return [lindex [lsort -dictionary $p] 0] }
  }
  return ""
}

# Control: PS master -> SmartConnect -> s_axi_control
set sc_ctrl [create_bd_cell -type ip -vlnv xilinx.com:ip:smartconnect:1.0 sc_ctrl]
set_property -dict [list CONFIG.NUM_MI {1} CONFIG.NUM_SI {1}] $sc_ctrl
set ps_ctrl [pick_bd_intf_pin $ps {M_AXI_HPM0_FPD M_AXI_HPM0_LPD M_AXI_HPM1_FPD M_AXI_HPM1_LPD M_AXI_HPM0}]
if { $ps_ctrl eq "" } { die "No PS M_AXI_HPM* interface for the control path" }
connect_bd_intf_net $ps_ctrl [get_bd_intf_pins $sc_ctrl/S00_AXI]
connect_bd_intf_net [get_bd_intf_pins $sc_ctrl/M00_AXI] [get_bd_intf_pins $gnn/s_axi_control]

# Data: every m_axi of the IP -> SmartConnect -> one PS DDR port
set m_axi_pins [lsort -dictionary [get_bd_intf_pins -quiet $gnn/m_axi_*]]
set num_si [llength $m_axi_pins]
if { $num_si < 1 } { die "No m_axi_* ports on gnnacc_0" }
puts "INFO: gnnacc_0 AXI masters ($num_si): $m_axi_pins"
set sc_ddr [create_bd_cell -type ip -vlnv xilinx.com:ip:smartconnect:1.0 sc_ddr]
set_property -dict [list CONFIG.NUM_MI {1} CONFIG.NUM_SI $num_si] $sc_ddr
set ps_ddr [pick_bd_intf_pin $ps {S_AXI_HPC*_FPD S_AXI_HP*_FPD S_AXI_HPC* S_AXI_HP* S_AXI_ACP_FPD S_AXI_ACP}]
if { $ps_ddr eq "" } { die "No PS S_AXI_HP*/HPC*/ACP interface for DDR" }
puts "INFO: DDR port: $ps_ddr"
for {set i 0} {$i < $num_si} {incr i} {
  connect_bd_intf_net [lindex $m_axi_pins $i] [get_bd_intf_pins [format "sc_ddr/S%02d_AXI" $i]]
}
connect_bd_intf_net [get_bd_intf_pins $sc_ddr/M00_AXI] $ps_ddr

# Clock and reset
set pl_clk0 [get_bd_pins -quiet $ps/pl_clk0]
if { [llength $pl_clk0] == 0 } { die "PS pl_clk0 pin not found" }
set rst [create_bd_cell -type ip -vlnv xilinx.com:ip:proc_sys_reset:5.0 rst_ps]
connect_bd_net $pl_clk0 [get_bd_pins $rst/slowest_sync_clk]
set ps_resetn ""
foreach cand {pl_resetn0 pl_resetn1 pl_resetn2 pl_resetn3 pl_resetn} {
  set p [get_bd_pins -quiet [format "%s/%s" $ps $cand]]
  if { [llength $p] > 0 } { set ps_resetn [lindex $p 0]; break }
}
if { $ps_resetn eq "" } { die "No PS pl_resetn* pin" }
# The inverted (active-high) reset needs proc_sys_reset's ext_reset_in to be active high.
# That is the IP's default; it is set and read back here so the design does not depend on it.
set rst_inv [create_bd_cell -type ip -vlnv xilinx.com:ip:util_vector_logic:2.0 rst_inv]
set_property -dict [list CONFIG.C_OPERATION {not} CONFIG.C_SIZE {1}] $rst_inv
connect_bd_net $ps_resetn [get_bd_pins $rst_inv/Op1]
connect_bd_net [get_bd_pins $rst_inv/Res] [get_bd_pins $rst/ext_reset_in]
catch { set_property CONFIG.C_EXT_RESET_HIGH {1} $rst } _

catch { connect_bd_net $pl_clk0 [get_bd_pins $ps/maxihpm0_fpd_aclk] } _
catch { connect_bd_net $pl_clk0 [get_bd_pins $ps/maxihpm1_fpd_aclk] } _
foreach p [get_bd_pins -quiet "$ps/saxi*_aclk"] { catch { connect_bd_net $pl_clk0 $p } _ }
connect_bd_net $pl_clk0 [get_bd_pins $sc_ctrl/aclk]
connect_bd_net $pl_clk0 [get_bd_pins $sc_ddr/aclk]
connect_bd_net $pl_clk0 [get_bd_pins $gnn/ap_clk]
connect_bd_net [get_bd_pins $rst/interconnect_aresetn] [get_bd_pins $sc_ctrl/aresetn]
connect_bd_net [get_bd_pins $rst/interconnect_aresetn] [get_bd_pins $sc_ddr/aresetn]
connect_bd_net [get_bd_pins $rst/peripheral_aresetn] [get_bd_pins $gnn/ap_rst_n]

# Address map: gives s_axi_control its BASEADDR/HIGHADDR in the .hwh (PYNQ's ip_dict needs it)
# and maps PS DDR into the address space of every m_axi master.
assign_bd_address
validate_bd_design
set ext_high ""
catch { set ext_high [get_property CONFIG.C_EXT_RESET_HIGH $rst] }
if { $ext_high eq "0" } { die "proc_sys_reset ext_reset_in is active low, but it is driven by the inverted pl_resetn0" }
puts "INFO: proc_sys_reset C_EXT_RESET_HIGH = '$ext_high'"
catch {
  foreach seg [get_bd_addr_segs -quiet -of_objects [get_bd_addr_spaces -quiet $ps/Data]] {
    puts "INFO: address segment [get_property NAME $seg] offset [get_property OFFSET $seg] range [get_property RANGE $seg]"
  }
}
save_bd_design

make_wrapper -files [get_files $proj_dir/$proj_name.srcs/sources_1/bd/$bd_name/$bd_name.bd] -top
add_files -norecurse $proj_dir/$proj_name.gen/sources_1/bd/$bd_name/hdl/${bd_name}_wrapper.v
update_compile_order -fileset sources_1

# ----------------------------------------------------------------------------- implementation
puts "[clock format [clock seconds]] : Launching synthesis + implementation ($JOBS jobs)"
launch_runs impl_1 -to_step write_bitstream -jobs $JOBS
wait_on_run impl_1
set status [get_property STATUS [get_runs impl_1]]
puts "INFO: impl_1 status: $status"
if { [string first "write_bitstream Complete" $status] < 0 } { die "Implementation did not complete: $status" }
open_run impl_1

# ----------------------------------------------------------------------------- timing gate
report_timing_summary -max_paths 10 -report_unconstrained -file [file join $out_dir timing_summary.rpt]
report_utilization -file [file join $out_dir utilization.rpt]
proc worst_slack {kind} {
  set p [get_timing_paths -quiet -delay_type $kind -max_paths 1 -nworst 1]
  if { [llength $p] == 0 } { return "" }
  return [get_property SLACK [lindex $p 0]]
}
set wns [worst_slack max]
set whs [worst_slack min]
if { $wns eq "" } { set wns [get_property STATS.WNS [get_runs impl_1]] }
if { $whs eq "" } { set whs [get_property STATS.WHS [get_runs impl_1]] }
set tns [get_property STATS.TNS [get_runs impl_1]]
set ths [get_property STATS.THS [get_runs impl_1]]
set met [expr { $wns ne "" && $whs ne "" && $wns >= 0 && $whs >= 0 }]
puts "INFO: timing WNS=$wns ns TNS=$tns ns WHS=$whs ns THS=$ths ns -> [expr {$met ? {met} : {NOT MET}}]"
proc jnum {v} { if { [string is double -strict $v] } { return $v } else { return "\"$v\"" } }
set fh [open [file join $out_dir timing.json] w]
puts $fh "{"
puts $fh "  \"design\": \"$proj_name\", \"part\": \"$PART\", \"board_part\": \"$board_part\", \"qbits\": $qbits,"
puts $fh "  \"pl_clock_mhz_requested\": [jnum $PL_MHZ], \"pl_clock_mhz_configured\": [jnum $pl0_actual],"
puts $fh "  \"wns_ns\": [jnum $wns], \"tns_ns\": [jnum $tns], \"whs_ns\": [jnum $whs], \"ths_ns\": [jnum $ths],"
puts $fh "  \"timing_met\": [expr {$met ? {true} : {false}}], \"allowed_to_fail\": [expr {$ALLOW_TIMING_FAIL ? {true} : {false}}],"
puts $fh "  \"vivado\": \"[version -short]\", \"date\": \"[clock format [clock seconds] -format {%Y-%m-%dT%H:%M:%S}]\""
puts $fh "}"
close $fh
if { !$met && !$ALLOW_TIMING_FAIL } {
  die "timing not met (WNS=$wns ns, WHS=$whs ns): no bitstream written to $out_dir. See timing_summary.rpt;\
 GNNACC_ALLOW_TIMING_FAIL=1 writes it anyway."
}
if { !$met } { puts "WARNING: timing not met; writing the bitstream because GNNACC_ALLOW_TIMING_FAIL=1" }

# ----------------------------------------------------------------------------- deliverables
set out_bit [file normalize [file join $out_dir [format "%s.bit" $proj_name]]]
write_bitstream -force $out_bit
set out_xsa [file normalize [file join $out_dir [format "%s.xsa" $proj_name]]]
if { [catch { write_hw_platform -fixed -include_bit -force -file $out_xsa } res] } {
  puts "WARNING: write_hw_platform failed: $res"
}
# The top-level block-design handoff (not a SmartConnect sub-design's): PYNQ needs the PS in it.
set hwh_out [file normalize [file join $out_dir [format "%s.hwh" $proj_name]]]
set hwh_dir [file join $proj_dir [format "%s.gen" $proj_name] "sources_1" "bd" $bd_name "hw_handoff"]
set copied 0
foreach cand [list [file join $hwh_dir "${bd_name}.hwh"] [file join $hwh_dir "${bd_name}_wrapper.hwh"]] {
  if { [file exists $cand] } {
    file copy -force $cand $hwh_out
    puts "INFO: Copied top-level HWH to $hwh_out (from $cand)"
    set copied 1
    break
  }
}
if { !$copied } { puts "WARNING: no top-level HWH in $hwh_dir; build_overlay.sh extracts it from the XSA" }

puts "SUCCESS: Overlay build finished"
puts "  BIT: $out_bit"
puts "  XSA: $out_xsa"
puts "  timing: WNS=$wns ns WHS=$whs ns ([file join $out_dir timing_summary.rpt])"
exit 0
