// The smallest case of the one defect hls/bambu/build.py corrects in the generated Verilog: a non-blocking read of an
// AXI4-Stream. Each call looks at the stream once and counts the word if there is one. axis_read_tb.v sends words with
// pauses between them; every word that is taken at the pins has to be counted.
//
// In Bambu 2026.11 the read of an empty stream stays pending in the generated port logic. It completes with the next
// word, at a time when nobody waits for its result, and that word is lost. tests/test_open_hls.py runs the case with
// the Verilog as generated, where words get lost, and with the correction, where none does.
#include <ap_int.h>
#include <hls_stream.h>

#include <cstdint>

#pragma HLS interface port = s mode = axis
#pragma HLS interface port = taken mode = none
extern "C" void axis_read(hls::stream<ap_uint<33> >& s, volatile std::uint32_t* taken) {
    static std::uint32_t n = 0;
    ap_uint<33> x;
    if (s.read_nb(x)) n += 1;
    *taken = n;
}
