// The programmable logic of the Zynq overlay (accord_zynq, Verilated) as a library, and at its two ports what the processing
// system puts there: a master on the general-purpose port and the DDR memory behind the high-performance port.
// accord/zynq.py loads it with ctypes.
//
// The memory port behaves as the AXI3 rules allow, not as one particular controller does: it takes requests when it likes,
// answers after a time of its own, and mixes the answers of different identifiers beat by beat. While it does so it checks the
// master: requests that keep still until they are taken, bursts of 1 to 16 beats inside a 4 KB page, beats that match their
// request, WLAST on the last one. What breaks a rule is counted and described.
//
// Time passes only inside a call. Everything happens on the rising edge.
#include "Vaccord_zynq.h"
#include "verilated.h"
#ifdef WAVES
#include "verilated_fst_c.h"
#endif
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <deque>
#include <memory>
#include <random>
#include <string>
#include <vector>

double sc_time_stamp() { return 0; }

namespace {

constexpr uint32_t OKAY = 0, DECERR = 3;
constexpr uint32_t REGISTERS = 0x40000000;                       // the first register behind the general-purpose port

struct Request { uint32_t addr, len, id; uint64_t from; };       // a burst; its data is not ready before cycle `from`

struct Model {
    VerilatedContext ctx;
    std::unique_ptr<Vaccord_zynq> top;
#ifdef WAVES
    std::unique_ptr<VerilatedFstC> waves;
#endif
    const uint32_t seed;
    std::mt19937 rng;
    uint64_t cycle = 0;
    // the DDR memory
    std::vector<uint8_t> memory;
    uint32_t base;
    uint32_t delay = 30, jitter = 20, refuse = 200;               // cycles to the first beat, how much more, per mille of idle cycles
    std::deque<Request> reads[4];                                 // by identifier
    std::deque<Request> writes;
    uint32_t write_beat = 0;
    std::deque<std::pair<uint64_t, uint32_t>> answers;            // write responses: when, and what
    // what the port showed in the cycle before and was not taken
    bool ar_held = false, aw_held = false, w_held = false;
    uint32_t ar_was[3] = {0, 0, 0}, aw_was[3] = {0, 0, 0};
    uint64_t w_data_was = 0;
    uint32_t w_strb_was = 0;
    uint32_t r_id = 0;
    bool r_on = false;
    uint64_t counts[8] = {0};                                     // read bursts and beats per identifier 0 and 1, write bursts and beats
    std::vector<std::string> broken;
    uint64_t violations = 0;
    uint64_t moved[3] = {0, 0, 0};
    // the master on the general-purpose port: values it drives
    bool gp_ar = false, gp_r = false, gp_aw = false, gp_w = false, gp_b = false;

    Model(uint32_t seed_, uint32_t base_, uint32_t size) : seed(seed_), rng(seed_), memory(size), base(base_) {
        ctx.randReset(2);
        ctx.randSeed(static_cast<int>(seed) + 1);
        top.reset(new Vaccord_zynq(&ctx));
    }
    bool chance(uint32_t permille) { return permille != 0 && rng() % 1000 < permille; }
    void breaks(const std::string& what) {
        if (violations++ < 20) broken.push_back("cycle " + std::to_string(cycle) + ": " + what);
    }
    bool inside(uint32_t addr, uint32_t bytes) const {
        return addr >= base && static_cast<uint64_t>(addr) + bytes <= static_cast<uint64_t>(base) + memory.size();
    }
    void check(const char* port, uint32_t addr, uint32_t len) {
        if (addr % 8) breaks(std::string(port) + ": address is not a multiple of 8");
        if ((addr & 0xFFF) + (len + 1) * 8 > 4096) breaks(std::string(port) + ": the burst crosses a 4 KB boundary");
    }

    void tick() {
        Vaccord_zynq& d = *top;
        // ------------------------------------------------ what the memory shows in this cycle
        d.m_hp_arready = reads[0].size() + reads[1].size() < 8 && !chance(refuse);
        d.m_hp_awready = writes.size() < 4 && !chance(refuse);
        d.m_hp_wready = !writes.empty() && !chance(refuse);
        if (!r_on) {                                              // any identifier whose oldest burst is ready may answer next
            uint32_t ready[4], n = 0;
            for (uint32_t i = 0; i < 4; ++i)
                if (!reads[i].empty() && reads[i].front().from <= cycle) ready[n++] = i;
            if (n && !chance(refuse / 2)) { r_id = ready[rng() % n]; r_on = true; }
        }
        d.m_hp_rvalid = r_on;
        if (r_on) {
            const Request& r = reads[r_id].front();
            const bool ok = inside(r.addr, 8);
            uint64_t v = 0x0BADBADBADBADBADull;
            if (ok) std::memcpy(&v, &memory[r.addr - base], 8);
            d.m_hp_rdata = v;
            d.m_hp_rresp = ok ? OKAY : DECERR;
            d.m_hp_rid = r_id;
        } else {
            d.m_hp_rdata = (static_cast<uint64_t>(rng()) << 32) | rng();
            d.m_hp_rresp = OKAY;
            d.m_hp_rid = rng() & 3;
        }
        d.m_hp_bvalid = !answers.empty() && answers.front().first <= cycle;
        d.m_hp_bresp = d.m_hp_bvalid ? answers.front().second : OKAY;
        d.clk = 0;
        d.eval();
#ifdef WAVES
        if (waves) waves->dump(cycle * 10000);
#endif
        // ------------------------------------------------ what passes at the rising edge
        if (d.rst_n) transfers();                                 // nothing on the ports counts during reset
        d.clk = 1;
        d.eval();
#ifdef WAVES
        if (waves) waves->dump(cycle * 10000 + 5000);
#endif
        ++cycle;
    }

