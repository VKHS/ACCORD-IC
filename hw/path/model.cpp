// The accelerator as a library: the Verilated RTL of system_tb.v (base engine and relation path), path_tb.v (the relation
// path, with the PS in the place of the base engine) or gate_tb.v (the gate, with a producer played from outside), and at
// its pins what stands there on a board: DMA send channels, a DMA receive channel and an AXI4-Lite master.
// accord/rtl.py loads it with ctypes.
//
// Time passes only inside a call: run() for a number of cycles, the register accesses for as long as the handshakes
// take, wait() until a transfer is over. Everything happens on the rising edge; the inputs of a cycle are set
// before it and what the outputs show then is what was valid in that cycle.
#if defined(GATE)
#include "Vgate_tb.h"
typedef Vgate_tb Top;
#elif defined(SYSTEM)
#include "Vsystem_tb.h"
typedef Vsystem_tb Top;
#define s_base_tvalid s_img_tvalid                               // the first send channel carries images here
#define s_base_tready s_img_tready
#define s_base_tdata s_img_tdata
#define s_base_tlast s_img_tlast
#else
#include "Vpath_tb.h"
typedef Vpath_tb Top;
#endif
#include "verilated.h"
#ifdef WAVES
#include "verilated_fst_c.h"
#endif
#include <cstdint>
#include <cstring>
#include <deque>
#include <memory>
#include <random>
#include <vector>

double sc_time_stamp() { return 0; }

namespace {

struct Beat { uint32_t data; bool last; uint64_t from; };        // not offered before cycle `from`
struct Op { uint32_t what, a, b; };                              // a step of the producer the bench plays (gate_tb)
enum OpKind : uint32_t { OP_WRITE = 0, OP_EVIDENCE = 1, OP_WITNESS = 2, OP_WAIT = 3, OP_POKE = 4 };

// what the log records: the first and the last word of every packet at the pins between the parts
enum Event : uint8_t { EV_BASE = 0, EV_FRAME, EV_WRITE, EV_EVIDENCE_IN, EV_WITNESS_IN, EV_EVIDENCE, EV_WITNESS, EV_READ, EV_OUT,
                       EV_EXPIRED, EV_RECEIVED, EV_ENTER, EV_KINDS };
struct Entry { uint64_t cycle; uint32_t kind; uint32_t index; };  // index: word number of this kind since reset

struct Channel {                                                  // a DMA send channel at a stream slave port
    std::deque<Beat> beats;
    uint32_t idle = 0;                                            // per mille of the cycles in which it pauses
    bool on = false;                                              // the word at the port is valid and not taken yet
};

struct Model {
    VerilatedContext ctx;
    std::unique_ptr<Top> top;
#ifdef WAVES
    std::unique_ptr<VerilatedFstC> waves;
#endif
    std::mt19937 rng;
    uint64_t cycle = 0;                                           // since the end of reset
    uint32_t size[EV_KINDS];                                      // words per packet of each kind, 0: not logged
    uint32_t count[EV_KINDS];
    std::vector<Entry> log;
    Channel base, frame;
    std::deque<Op> script;
    uint64_t script_from = 0;
    uint32_t* rx = nullptr;                                       // receive transfer: buffer, room, words so far
    uint64_t rx_room = 0, rx_got = 0;
    bool rx_done = true, expired = false;
    uint32_t rx_idle = 0;
    uint64_t extra = 0;                                           // words at m_out with no transfer to take them

    explicit Model(uint32_t seed) : rng(seed) {
        ctx.randReset(2);                                         // registers without a reset start with random contents
        ctx.randSeed(static_cast<int>(seed) + 1);
        top.reset(new Top(&ctx));
        std::memset(size, 0, sizeof size);
        std::memset(count, 0, sizeof count);
    }
    bool pause(uint32_t permille) { return permille != 0 && rng() % 1000 < permille; }
    void note(Event e, bool on) {
        if (!on) return;
        const uint32_t n = count[e]++, s = size[e];
        if (s != 0 && (n % s == 0 || n % s == s - 1)) log.push_back({cycle, e, n});
    }
    // the word a channel shows in this cycle; a word that is on the port stays until it is taken
    static bool offer(Channel& c, uint64_t now, bool wait) {
        if (!c.on) c.on = !c.beats.empty() && c.beats.front().from <= now && !wait;
        return c.on;
    }

