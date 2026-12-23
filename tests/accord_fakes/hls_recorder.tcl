# Recording stand-ins for the Vitis HLS commands hls/scripts/run_hls.tcl uses. Every call is appended to
# $env(ACCORD_FAKE_HLS_LOG) as one tab-separated line. FAKE_HLS_FAIL names a project whose csynth fails.
proc fenv {n d} { if {[info exists ::env($n)] && $::env($n) ne ""} { return $::env($n) }; return $d }
set ::rec [open [fenv ACCORD_FAKE_HLS_LOG /dev/null] a]
proc rec {args} { puts $::rec [join $args "\t"]; flush $::rec }
set ::proj ""
proc open_project {args} { set ::proj [lindex $args end]; file mkdir $::proj; rec project $::proj }
proc set_top {t} { rec top $::proj $t }
proc add_files {args} {
    set tb 0; set file ""; set cflags ""
    for {set i 0} {$i < [llength $args]} {incr i} {
        set a [lindex $args $i]
        if {$a eq "-tb"} { set tb 1 } elseif {$a eq "-cflags"} { incr i; set cflags [lindex $args $i] } else { set file $a }
    }
    if {![file exists $file]} { puts "ERROR: source $file does not exist"; exit 1 }
    rec [expr {$tb ? "tb" : "file"}] $::proj $file $cflags
}
proc open_solution {args} { rec solution $::proj [lindex $args end-2] }
proc set_part {p} { rec part $::proj $p }
proc create_clock {args} { rec clock $::proj [lindex $args 1] }
proc csim_design {args} { rec csim $::proj [lindex $args end] }
proc csynth_design {} {
    if {[fenv FAKE_HLS_FAIL ""] eq $::proj} { puts "ERROR: synthesis of $::proj failed"; exit 1 }
    rec csynth $::proj
}
proc export_design {args} {
    rec export $::proj {*}$args
    set ip [file join $::proj sol impl ip]
    file mkdir $ip
    set fh [open [file join $ip component.xml] w]; puts $fh "constructed by the stand-in for $::proj"; close $fh
    # the driver header of the exported IP, with one scalar and one array register
    set n [string map {proj_ xaccord_} $::proj]
    set src [file join $ip drivers ${n}_v1_0 src]
    file mkdir $src
    set fh [open [file join $src ${n}_hw.h] w]
    set u [string toupper $n]
    foreach {k v} {CONTROL_ADDR_AP_CTRL 0x00 CONTROL_ADDR_BURST_DATA 0x10 CONTROL_BITS_BURST_DATA 32
                   CONTROL_ADDR_COUNTERS_BASE 0x80 CONTROL_ADDR_COUNTERS_HIGH 0xff CONTROL_WIDTH_COUNTERS 32 CONTROL_DEPTH_COUNTERS 32} {
        puts $fh "#define ${u}_$k $v"
    }
    close $fh
}
proc close_project {} { rec close $::proj }