    void transfers() {
        Vaccord_zynq& d = *top;
        const uint32_t ar[3] = {d.m_hp_araddr, d.m_hp_arlen, d.m_hp_arid}, aw[3] = {d.m_hp_awaddr, d.m_hp_awlen, d.m_hp_awid};
        if (ar_held && (!d.m_hp_arvalid || std::memcmp(ar, ar_was, sizeof ar))) breaks("read request changed before it was taken");
        if (aw_held && (!d.m_hp_awvalid || std::memcmp(aw, aw_was, sizeof aw))) breaks("write request changed before it was taken");
        if (w_held && (!d.m_hp_wvalid || d.m_hp_wdata != w_data_was || d.m_hp_wstrb != w_strb_was)) breaks("write beat changed before it was taken");
        ar_held = d.m_hp_arvalid && !d.m_hp_arready;
        aw_held = d.m_hp_awvalid && !d.m_hp_awready;
        w_held = d.m_hp_wvalid && !d.m_hp_wready;
        std::memcpy(ar_was, ar, sizeof ar);
        std::memcpy(aw_was, aw, sizeof aw);
        w_data_was = d.m_hp_wdata;
        w_strb_was = d.m_hp_wstrb;
        const uint64_t when = cycle + delay + (jitter ? rng() % jitter : 0);
        if (d.m_hp_arvalid && d.m_hp_arready) {
            check("read", ar[0], ar[1]);
            if (ar[2] > 1) breaks("read with an unknown identifier");
            reads[ar[2] & 3].push_back({ar[0], ar[1], ar[2], when});
            ++counts[2 * (ar[2] & 1)];
        }
        if (d.m_hp_rvalid) {
            if (!d.m_hp_rready) breaks("a read beat had to wait");
            else {
                Request& r = reads[r_id].front();
                ++counts[2 * (r_id & 1) + 1];
                r.addr += 8;
                if (r.len-- == 0) reads[r_id].pop_front();
                r_on = false;
            }
        }
        if (d.m_hp_wvalid && d.m_hp_wready) {
            Request& w = writes.front();
            const bool ok = inside(w.addr, 8);
            for (uint32_t i = 0; i < 8; ++i)
                if (ok && (d.m_hp_wstrb >> i & 1)) memory[w.addr - base + i] = static_cast<uint8_t>(d.m_hp_wdata >> (8 * i));
            if (d.m_hp_wlast != (w.len == 0)) breaks("WLAST is not on the last beat");
            ++counts[5];
            w.addr += 8;
            if (!ok) w.id = 0x100;                                // remembered for the answer
            if (w.len-- == 0) {
                answers.push_back({when, w.id == 0x100 ? DECERR : OKAY});
                writes.pop_front();
            }
        }
        if (d.m_hp_awvalid && d.m_hp_awready) {
            check("write", aw[0], aw[1]);
            writes.push_back({aw[0], aw[1], aw[2], 0});
            ++counts[4];
        }
        if (d.m_hp_bvalid) {
            if (!d.m_hp_bready) breaks("a write answer had to wait");
            else answers.pop_front();
        }
        for (int i = 0; i < 3; ++i) moved[i] += d.moving >> i & 1;
    }