    void tick() {
        Top& d = *top;
        d.s_base_tvalid = offer(base, cycle, pause(base.idle));
        d.s_base_tdata = base.beats.empty() ? 0xDEADBEEFu : base.beats.front().data;
        d.s_base_tlast = !base.beats.empty() && base.beats.front().last;
#ifndef GATE
#ifndef SYSTEM
        d.s_frame_tvalid = offer(frame, cycle, pause(frame.idle));
        d.s_frame_tdata = frame.beats.empty() ? 0xDEADBEEFu : frame.beats.front().data;
        d.s_frame_tlast = !frame.beats.empty() && frame.beats.front().last;
#endif
        d.poke_en = 0;
        if (!script.empty() && script.front().what == OP_POKE) {
            d.poke_en = 1; d.poke_addr = static_cast<uint16_t>(script.front().a); d.poke_bits = script.front().b;
            script.pop_front();
        }
#else
        d.s_evidence_tvalid = d.s_witness_tvalid = d.pa_en = d.poke_en = 0;
        d.s_evidence_tdata = d.s_witness_tdata = 0xDEADBEEFu;
        const bool act = !script.empty() && cycle >= script_from;
        if (act) {
            const Op& o = script.front();
            switch (o.what) {
                case OP_WRITE:    d.pa_en = 1; d.pa_addr = o.a * 4; d.pa_din = o.b; break;
                case OP_EVIDENCE: d.s_evidence_tvalid = 1; d.s_evidence_tdata = o.a; d.s_evidence_tlast = o.b != 0; break;
                case OP_WITNESS:  d.s_witness_tvalid = 1; d.s_witness_tdata = o.a; d.s_witness_tlast = o.b != 0; break;
                case OP_WAIT:     break;
                case OP_POKE:     d.poke_en = 1; d.poke_addr = static_cast<uint16_t>(o.a); d.poke_bits = o.b; break;
                default:          break;
            }
        }
#endif
        const bool taking = !rx_done;
        d.m_out_tready = taking && !pause(rx_idle);
        d.clk = 0;
        d.eval();
#ifdef WAVES
        if (waves) waves->dump(cycle * 5000);
#endif
        const bool b = d.s_base_tvalid && d.s_base_tready, o = d.m_out_tvalid && d.m_out_tready;
#if defined(SYSTEM)
        const bool f = false;
#elif !defined(GATE)
        const bool f = d.s_frame_tvalid && d.s_frame_tready;
#else
        if (act) {
            const Op& op = script.front();
            const bool ready = op.what == OP_EVIDENCE ? d.s_evidence_tready : (op.what == OP_WITNESS ? d.s_witness_tready : true);
            if (ready) {
                if (op.what == OP_WAIT) script_from = cycle + op.a;
                script.pop_front();
            }
        }
#endif
        note(EV_ENTER, b);
        note(EV_BASE, d.ev_base);
        note(EV_FRAME, d.ev_frame);
        note(EV_WRITE, d.ev_write);
        note(EV_EVIDENCE_IN, d.ev_evidence_in);
        note(EV_WITNESS_IN, d.ev_witness_in);
        note(EV_EVIDENCE, d.ev_evidence);
        note(EV_WITNESS, d.ev_witness);
        note(EV_READ, d.ev_read);
        note(EV_OUT, d.ev_out);
        note(EV_RECEIVED, o);
        if (d.ev_expired && !expired) log.push_back({cycle, EV_EXPIRED, count[EV_EXPIRED]++});
        expired = d.ev_expired;
        if (o) {
            rx[rx_got++] = d.m_out_tdata;
            if (d.m_out_tlast || rx_got == rx_room) rx_done = true;
        }
        d.clk = 1;
        d.eval();
#ifdef WAVES
        if (waves) waves->dump(cycle * 5000 + 2500);
#endif
        if (b) { base.beats.pop_front(); base.on = false; }
#ifndef GATE
        if (f) { frame.beats.pop_front(); frame.on = false; }
#endif
        ++cycle;
    }
    void reset() {
        Top& d = *top;
        d.fault_in = 0;
        d.s_axi_awvalid = d.s_axi_wvalid = d.s_axi_bready = d.s_axi_arvalid = d.s_axi_rready = 0;
        d.rst_n = 0;
        base.beats.clear(); frame.beats.clear(); script.clear();
        base.on = frame.on = false;
        rx_done = true;
        for (int i = 0; i < 4; ++i) tick();
        d.rst_n = 1;
        cycle = 0;
        script_from = 0;
        std::memset(count, 0, sizeof count);
        log.clear();
        expired = false;
    }
};

}  // namespace

