# Vitis HLS project script for the two IPs (paper Fig. 3a: "HLS: 2 IPs, producer, checker").
#
#   vitis_hls -f hls/scripts/run_hls.tcl -tclargs <contract_dir> [golden.txt] [steps...]
#
#   <contract_dir>   directory holding the generated accord_contract.h (contract/gen_contract.py)
#   golden.txt       golden vectors of scripts/make_golden.py; needed for csim
#   steps            any of: csim csynth export   (default: csim csynth)
#
# csim runs the whole testbench (kernels, attacks, the two top levels stream to stream) in one project.
# csynth and export run once per IP; export writes the IP and its Verilog. The overlay of this repository takes the Verilog of the open
# HLS flow (hw/ultra96/collect.py); docs/HARDWARE.md says what these would need to take its place. The producer IP is built from the sidecar's sources only and the checker IP from
# the checker's and the gate's: neither project lists a source file of the other.
set here      [file dirname [file normalize [info script]]]
set hls_root  [file normalize [file join $here ..]]
# the tool passes either the arguments after -tclargs or its whole command line; take what follows -tclargs
set args $argv
set k [lsearch -exact $args -tclargs]
if {$k >= 0} { set args [lrange $args [expr {$k + 1}] end] }
if {[llength $args] < 1} { puts "usage: vitis_hls -f run_hls.tcl -tclargs <contract_dir> \[golden.txt\] \[steps...\]"; exit 1 }
set contract_dir [file normalize [lindex $args 0]]
if {![file exists [file join $contract_dir accord_contract.h]]} { puts "ERROR: no accord_contract.h in $contract_dir (contract/gen_contract.py)"; exit 1 }
set golden ""
set steps {}
foreach a [lrange $args 1 end] {
    if {[string match *.txt $a]} { set golden [file normalize $a] } else { lappend steps $a }
}
if {[llength $steps] == 0} { set steps {csim csynth} }

set part   xczu3eg-sbva484-1-e   ;# Ultra96-V2
set period 5.0                   ;# 200 MHz
set cflags "-std=c++17 -I$hls_root/include -I$contract_dir"
array set top  {producer accord_producer checker accord_checker}
array set srcs [list \
    producer [list src/accord_producer_top.cpp] \
    checker  [list src/accord_checker_top.cpp src/accord_checker.cpp src/accord_gate.cpp]]

if {[lsearch $steps csim] >= 0} {
    open_project -reset proj_csim
    set_top accord_checker
    foreach f {src/accord_checker.cpp src/accord_gate.cpp src/accord_frame.cpp src/accord_producer_top.cpp
               src/accord_checker_top.cpp} {
        add_files [file join $hls_root $f] -cflags $cflags
    }
    add_files -tb [file join $hls_root tb/tb_accord.cpp] -cflags $cflags
    open_solution -reset sol -flow_target vivado
    set_part $part
    create_clock -period $period -name default
    if {$golden eq ""} { puts "csim needs the golden vectors (a .txt argument)"; exit 1 }
    csim_design -argv $golden
    close_project
}

foreach name {producer checker} {
    if {[lsearch $steps csynth] < 0 && [lsearch $steps export] < 0} continue
    open_project -reset proj_$name
    set_top $top($name)
    foreach f $srcs($name) { add_files [file join $hls_root $f] -cflags $cflags }
    open_solution -reset sol -flow_target vivado
    set_part $part
    create_clock -period $period -name default
    csynth_design
    if {[lsearch $steps export] >= 0} {
        export_design -format ip_catalog -vendor accord -library hls -version 1.0 -display_name "ACCORD-IC $name"
    }
    close_project
}
exit
