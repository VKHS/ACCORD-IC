// The shell of the relation path: everything in the programmable logic between the PS, the producer IP and
// the checker IP that is not one of the two HLS IPs (paper Fig. 1).
//
//   base path           base_fifo      the Base FIFO: base packets from the base engine to the checker IP
//                       out_fifo       output packets from the checker IP to the PS
//   speculative layer   frame_tap      the lattice and a copy of the logits, base engine to producer IP: it listens and never
//                                      holds the base engine back
//                       evidence_fifo  score words of the canonical evidence, producer IP to checker IP
//                       witness_fifo   witness records, producer IP to checker IP
//                       payload_buffer the payload rows: write port for the producer IP, read port for the
//                                      checker IP ("q8; guarded read port")
//   trusted layer       deadline_timer DeadlineOK for the checker IP; the count of retired frames. The time of a frame begins
//                                      when it enters the programmable logic: with the header of its image, or of its
//                                      base packet when the PS plays the base engine
//   observer            probe          queue occupancies, frame latency, payload-port activity, for the PS
//
// The checker IP looks at `expired` between the steps of its work, and for the last time in the Commit itself. A
// deadline that passes just after a look is seen at the next one, and then the output packet is still to be
// written. T_GUARD is the time that may take: the timer reports a frame as expired T_GUARD cycles before T_MAX, so
// that every frame has left the gate by T_MAX (accord/shell.py, guard()).
//
// The timer sees the two handshakes it observes through a register, and `expired` comes out of one, so that no path
// runs from the streams through the timer into the control of the checker IP. The limit of the timer is lower by these LATE
// cycles, and `expired` rises in the cycle in which the age of the frame exceeds T_MAX - T_GUARD. After a frame has left it
// takes LATE cycles longer to fall; the checker IP looks at it again when it has written its counters and taken in the logits
// of the next frame, dozens of cycles later.
//
// No logic joins the layers: every instance connects one port group to another, and the only signals that
// cross are the ones drawn in Fig. 1. hw/formal reads from the netlist of this module that the base path and the timer do
// not depend on any producer-side input, and proves its blocks. It is part of accord_path.v, which hw/path simulates and the
// overlay of the Ultra96-V2 contains.
`timescale 1ns / 1ps
module accord_pl_shell #(
    parameter integer AW_BASE     = 6,       // log2 of the words of the Base FIFO
    parameter integer AW_FRAME    = 11,      // ... of the tap
    parameter integer AW_EVIDENCE = 11,      // ... of the evidence queue
    parameter integer AW_WITNESS  = 8,       // ... of the witness queue
    parameter integer AW_OUT      = 6,       // ... of the output queue
    parameter integer AW_PAYLOAD  = 9,       // ... of the payload buffer
    parameter integer T_MAX       = 80000,   // deadline in cycles
    parameter integer T_GUARD     = 2032,    // the timer expires this many cycles before T_MAX (see above)
    parameter integer ENTER_WORDS = 11,      // words of the packet a frame enters with: a base packet here, an image in accord_system
    parameter integer FRAME_WORDS = 523,     // words of a frame packet: header, lattice, logits
    parameter integer FRAME_DROP  = 1,       // the tap passes over a frame it has no room for (1), or holds the stream back (0)
    parameter integer OUT_WORDS   = 12,      // words of an output packet
    parameter integer TIMER_DEPTH = 8,       // frames the timer can follow at once (at most 7 are in the system)
    parameter integer HIST_SHIFT  = 12       // log2 of the latency histogram bin width in cycles
) (
    (* X_INTERFACE_INFO = "xilinx.com:signal:clock:1.0 clk CLK" *)
    (* X_INTERFACE_PARAMETER = "ASSOCIATED_BUSIF s_base:m_base:s_frame:m_frame:s_evidence:m_evidence:s_witness:m_witness:s_out:m_out:s_axi, ASSOCIATED_RESET rst_n" *)
    input  wire        clk,
    (* X_INTERFACE_INFO = "xilinx.com:signal:reset:1.0 rst_n RST" *)
    (* X_INTERFACE_PARAMETER = "POLARITY ACTIVE_LOW" *)
    input  wire        rst_n,

    // ---- the stream a frame enters with, observed
    input  wire        enter_tvalid,
    input  wire        enter_tready,

    // ---- base engine: base packets and frame packets in; PS: output packets out
    input  wire [31:0] s_base_tdata,
    input  wire        s_base_tlast,
    input  wire        s_base_tvalid,
    output wire        s_base_tready,
    input  wire [31:0] s_frame_tdata,
    input  wire        s_frame_tlast,
    input  wire        s_frame_tvalid,
    output wire        s_frame_tready,
    output wire [31:0] m_out_tdata,
    output wire        m_out_tlast,
    output wire        m_out_tvalid,
    input  wire        m_out_tready,

    // ---- producer IP: its frame packets, evidence and witness streams, the write port of the payload buffer, retired frames
    output wire [31:0] m_frame_tdata,
    output wire        m_frame_tlast,
    output wire        m_frame_tvalid,
    input  wire        m_frame_tready,
    input  wire [31:0] s_evidence_tdata,
    input  wire        s_evidence_tlast,
    input  wire        s_evidence_tvalid,
    output wire        s_evidence_tready,
    input  wire [31:0] s_witness_tdata,
    input  wire        s_witness_tlast,
    input  wire        s_witness_tvalid,
    output wire        s_witness_tready,
    input  wire [31:0] pa_addr,
    input  wire        pa_en,
    input  wire [3:0]  pa_we,
    input  wire [31:0] pa_din,
    output wire [31:0] pa_dout,
    output wire [31:0] retired,

    // ---- checker IP: base, evidence and witness streams, its output stream, the read port, the deadline
    output wire [31:0] m_base_tdata,
    output wire        m_base_tlast,
    output wire        m_base_tvalid,
    input  wire        m_base_tready,
    output wire [31:0] m_evidence_tdata,
    output wire        m_evidence_tlast,
    output wire        m_evidence_tvalid,
    input  wire        m_evidence_tready,
    output wire [31:0] m_witness_tdata,
    output wire        m_witness_tlast,
    output wire        m_witness_tvalid,
    input  wire        m_witness_tready,
    input  wire [31:0] s_out_tdata,
    input  wire        s_out_tlast,
    input  wire        s_out_tvalid,
    output wire        s_out_tready,
    input  wire [31:0] pb_addr,
    input  wire        pb_en,
    output wire [31:0] pb_dout,
    output wire        expired,

    // ---- PS: the probe (AXI4-Lite)
    input  wire [7:0]  s_axi_awaddr,
    input  wire        s_axi_awvalid,
    output wire        s_axi_awready,
    input  wire [31:0] s_axi_wdata,
    input  wire [3:0]  s_axi_wstrb,
    input  wire        s_axi_wvalid,
    output wire        s_axi_wready,
    output wire [1:0]  s_axi_bresp,
    output wire        s_axi_bvalid,
    input  wire        s_axi_bready,
    input  wire [7:0]  s_axi_araddr,
    input  wire        s_axi_arvalid,
    output wire        s_axi_arready,
    output wire [31:0] s_axi_rdata,
    output wire [1:0]  s_axi_rresp,
    output wire        s_axi_rvalid,
    input  wire        s_axi_rready
);
    // width of the occupancy inputs of the probe: that of the largest queue, and at least the one of the anchor
    localparam integer AW_IN   = AW_BASE > AW_FRAME ? AW_BASE : AW_FRAME;
    localparam integer AW_SIDE = AW_EVIDENCE > AW_WITNESS ? AW_EVIDENCE : AW_WITNESS;
    localparam integer AW_MOST = AW_IN > AW_SIDE ? AW_IN : AW_SIDE;
    localparam integer OW      = (AW_MOST > 11 ? AW_MOST : 11) + 2;
    localparam integer AGE_BITS = $clog2(T_MAX + 1) + 1;       // an age counter stops at more than twice T_MAX

    wire [AW_BASE+1:0]     occ_base;
    wire [AW_FRAME+1:0]    occ_frame;
    wire [AW_EVIDENCE+1:0] occ_evidence;
    wire [AW_WITNESS+1:0]  occ_witness;
    wire [AW_OUT+1:0]      occ_out;
    wire [31:0]            elapsed, frames, passed_over;
    wire                   retire_strobe, overflow, late;

    // ---------------------------------------------------------------------------------------- base path
    accord_axis_fifo #(.AW(AW_BASE), .DW(32)) base_fifo (
        .clk(clk), .rst_n(rst_n),
        .s_axis_tdata(s_base_tdata), .s_axis_tlast(s_base_tlast), .s_axis_tvalid(s_base_tvalid), .s_axis_tready(s_base_tready),
        .m_axis_tdata(m_base_tdata), .m_axis_tlast(m_base_tlast), .m_axis_tvalid(m_base_tvalid), .m_axis_tready(m_base_tready),
        .occupancy(occ_base));

    accord_axis_fifo #(.AW(AW_OUT), .DW(32)) out_fifo (
        .clk(clk), .rst_n(rst_n),
        .s_axis_tdata(s_out_tdata), .s_axis_tlast(s_out_tlast), .s_axis_tvalid(s_out_tvalid), .s_axis_tready(s_out_tready),
        .m_axis_tdata(m_out_tdata), .m_axis_tlast(m_out_tlast), .m_axis_tvalid(m_out_tvalid), .m_axis_tready(m_out_tready),
        .occupancy(occ_out));

    // ---------------------------------------------------------------------------------------- speculative layer
    accord_frame_tap #(.AW(AW_FRAME), .WORDS(FRAME_WORDS), .DROP(FRAME_DROP)) frame_tap (
        .clk(clk), .rst_n(rst_n),
        .s_tdata(s_frame_tdata), .s_tlast(s_frame_tlast), .s_tvalid(s_frame_tvalid), .s_tready(s_frame_tready),
        .m_tdata(m_frame_tdata), .m_tlast(m_frame_tlast), .m_tvalid(m_frame_tvalid), .m_tready(m_frame_tready),
        .occupancy(occ_frame), .dropped(passed_over));

    accord_axis_fifo #(.AW(AW_EVIDENCE), .DW(32)) evidence_fifo (
        .clk(clk), .rst_n(rst_n),
        .s_axis_tdata(s_evidence_tdata), .s_axis_tlast(s_evidence_tlast), .s_axis_tvalid(s_evidence_tvalid), .s_axis_tready(s_evidence_tready),
        .m_axis_tdata(m_evidence_tdata), .m_axis_tlast(m_evidence_tlast), .m_axis_tvalid(m_evidence_tvalid), .m_axis_tready(m_evidence_tready),
        .occupancy(occ_evidence));

    accord_axis_fifo #(.AW(AW_WITNESS), .DW(32)) witness_fifo (
        .clk(clk), .rst_n(rst_n),
        .s_axis_tdata(s_witness_tdata), .s_axis_tlast(s_witness_tlast), .s_axis_tvalid(s_witness_tvalid), .s_axis_tready(s_witness_tready),
        .m_axis_tdata(m_witness_tdata), .m_axis_tlast(m_witness_tlast), .m_axis_tvalid(m_witness_tvalid), .m_axis_tready(m_witness_tready),
        .occupancy(occ_witness));

    accord_tdp_ram #(.AW(AW_PAYLOAD)) payload_buffer (
        .clk(clk),
        .a_addr(pa_addr), .a_en(pa_en), .a_we(pa_we), .a_din(pa_din), .a_dout(pa_dout),
        .b_addr(pb_addr), .b_en(pb_en), .b_dout(pb_dout));

    // ---------------------------------------------------------------------------------------- trusted layer
    localparam integer LATE = 2;             // cycles from a handshake to the timer and from the timer to `expired`
    reg entered, sent, verdict;
    always @(posedge clk) begin
        entered <= rst_n & enter_tvalid & enter_tready;
        sent    <= rst_n & s_out_tvalid & s_out_tready;
        verdict <= rst_n & late;
    end
    assign expired = verdict;

    accord_deadline_timer #(.T_MAX(T_MAX - T_GUARD - LATE), .IN_WORDS(ENTER_WORDS), .OUT_WORDS(OUT_WORDS), .DEPTH(TIMER_DEPTH),
                            .AGE_BITS(AGE_BITS)) deadline_timer (
        .clk(clk), .rst_n(rst_n),
        .in_tvalid(entered), .in_tready(1'b1),
        .out_tvalid(sent), .out_tready(1'b1),
        .expired(late), .elapsed(elapsed), .frames(frames), .retired(retired),
        .retire_strobe(retire_strobe), .overflow(overflow));

    // ---------------------------------------------------------------------------------------- observer
    accord_probe #(.OW(OW), .HIST_SHIFT(HIST_SHIFT)) probe (
        .clk(clk), .rst_n(rst_n),
        .occ_base({{(OW-AW_BASE-2){1'b0}}, occ_base}),
        .occ_evidence({{(OW-AW_EVIDENCE-2){1'b0}}, occ_evidence}),
        .occ_witness({{(OW-AW_WITNESS-2){1'b0}}, occ_witness}),
        .occ_out({{(OW-AW_OUT-2){1'b0}}, occ_out}),
        .occ_frame({{(OW-AW_FRAME-2){1'b0}}, occ_frame}), .passed_over(passed_over),
        .frames(frames), .retired(retired), .elapsed(elapsed), .expired(expired), .overflow(overflow),
        .retire_strobe(retire_strobe),
        .payload_write(pa_en & (|pa_we)), .payload_read(pb_en),
        .s_axi_awaddr(s_axi_awaddr), .s_axi_awvalid(s_axi_awvalid), .s_axi_awready(s_axi_awready),
        .s_axi_wdata(s_axi_wdata), .s_axi_wstrb(s_axi_wstrb), .s_axi_wvalid(s_axi_wvalid), .s_axi_wready(s_axi_wready),
        .s_axi_bresp(s_axi_bresp), .s_axi_bvalid(s_axi_bvalid), .s_axi_bready(s_axi_bready),
        .s_axi_araddr(s_axi_araddr), .s_axi_arvalid(s_axi_arvalid), .s_axi_arready(s_axi_arready),
        .s_axi_rdata(s_axi_rdata), .s_axi_rresp(s_axi_rresp), .s_axi_rvalid(s_axi_rvalid), .s_axi_rready(s_axi_rready));
endmodule
