# Vitis HLS flow for the three ACCORD-IC IPs on the Ultra96-V2 (Zynq UltraScale+ ZU3EG).
#
#   vitis_hls -f hls/scripts/run_hls.tcl -tclargs <contract_dir> [golden.txt] [steps...]
#
#   <contract_dir>  directory holding the generated accord_contract.h
#                   (python contract/gen_contract.py --manifest <manifest> --out <contract_dir>/accord_contract.h)
#   golden.txt      golden vectors for the C simulation (make_golden.py writes them for the test contracts only)
#   steps           any of: csim csynth cosim export   (default: csim csynth)
#
# NOT RUN here. Vitis HLS is not installed in the environment this repository was developed in, so no
# synthesis, co-simulation or timing result exists for these IPs. The kernels build and pass the C
# simulation under g++ (make -C hls csim). Flow options (flow_target, clock uncertainty, cosim
# tracing) differ between Vitis releases; adjust them to the installed version.

set here      [file dirname [file normalize [info script]]]
set hls_root  [file normalize [file join $here ..]]
if {$argc < 1} { puts "usage: vitis_hls -f run_hls.tcl -tclargs <contract_dir> [golden.txt] [steps...]"; exit 1 }
set contract_dir [file normalize [lindex $argv 0]]
set golden ""
set steps {}
foreach a [lrange $argv 1 end] {
    if {[string match *.txt $a]} { set golden [file normalize $a] } else { lappend steps $a }
}
if {[llength $steps] == 0} { set steps {csim csynth} }

set part   xczu3eg-sbva484-1-e   ;# Ultra96-V2
set period 5.0                   ;# 200 MHz
set cflags "-std=c++17 -I$hls_root/include -I$contract_dir"

# one project per IP; each lists only the sources that IP may contain.
# accord_checker.cpp appears in the gate project solely to resolve checker_verify_token (the wire
# from the checker to the GCT allocate port); nothing else of it is reachable from the gate top.
array set top  {sidecar accord_sidecar_top checker accord_checker_top gate accord_gate_top}
array set srcs [list \
    sidecar [list src/accord_sidecar_top.cpp] \
    checker [list src/accord_checker_top.cpp src/accord_checker.cpp] \
    gate    [list src/accord_gate_top.cpp src/accord_gate.cpp src/accord_checker.cpp]]

if {[lsearch $steps csim] >= 0} {
    # C simulation of everything together, against the golden vectors
    open_project -reset proj_csim
    set_top accord_gate_top
    foreach f {src/accord_checker.cpp src/accord_gate.cpp src/accord_frame.cpp src/accord_sidecar_top.cpp
               src/accord_checker_top.cpp src/accord_gate_top.cpp} {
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

foreach name {sidecar checker gate} {
    if {[lsearch $steps csynth] < 0 && [lsearch $steps cosim] < 0 && [lsearch $steps export] < 0} continue
    open_project -reset proj_$name
    set_top $top($name)
    foreach f $srcs($name) { add_files [file join $hls_root $f] -cflags $cflags }
    open_solution -reset sol -flow_target vivado
    set_part $part
    create_clock -period $period -name default
    set_clock_uncertainty 12%
    if {[lsearch $steps csynth] >= 0} { csynth_design }
    if {[lsearch $steps export] >= 0} { export_design -format ip_catalog -output ip_$name.zip }
    close_project
}
exit
