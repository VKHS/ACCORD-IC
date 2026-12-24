// Runs frames through the two IP top levels and prints every word that crosses between them.
//
//   stream_dump frames.txt
//
// frames.txt: the number of frames, then per frame
//   id epoch scheduler slack deadline_expired fault_in left   z_B (NCLS values)   H (N * D values, token by token)
// left = 1: the frame leaves the gate before the producer comes to its packet (the checker IP is called first).
// Output, per frame: the evidence packets (E) and witness records (W) in the two queues, the frame's slot of
// the payload buffer (M) and the output packet (O), each as a word count followed by the words; at the end
// the counters of the producer (PC) and of the checker (CC). tests/test_stream.py compares these lines with
// the Python model of the PL (accord/pl.py); the same lines serve as reference traces for an RTL simulation
// of the IPs.
#include <cstdio>
#include <cstdlib>
#include <fstream>

#include "accord_top.h"

using namespace accord;

int main(int argc, char** argv) {
    if (argc < 2) { std::fprintf(stderr, "usage: %s frames.txt\n", argv[0]); return 2; }
    std::ifstream in(argv[1]);
    long frames = 0;
    if (!(in >> frames)) { std::fprintf(stderr, "cannot read %s\n", argv[1]); return 2; }
    static u32 pc[PC_COUNT], cc[CC_COUNT], payload[PAYLOAD_WORDS];
    static u64 H[N][LAT_WORDS];
    axis_stream frame, base, evidence, witness, out;
    u32 retired = 0;                           // output packets so far: what the deadline timer shows the producer
    for (long f = 0; f < frames; ++f) {
        long long id, epoch, scheduler, slack, expired_in, fault, left;
        i64 zB[NCLS];
        in >> id >> epoch >> scheduler >> slack >> expired_in >> fault >> left;
        for (int c = 0; c < NCLS; ++c) { long long v; in >> v; zB[c] = v; }
        for (int i = 0; i < N; ++i) for (int d = 0; d < D; ++d) { long long v; in >> v; set_entry(H[i], d, v); }
        if (!in) { std::fprintf(stderr, "frames file ended early\n"); return 2; }
        const bool expired = expired_in != 0, alarm = fault != 0;
        const u32 burst = 1;
        const int order = static_cast<int>(scheduler);
        const i64 limit = slack;
        auto gate = [&]() {                                    // the checker IP on this frame's base packet
            write_base(base, id, epoch, zB);
            accord_checker(base, evidence, witness, out, payload, &expired, &alarm, &burst, cc);
            ++retired;
        };
        if (left != 0) gate();
        write_frame(frame, id, epoch, static_cast<u32>(f), zB, H);
        accord_producer(frame, evidence, witness, payload, &retired, &order, &limit, pc);
        if (!frame.empty()) { std::fprintf(stderr, "frame %ld: the producer did not take its packet\n", f); return 2; }
        // print what the producer sent, then hand it on unchanged
        axis_stream e2, w2;
        std::printf("E %zu", evidence.size());
        while (!evidence.empty()) { const axis_t x = evidence.read(); std::printf(" %u", axis_word(x)); e2.write(x); }
        std::printf("\nW %zu", witness.size());
        while (!witness.empty()) { const axis_t x = witness.read(); std::printf(" %u", axis_word(x)); w2.write(x); }
        while (!e2.empty()) evidence.write(e2.read());
        while (!w2.empty()) witness.write(w2.read());
        std::printf("\nM %d", SLOT_WORDS);
        for (int n = 0; n < SLOT_WORDS; ++n) std::printf(" %u", payload[payload_at(id, 0) + n]);
        if (left == 0) gate();
        std::printf("\nO %d", OUT_WORDS);
        for (int n = 0; n < OUT_WORDS; ++n) std::printf(" %u", axis_word(out.read()));
        std::printf("\n");
        // what an expired frame left in the queues stays there, as in the hardware
    }
    std::printf("PC %d", PC_COUNT);
    for (int n = 0; n < PC_COUNT; ++n) std::printf(" %u", pc[n]);
    std::printf("\nCC %d", CC_COUNT);
    for (int n = 0; n < CC_COUNT; ++n) std::printf(" %u", cc[n]);
    std::printf("\n");
    return 0;
}
