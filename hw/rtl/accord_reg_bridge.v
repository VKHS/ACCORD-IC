// From a master port of the PS (AXI4, 32 bits) to the registers of the design: the control port of the accelerator and the
// registers of the DMA.
//
//   0x0000 .. 0x03FF   the accelerator: 0x000 the probe, 0x100 the producer IP, 0x200 the checker IP
//   0x1000 .. 0x11FF   the DMA
// Anything else is answered with DECERR. The offsets are from the start of the 256 MB window of the port (0xA0000000 for
// M_AXI_HPM0_FPD of a Zynq UltraScale+).
//
// One read and one write transaction at a time, word by word: a burst becomes one access per beat. The register blocks take
// the address and the data of a write in the same cycle, which AXI4-Lite allows and which all of them here do.
//
// Registers stand on both sides. A word of the PS is taken into one before a block sees it, what a block answers goes into one before
// the PS sees it, and which block an address belongs to is worked out when the address is stored. An access takes a few cycles more
// for it, which nobody notices who has come through the interconnect of the PS, and no path runs from the PS into the
// registers of the design or back.
//
// The PS is not in the reset of the logic and does not know when it ends. An address taken in reset would be lost and the PS
// would wait for its answer for ever, so in reset none is taken: the access waits until the logic is there.
`timescale 1ns / 1ps
module accord_reg_bridge #(
    parameter integer IDW = 16
) (
    input  wire           clk,
    input  wire           rst_n,
    // the PS, AXI4
    input  wire [31:0]    s_araddr,
    input  wire [7:0]     s_arlen,
    input  wire [1:0]     s_arburst,
    input  wire [IDW-1:0] s_arid,
    input  wire           s_arvalid,
    output wire           s_arready,
    output wire [31:0]    s_rdata,
    output wire [1:0]     s_rresp,
    output wire           s_rlast,
    output wire [IDW-1:0] s_rid,
    output wire           s_rvalid,
    input  wire           s_rready,
    input  wire [31:0]    s_awaddr,
    input  wire [7:0]     s_awlen,
    input  wire [1:0]     s_awburst,
    input  wire [IDW-1:0] s_awid,
    input  wire           s_awvalid,
    output wire           s_awready,
    input  wire [31:0]    s_wdata,
    input  wire [3:0]     s_wstrb,
    input  wire           s_wvalid,
    output wire           s_wready,
    output wire [1:0]     s_bresp,
    output wire [IDW-1:0] s_bid,
    output wire           s_bvalid,
    input  wire           s_bready,
    // the register blocks, AXI4-Lite: bit 0 and the lower half belong to the accelerator, bit 1 and the upper half to the DMA
    output wire [9:0]     m_araddr,
    output wire [1:0]     m_arvalid,
    input  wire [1:0]     m_arready,
    input  wire [63:0]    m_rdata,
    input  wire [3:0]     m_rresp,
    input  wire [1:0]     m_rvalid,
    output wire           m_rready,
    output wire [9:0]     m_awaddr,
    output wire [1:0]     m_awvalid,
    input  wire [1:0]     m_awready,
    output wire [31:0]    m_wdata,
    output wire [3:0]     m_wstrb,
    input  wire [3:0]     m_bresp,
    input  wire [1:0]     m_bvalid,
    output wire           m_bready
);
    // which block an address belongs to: neither when both bits are 0
    function [1:0] block(input [31:0] a);
        block = {a[27:9] == 19'h8, a[27:10] == 18'h0};
    endfunction
    localparam [2:0] IDLE = 3'd0, DATA = 3'd1, ASK = 3'd2, ANSWER = 3'd3, REPORT = 3'd4;

    // ---------------------------------------------------------------------------------------- reads: IDLE, ASK, ANSWER, REPORT
    reg  [2:0]     rstate;
    reg  [31:0]    raddr;
    reg  [1:0]     rto;                     // the block it belongs to
    reg  [7:0]     rleft;                   // beats after this one
    reg            rmove;                   // the burst goes on at the next word (INCR), or stays (FIXED)
    reg  [IDW-1:0] rid;
    reg  [31:0]    rdata;                   // the answer
    reg  [1:0]     rresp;
    wire [31:0]    rnext = {raddr[31:2] + {29'd0, rmove}, raddr[1:0]};
    wire           rgap  = rto == 2'b00;
    wire           rback = rstate == ANSWER & (rgap | |(m_rvalid & rto));
    assign s_arready = rstate == IDLE & rst_n;
    assign m_araddr  = raddr[9:0];
    assign m_arvalid = rto & {2{rstate == ASK}};
    assign m_rready  = rstate == ANSWER;
    assign s_rvalid  = rstate == REPORT;
    assign s_rdata   = rdata;
    assign s_rresp   = rresp;
    assign s_rlast   = rleft == 8'd0;
    assign s_rid     = rid;
    always @(posedge clk) begin
        if (!rst_n) rstate <= IDLE;
        else case (rstate)
            IDLE:    if (s_arvalid) rstate <= ASK;
            ASK:     if (rgap | |(m_arvalid & m_arready)) rstate <= ANSWER;
            ANSWER:  if (rback) rstate <= REPORT;
            REPORT:  if (s_rready) rstate <= s_rlast ? IDLE : ASK;
            default: rstate <= IDLE;
        endcase
        if (rstate == IDLE) begin
            raddr <= s_araddr;
            rto   <= block(s_araddr);
            rleft <= s_arlen;
            rmove <= s_arburst != 2'b00;
            rid   <= s_arid;
        end else if (s_rvalid & s_rready) begin
            raddr <= rnext;
            rto   <= block(rnext);
            rleft <= rleft - 8'd1;
        end
        if (rback) begin
            rdata <= rto[1] ? m_rdata[63:32] : rto[0] ? m_rdata[31:0] : 32'd0;
            rresp <= rto[1] ? m_rresp[3:2] : rto[0] ? m_rresp[1:0] : 2'b11;
        end
    end

    // ---------------------------------------------------------------------------------------- writes: IDLE, DATA, ASK, ANSWER, REPORT
    reg  [2:0]     wstate;
    reg  [31:0]    waddr;
    reg  [1:0]     wto;
    reg  [7:0]     wleft;
    reg            wmove;
    reg  [IDW-1:0] wid;
    reg  [31:0]    wdata;                   // the word that is written
    reg  [3:0]     wstrb;
    reg  [1:0]     worst;                   // the worst answer of the burst so far
    wire [31:0]    wnext = {waddr[31:2] + {29'd0, wmove}, waddr[1:0]};
    wire           wgap  = wto == 2'b00;
    wire           back  = wstate == ANSWER & (wgap | |(m_bvalid & wto));
    wire [1:0]     resp  = wto[1] ? m_bresp[3:2] : wto[0] ? m_bresp[1:0] : 2'b11;
    assign s_awready = wstate == IDLE & rst_n;
    assign s_wready  = wstate == DATA;
    assign m_awaddr  = waddr[9:0];
    assign m_awvalid = wto & {2{wstate == ASK}};
    assign m_wdata   = wdata;
    assign m_wstrb   = wstrb;
    assign m_bready  = wstate == ANSWER;
    assign s_bvalid  = wstate == REPORT;
    assign s_bresp   = worst;
    assign s_bid     = wid;
    always @(posedge clk) begin
        if (!rst_n) wstate <= IDLE;
        else case (wstate)
            IDLE:    if (s_awvalid) wstate <= DATA;
            DATA:    if (s_wvalid) wstate <= ASK;
            ASK:     if (wgap | |(m_awvalid & m_awready)) wstate <= ANSWER;
            ANSWER:  if (back) wstate <= wleft == 8'd0 ? REPORT : DATA;
            REPORT:  if (s_bready) wstate <= IDLE;
            default: wstate <= IDLE;
        endcase
        if (wstate == IDLE) begin
            waddr <= s_awaddr;
            wto   <= block(s_awaddr);
            wleft <= s_awlen;
            wmove <= s_awburst != 2'b00;
            wid   <= s_awid;
            worst <= 2'b00;
        end else if (back) begin
            waddr <= wnext;
            wto   <= block(wnext);
            wleft <= wleft - 8'd1;
            if (resp > worst) worst <= resp;
        end
        if (wstate == DATA) begin
            wdata <= s_wdata;
            wstrb <= s_wstrb;
        end
    end

`ifdef FORMAL
    // The PS keeps what it shows until it is taken. The register blocks answer one request at a time, some time after they
    // have taken it, and keep the answer until it is taken.
    reg f_past = 1'b0;
    always @(posedge clk) f_past <= 1'b1;
    initial assume (!rst_n);
    always @(posedge clk) if (f_past && $past(rst_n) && rst_n) begin
        if ($past(s_arvalid && !s_arready)) assume (s_arvalid && $stable(s_araddr) && $stable(s_arlen) && $stable(s_arburst) && $stable(s_arid));
        if ($past(s_awvalid && !s_awready)) assume (s_awvalid && $stable(s_awaddr) && $stable(s_awlen) && $stable(s_awburst) && $stable(s_awid));
        if ($past(s_wvalid && !s_wready))   assume (s_wvalid && $stable(s_wdata) && $stable(s_wstrb));
    end
    reg [1:0] f_r, f_b;                                     // blocks that owe an answer
    always @(posedge clk) begin
        f_r <= !rst_n ? 2'b00 : (f_r | (m_arvalid & m_arready)) & ~(m_rvalid & {2{m_rready}});
        f_b <= !rst_n ? 2'b00 : (f_b | (m_awvalid & m_awready)) & ~(m_bvalid & {2{m_bready}});
    end
    always @(*) begin
        assume ((m_rvalid & ~f_r) == 0);
        assume ((m_bvalid & ~f_b) == 0);
    end
    always @(posedge clk) if (f_past && $past(rst_n) && rst_n && $past(|m_rvalid && !m_rready))
        assume (m_rvalid == $past(m_rvalid) && $stable(m_rdata) && $stable(m_rresp));
    // in reset nothing is taken and nothing is answered
    always @(posedge clk) if (f_past && !rst_n) begin
        assert (!s_arready && !s_awready);
        if (!$past(rst_n)) assert (!s_wready && !s_rvalid && !s_bvalid && m_arvalid == 0 && m_awvalid == 0);
    end
    // a transaction: how many beats it has, and how many have been answered
    reg [8:0] f_rbeats, f_rgiven, f_wbeats, f_wtaken;
    reg [31:0] f_raddr, f_waddr;
    reg f_rmove, f_wmove, f_wrong;                          // f_wrong: a beat of the write burst was answered with an error
    always @(posedge clk) begin
        if (s_arvalid && s_arready) begin f_rbeats <= s_arlen + 9'd1; f_rgiven <= 0; f_raddr <= s_araddr; f_rmove <= s_arburst != 0; end
        else if (s_rvalid && s_rready) f_rgiven <= f_rgiven + 1;
        if (s_awvalid && s_awready) begin f_wbeats <= s_awlen + 9'd1; f_wtaken <= 0; f_waddr <= s_awaddr; f_wmove <= s_awburst != 0; end
        else if (s_wvalid && s_wready) f_wtaken <= f_wtaken + 1;
        if (wstate == IDLE) f_wrong <= 0; else if (back && resp != 2'b00) f_wrong <= 1;
    end
    // the last word the PS gave, and the last answer of a block to a read
    reg [35:0] f_word;
    reg [33:0] f_answer;
    always @(posedge clk) begin
        if (s_wvalid && s_wready) f_word <= {s_wstrb, s_wdata};
        if (m_rready && m_rvalid[0]) f_answer <= {m_rresp[1:0], m_rdata[31:0]};
        if (m_rready && m_rvalid[1]) f_answer <= {m_rresp[3:2], m_rdata[63:32]};
    end
    always @(posedge clk) if (f_past && rst_n) begin
        // as many beats as were asked for, the last one marked, each from its own address
        if (rstate != IDLE) begin
            assert (f_rgiven + rleft + 1 == f_rbeats);
            assert (raddr == {f_raddr[31:2] + {21'd0, f_rmove ? f_rgiven : 9'd0}, f_raddr[1:0]});
        end
        assert (rstate <= REPORT && rstate != DATA && wstate <= REPORT);
        if (rstate == ANSWER) assert (f_r == rto); else assert (f_r == 0);
        if (wstate == ANSWER) assert (f_b == wto); else assert (f_b == 0);
        if (wstate == DATA) begin
            assert (f_wtaken + wleft + 1 == f_wbeats);
            assert (waddr == {f_waddr[31:2] + {21'd0, f_wmove ? f_wtaken : 9'd0}, f_waddr[1:0]});
        end
        if (wstate == ASK || wstate == ANSWER) begin
            assert (f_wtaken + wleft == f_wbeats && f_wtaken != 0);
            assert (waddr == {f_waddr[31:2] + {21'd0, f_wmove ? f_wtaken - 9'd1 : 9'd0}, f_waddr[1:0]});
        end
        if (rstate != IDLE) assert (rto == block(raddr));
        if (wstate != IDLE && wstate != REPORT) assert (wto == block(waddr));
        // a block gets the word the PS gave for this beat, and the PS gets the answer of the block
        if (|m_awvalid) assert ({m_wstrb, m_wdata} == f_word);
        if (s_rvalid) assert ({s_rresp, s_rdata} == (rgap ? {2'b11, 32'd0} : f_answer));
        if (wstate != IDLE) assert (f_wbeats >= 1 && f_wbeats <= 256 && f_wtaken <= f_wbeats && wmove == f_wmove);
        if (rstate != IDLE) assert (f_rbeats >= 1 && f_rbeats <= 256 && f_rgiven < f_rbeats && rmove == f_rmove);
        if (wstate == REPORT) assert (f_wtaken == f_wbeats);
        if (s_rvalid) assert (s_rlast == (f_rgiven + 9'd1 == f_rbeats));
        // each block is asked for its own addresses only, and any other address is an error
        assert (!(&m_arvalid) && !(&m_awvalid));
        if (m_arvalid[0]) assert (raddr[27:0] < 28'h400);
        if (m_arvalid[1]) assert (raddr[27:0] >= 28'h1000 && raddr[27:0] < 28'h1200);
        if (m_awvalid[0]) assert (waddr[27:0] < 28'h400);
        if (m_awvalid[1]) assert (waddr[27:0] >= 28'h1000 && waddr[27:0] < 28'h1200);
        // a write burst reports an error if one of its beats had one
        if (wstate != IDLE) assert ((worst != 2'b00) == f_wrong);
        // answers keep still
        if ($past(rst_n) && $past(s_rvalid && !s_rready)) assert (s_rvalid && $stable(s_rdata) && $stable(s_rresp) && $stable(s_rlast) && $stable(s_rid));
        if ($past(rst_n) && $past(s_bvalid && !s_bready)) assert (s_bvalid && $stable(s_bresp) && $stable(s_bid));
        if ($past(rst_n) && $past(|m_arvalid && !(|(m_arvalid & m_arready)))) assert (m_arvalid == $past(m_arvalid) && $stable(m_araddr));
        cover (s_rvalid && s_rlast && f_rbeats == 3 && rto[1]);
        cover (s_bvalid && f_wbeats == 2 && worst == 0);
        cover (s_bvalid && worst == 2'b11);
    end
`endif
endmodule