    void reset() {
        Vaccord_zynq& d = *top;
        d.rst_n = 0;
        d.s_gp_arvalid = d.s_gp_awvalid = d.s_gp_wvalid = d.s_gp_rready = d.s_gp_bready = 0;
        for (int i = 0; i < 8; ++i) {                             // the PS is not in this reset: what it asked for now would be lost
            tick();
            if (i > 3 && (d.s_gp_arready || d.s_gp_awready || d.s_gp_wready || d.s_gp_rvalid || d.s_gp_bvalid)) breaks("register port: not at rest in reset");
            if (i > 3 && (d.m_hp_arvalid || d.m_hp_awvalid || d.m_hp_wvalid)) breaks("memory port: a request in reset");
        }
        d.rst_n = 1;
        uint32_t word;                                            // an access right away: it waits until the logic is out of its reset
        if (read(REGISTERS, &word, 1, 1) != static_cast<int>(OKAY)) breaks("register port: no answer to an access right after the reset");
        rng.seed(seed);                                           // from here on two designs that behave alike see the same memory
        cycle = 0;
    }
    // A burst of the PS on the general-purpose port. Returns the worst response, or -1 when nobody answers.
    int read(uint32_t addr, uint32_t* data, uint32_t n, uint32_t burst) {
        Vaccord_zynq& d = *top;
        const uint32_t id = rng() & 0xFFF;
        int worst = 0;
        d.s_gp_arvalid = 1; d.s_gp_araddr = addr; d.s_gp_arlen = n - 1; d.s_gp_arburst = burst; d.s_gp_arid = id;
        for (int t = 0;; ++t) {
            d.clk = 0; d.eval();
            const bool go = d.s_gp_arready;
            tick();
            if (go) break;
            if (t > 10000) return -1;
        }
        d.s_gp_arvalid = 0;
        for (uint32_t k = 0; k < n; ++k) {
            for (int t = 0;; ++t) {
                d.s_gp_rready = !chance(refuse);
                d.clk = 0; d.eval();
                const bool go = d.s_gp_rvalid && d.s_gp_rready;
                if (go) {
                    data[k] = d.s_gp_rdata;
                    if (static_cast<int>(d.s_gp_rresp) > worst) worst = d.s_gp_rresp;
                    if (d.s_gp_rid != id) breaks("register read: wrong identifier");
                    if (d.s_gp_rlast != (k == n - 1)) breaks("register read: RLAST is not on the last beat");
                }
                tick();
                if (go) break;
                if (t > 10000) return -1;
            }
        }
        d.s_gp_rready = 0;
        return worst;
    }
    int write(uint32_t addr, const uint32_t* data, uint32_t n, uint32_t burst) {
        Vaccord_zynq& d = *top;
        const uint32_t id = rng() & 0xFFF;
        d.s_gp_awvalid = 1; d.s_gp_awaddr = addr; d.s_gp_awlen = n - 1; d.s_gp_awburst = burst; d.s_gp_awid = id;
        uint32_t k = 0;
        bool asked = false;
        for (int t = 0; k < n || !asked; ++t) {
            d.s_gp_wvalid = k < n; d.s_gp_wdata = k < n ? data[k] : 0; d.s_gp_wstrb = 15;
            d.clk = 0; d.eval();
            const bool a = d.s_gp_awvalid && d.s_gp_awready, w = d.s_gp_wvalid && d.s_gp_wready;
            tick();
            if (a) { asked = true; d.s_gp_awvalid = 0; }
            if (w) ++k;
            if (t > 10000 + 10000 * static_cast<int>(n)) return -1;
        }
        d.s_gp_wvalid = 0;
        for (int t = 0;; ++t) {
            d.s_gp_bready = !chance(refuse);
            d.clk = 0; d.eval();
            const bool go = d.s_gp_bvalid && d.s_gp_bready;
            const int resp = d.s_gp_bresp;
            if (go && d.s_gp_bid != id) breaks("register write: wrong identifier");
            tick();
            if (go) { d.s_gp_bready = 0; return resp; }
            if (t > 10000) return -1;
        }
    }
};

}  // namespace

extern "C" {
void* zq_new(uint32_t seed, uint32_t base, uint32_t size) { Model* m = new Model(seed, base, size); return m; }
void zq_free(void* h) {
    Model* m = static_cast<Model*>(h);
#ifdef WAVES
    if (m->waves) m->waves->close();
#endif
    m->top->final();
    delete m;
}
int zq_waves(void* h, const char* path) {
#ifdef WAVES
    Model* m = static_cast<Model*>(h);
    m->ctx.traceEverOn(true);
    m->waves.reset(new VerilatedFstC);
    m->top->trace(m->waves.get(), 99);
    m->waves->open(path);
    return 0;
#else
    (void)h; (void)path;
    return -1;
#endif
}
void zq_reset(void* h) { static_cast<Model*>(h)->reset(); }
void zq_run(void* h, uint64_t cycles) { Model* m = static_cast<Model*>(h); for (uint64_t i = 0; i < cycles; ++i) m->tick(); }
uint8_t* zq_memory(void* h) { return static_cast<Model*>(h)->memory.data(); }
void zq_manner(void* h, uint32_t delay, uint32_t jitter, uint32_t refuse) {
    Model* m = static_cast<Model*>(h); m->delay = delay; m->jitter = jitter; m->refuse = refuse;
}
int zq_read(void* h, uint32_t addr, uint32_t* data, uint32_t n, uint32_t burst) { return static_cast<Model*>(h)->read(addr, data, n, burst); }
int zq_write(void* h, uint32_t addr, const uint32_t* data, uint32_t n, uint32_t burst) { return static_cast<Model*>(h)->write(addr, data, n, burst); }
uint64_t zq_cycle(void* h) { return static_cast<Model*>(h)->cycle; }
uint64_t zq_violations(void* h) { return static_cast<Model*>(h)->violations; }
void zq_counts(void* h, uint64_t* out) { std::memcpy(out, static_cast<Model*>(h)->counts, sizeof(uint64_t) * 6); }
void zq_moved(void* h, uint64_t* out) { std::memcpy(out, static_cast<Model*>(h)->moved, sizeof(uint64_t) * 3); }
int zq_said(void* h, uint32_t k, char* text, uint32_t room) {
    Model* m = static_cast<Model*>(h);
    if (k >= m->broken.size()) return 0;
    std::snprintf(text, room, "%s", m->broken[k].c_str());
    return 1;
}
}
