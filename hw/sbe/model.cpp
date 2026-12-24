// Runs the base engine alone: image packets in, both output streams out, every word with the cycle in which it moved.
//   model <images.bin> <words.bin> <seed>     seed 0: no pauses; otherwise the input and the base stream pause at random
#include "Vaccord_sbe.h"
#include "verilated.h"
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <vector>

int main(int argc, char** argv) {
    if (argc < 4) return 2;
    std::vector<uint32_t> in;
    FILE* f = std::fopen(argv[1], "rb");
    uint32_t w;
    while (f && std::fread(&w, 4, 1, f) == 1) in.push_back(w);
    if (f) std::fclose(f);
    const uint32_t frames = in.empty() ? 0 : in[0], classes = in.empty() ? 0 : in[1];
    const size_t first = 2;
    uint64_t rnd = std::strtoull(argv[3], nullptr, 10);
    const bool pauses = rnd != 0;
    auto coin = [&](int of) {                                    // true once in `of` times
        rnd ^= rnd << 13; rnd ^= rnd >> 7; rnd ^= rnd << 17;
        return pauses && static_cast<int>((rnd >> 20) % of) == 0;
    };
    Vaccord_sbe top;
    FILE* out = std::fopen(argv[2], "wb");
    auto put = [&](uint32_t stream, uint32_t cycle, uint32_t data, uint32_t last) {
        const uint32_t r[4] = {stream, cycle, data, last};
        std::fwrite(r, 4, 4, out);
    };
    size_t at = first;
    uint64_t base_words = 0;
    const uint64_t want = static_cast<uint64_t>(frames) * (classes + 1);
    uint32_t cycle = 0;
    bool offered = false, hold = false;
    int quiet = 0;
    top.rst_n = 0;
    for (; cycle < 4000000000u; ++cycle) {
        top.clk = 0;
        if (cycle == 8) top.rst_n = 1;
        if (!offered) offered = at < in.size() && cycle > 8 && !coin(3);
        top.s_img_tvalid = offered;
        top.s_img_tdata = offered ? in[at] : 0xdeadbeefu;
        if (quiet > 0) --quiet;
        else if (coin(400)) quiet = 300;                         // now and then the base queue stands still for a while
        hold = quiet > 0 || coin(4);
        top.m_base_tready = !hold;
        top.eval();
        const bool in_moves = top.rst_n && top.s_img_tvalid && top.s_img_tready;
        if (in_moves) put(0, cycle, in[at], 0);
        if (top.rst_n && top.m_frame_tvalid) put(1, cycle, top.m_frame_tdata, top.m_frame_tlast);
        if (top.rst_n && top.m_base_tvalid && top.m_base_tready) {
            put(2, cycle, top.m_base_tdata, top.m_base_tlast);
            ++base_words;
        }
        top.clk = 1;
        top.eval();
        if (in_moves) { ++at; offered = false; }
        if (base_words == want) break;
        if (Verilated::gotFinish()) { std::fclose(out); return 3; }
    }
    std::fclose(out);
    return base_words == want ? 0 : 4;
}
