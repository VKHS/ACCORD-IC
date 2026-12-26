# Recording stand-ins for the Vivado commands hw/ultra96/overlay.tcl uses. Every cell, property and connection is
# appended to $env(ACCORD_FAKE_LOG) as one tab-separated line. Environment: FAKE_WNS (slack reported by the "routed
# design", default 0.42).
proc fenv {n d} { if {[info exists ::env($n)] && $::env($n) ne ""} { return $::env($n) }; return $d }
set ::rec [open [fenv ACCORD_FAKE_LOG /dev/null] w]
proc rec {args} { puts $::rec [join $args "\t"]; flush $::rec }

proc create_project {args} { set ::proj_dir [lindex $args 2]; file mkdir $::proj_dir; rec project [lindex $args 1] [lindex $args end] }
proc current_project {} { return proj }
proc current_fileset {} { return sources_1 }
proc add_files {args} { foreach f [lindex $args end] { rec file $f } }      ;# one file or a list of them
proc update_compile_order {args} { }
proc create_bd_design {n} { rec design $n }
proc create_bd_cell {args} {
    set name [lindex $args end]
    set kind ""
    foreach {k v} [lrange $args 0 end-1] { if {$k eq "-vlnv" || $k eq "-reference"} { set kind $v } }
    rec cell $name $kind
    return $name
}
proc get_bd_cells {x} { return $x }
proc get_bd_pins {x} { return $x }
proc get_bd_intf_pins {x} { return $x }
proc get_files {x} { return $x }
proc set_property {args} {
    if {[lindex $args 0] eq "-dict"} {
        foreach {k v} [lindex $args 1] { rec prop [lindex $args 2] $k $v }
    } else {
        rec prop [lindex $args 2] [lindex $args 0] [lindex $args 1]
    }
}
proc connect_bd_intf_net {a b} { rec intf $a $b }
proc connect_bd_net {a b} { rec net $a $b }
proc create_bd_port {args} { rec port [lindex $args end] [lindex $args 1] }
proc get_bd_ports {x} { return $x }
proc get_bd_addr_spaces {x} { return $x }
proc get_bd_addr_segs {x} { return $x }
proc assign_bd_address {args} {
    set at ""
    foreach {k v} [lrange $args 0 end-1] { if {$k eq "-offset"} { set at $v } }
    rec address [lindex $args end] $at
}
proc get_runs {x} { return $x }
proc validate_bd_design {} { rec validate }
proc save_bd_design {} { }
proc make_wrapper {args} {
    set hdl [file join $::proj_dir accord_overlay.gen sources_1 bd accord_bd hdl]
    file mkdir $hdl
    set fh [open [file join $hdl accord_bd_wrapper.v] w]; puts $fh "constructed by the stand-in"; close $fh
}
proc launch_runs {args} {
    rec launch [lindex $args 0]
    set impl [file join $::proj_dir accord_overlay.runs impl_1]
    set hand [file join $::proj_dir accord_overlay.gen sources_1 bd accord_bd hw_handoff]
    file mkdir $impl; file mkdir $hand
    foreach f [list [file join $impl accord_bd_wrapper.bit] [file join $hand accord_bd.hwh]] { set fh [open $f w]; puts $fh "constructed by the stand-in"; close $fh }
}
proc wait_on_run {r} { }
proc open_run {r} { }
proc report_timing_summary {args} { set fh [open [lindex $args end] w]; puts $fh "constructed by the stand-in"; close $fh }
proc report_utilization {args} { set fh [open [lindex $args end] w]; puts $fh "constructed by the stand-in"; close $fh; rec report utilization {*}[lrange $args 0 end-2] }
proc get_timing_paths {args} { return path0 }
proc get_property {k obj} { if {$k eq "SLACK"} { return [fenv FAKE_WNS 0.42] }; return "" }