extern "C" {

void* pl_new(uint32_t seed, const uint32_t* sizes) {
    Model* m = new Model(seed);
    std::memcpy(m->size, sizes, sizeof m->size);
    m->reset();
    return m;
}
void pl_free(void* h) {
    Model* m = static_cast<Model*>(h);
#ifdef WAVES
    if (m->waves) m->waves->close();
#endif
    m->top->final();
    delete m;
}
int pl_waves(void* h, const char* path) {
#ifdef WAVES
    Model* m = static_cast<Model*>(h);
    m->ctx.traceEverOn(true);
    m->waves.reset(new VerilatedFstC);
    m->top->trace(m->waves.get(), 99);
    m->waves->open(path);
    return 0;
#else
    (void)h; (void)path;
    return 1;
#endif
}
void pl_reset(void* h) { static_cast<Model*>(h)->reset(); }
uint64_t pl_cycle(void* h) { return static_cast<Model*>(h)->cycle; }
void pl_run(void* h, uint64_t cycles) { for (uint64_t i = 0; i < cycles; ++i) static_cast<Model*>(h)->tick(); }
void pl_fault(void* h, int level) { static_cast<Model*>(h)->top->fault_in = level != 0; }

// A register access takes as many cycles as its two handshakes. Returns the response, or -1 if none came.
int pl_write(void* h, uint32_t addr, uint32_t data) {
    Model* m = static_cast<Model*>(h);
    Top& d = *m->top;
    d.s_axi_awaddr = addr; d.s_axi_wdata = data; d.s_axi_awvalid = d.s_axi_wvalid = 1; d.s_axi_bready = 1;
    int resp = -1;
    for (int i = 0; i < 1000 && resp < 0; ++i) {
        d.eval();
        const bool taken = d.s_axi_awvalid && d.s_axi_awready;
        if (d.s_axi_bvalid) resp = d.s_axi_bresp;
        m->tick();
        if (taken) d.s_axi_awvalid = d.s_axi_wvalid = 0;
    }
    d.s_axi_bready = 0;
    return resp;
}
int pl_read(void* h, uint32_t addr, uint32_t* data) {
    Model* m = static_cast<Model*>(h);
    Top& d = *m->top;
    d.s_axi_araddr = addr; d.s_axi_arvalid = 1; d.s_axi_rready = 1;
    int resp = -1;
    for (int i = 0; i < 1000 && resp < 0; ++i) {
        d.eval();
        const bool taken = d.s_axi_arvalid && d.s_axi_arready;
        if (d.s_axi_rvalid) { resp = d.s_axi_rresp; *data = d.s_axi_rdata; }
        m->tick();
        if (taken) d.s_axi_arvalid = 0;
    }
    d.s_axi_rready = 0;
    return resp;
}

// A send transfer: n words, TLAST on the last one, offered from cycle `from` on. channel 0: base or image, 1: frame.
void pl_send(void* h, int channel, const uint32_t* words, uint64_t n, uint64_t from) {
    Model* m = static_cast<Model*>(h);
    Channel& c = channel == 0 ? m->base : m->frame;
    for (uint64_t i = 0; i < n; ++i) c.beats.push_back({words[i], i == n - 1, from});
}
uint64_t pl_pending(void* h, int channel) {
    Model* m = static_cast<Model*>(h);
    return channel == 0 ? m->base.beats.size() : (channel == 1 ? m->frame.beats.size() : m->script.size());
}
// Per mille of the cycles in which a channel pauses: 0 base, 1 frame, 2 the receiver.
void pl_idle(void* h, int channel, uint32_t permille) {
    Model* m = static_cast<Model*>(h);
    (channel == 0 ? m->base.idle : (channel == 1 ? m->frame.idle : m->rx_idle)) = permille;
}
// A receive transfer into buf: ends at TLAST or when the buffer is full. The caller keeps buf until then.
void pl_receive(void* h, uint32_t* buf, uint64_t room) {
    Model* m = static_cast<Model*>(h);
    m->rx = buf; m->rx_room = room; m->rx_got = 0; m->rx_done = room == 0;
}
uint64_t pl_received(void* h) { return static_cast<Model*>(h)->rx_got; }
// Runs until a transfer is over (0 base, 1 frame, 2 receive, 3 the script); returns 0, or 1 after `limit` cycles.
int pl_wait(void* h, int what, uint64_t limit) {
    Model* m = static_cast<Model*>(h);
    for (uint64_t i = 0; i < limit; ++i) {
        const bool over = what == 0 ? m->base.beats.empty() : what == 1 ? m->frame.beats.empty() : what == 2 ? m->rx_done : m->script.empty();
        if (over) return 0;
        m->tick();
    }
    return 1;
}
// Steps for the producer the bench plays, triples (what, a, b), carried out one after the other.
void pl_script(void* h, const uint32_t* ops, uint64_t n) {
    Model* m = static_cast<Model*>(h);
    for (uint64_t i = 0; i < n; ++i) m->script.push_back({ops[3 * i], ops[3 * i + 1], ops[3 * i + 2]});
}
uint64_t pl_log(void* h, uint64_t* out, uint64_t room) {          // (cycle, kind, index) triples; out may be null
    Model* m = static_cast<Model*>(h);
    for (uint64_t i = 0; out && i < m->log.size() && i < room; ++i) {
        out[3 * i] = m->log[i].cycle; out[3 * i + 1] = m->log[i].kind; out[3 * i + 2] = m->log[i].index;
    }
    return m->log.size();
}

}  // extern "C"
