// The producer IP for Bambu (see checker.cpp). The function is the one of src/accord_producer_top.cpp.
#include "accord_producer_top.cpp"

using namespace accord;

#pragma HLS interface port = s_frame mode = axis
#pragma HLS interface port = m_evidence mode = axis
#pragma HLS interface port = m_witness mode = axis
#pragma HLS interface port = payload mode = array elem_count = PAYLOAD_WORDS
#pragma HLS interface port = retired mode = none
#pragma HLS interface port = scheduler mode = none
#pragma HLS interface port = slack mode = none
#pragma HLS interface port = counters mode = array elem_count = PC_COUNT
extern "C" void accord_producer_hls(axis_stream& s_frame, axis_stream& m_evidence, axis_stream& m_witness, u32 payload[PAYLOAD_WORDS],
                                    volatile const u32* retired, volatile const int* scheduler, volatile const i64* slack,
                                    u32 counters[PC_COUNT]) {
    accord_producer(s_frame, m_evidence, m_witness, payload, retired, scheduler, slack, counters);
}
