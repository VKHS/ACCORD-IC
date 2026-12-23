// The checker IP for Bambu: one translation unit, a top-level function with a plain name, and the ports in this
// tool's directives. The function is the one Vitis HLS builds (src/accord_checker_top.cpp).
#include "accord_checker.cpp"
#include "accord_gate.cpp"
#include "accord_checker_top.cpp"

using namespace accord;

#pragma HLS interface port = s_base mode = axis
#pragma HLS interface port = s_evidence mode = axis
#pragma HLS interface port = s_witness mode = axis
#pragma HLS interface port = m_out mode = axis
#pragma HLS interface port = payload mode = array elem_count = PAYLOAD_WORDS
#pragma HLS interface port = deadline_expired mode = none
#pragma HLS interface port = fault_in mode = none
#pragma HLS interface port = burst mode = none
#pragma HLS interface port = counters mode = array elem_count = CC_COUNT
extern "C" void accord_checker_hls(axis_stream& s_base, axis_stream& s_evidence, axis_stream& s_witness, axis_stream& m_out,
                                   const u32 payload[PAYLOAD_WORDS], volatile const bool* deadline_expired,
                                   volatile const bool* fault_in, volatile const u32* burst, u32 counters[CC_COUNT]) {
    accord_checker(s_base, s_evidence, s_witness, m_out, payload, deadline_expired, fault_in, burst, counters);
}
