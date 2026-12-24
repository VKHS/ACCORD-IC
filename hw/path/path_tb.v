// Simulation top of hw/path: the relation path (hw/rtl/accord_path.v) with the PS in the place of the base engine, so a frame
// enters with its base packet. Its pins are as they are, and beside them stands what the bench observes inside: the handshakes between the parts, never a value the design computes with.
// poke_* flips bits of the payload memory, as an upset of the memory would.
`timescale 1ns / 1ps
module path_tb #(
    parameter integer AW_BASE = 6, AW_FRAME = 11, AW_EVIDENCE = 11, AW_WITNESS = 8, AW_OUT = 6, AW_PAYLOAD = 9,
    parameter integer T_MAX = 80000, T_GUARD = 2032, ENTER_WORDS = 11, FRAME_WORDS = 523, FRAME_DROP = 0, OUT_WORDS = 12, TIMER_DEPTH = 8, HIST_SHIFT = 12
) (
    input  wire        clk, rst_n, fault_in,
    input  wire [31:0] s_base_tdata,  input  wire s_base_tlast, s_base_tvalid,   output wire s_base_tready,
    input  wire [31:0] s_frame_tdata, input  wire s_frame_tlast, s_frame_tvalid, output wire s_frame_tready,
    output wire [31:0] m_out_tdata,   output wire m_out_tlast, m_out_tvalid,     input  wire m_out_tready,
    input  wire [9:0]  s_axi_awaddr,  input  wire s_axi_awvalid, output wire s_axi_awready,
    input  wire [31:0] s_axi_wdata,   input  wire s_axi_wvalid,  output wire s_axi_wready,
    output wire [1:0]  s_axi_bresp,   output wire s_axi_bvalid,  input  wire s_axi_bready,
    input  wire [9:0]  s_axi_araddr,  input  wire s_axi_arvalid, output wire s_axi_arready,
    output wire [31:0] s_axi_rdata,   output wire [1:0] s_axi_rresp, output wire s_axi_rvalid, input wire s_axi_rready,
    // observed: a word of the evidence or a record enters and leaves its queue, a payload word is written or read, a
    // word of an output packet leaves the checker IP, frames that have left the gate, the deadline
    output wire        ev_base, ev_frame, ev_evidence_in, ev_witness_in, ev_evidence, ev_witness, ev_write, ev_read, ev_out, ev_expired,
    output wire [31:0] ev_addr, ev_retired,
    input  wire        poke_en, input wire [15:0] poke_addr, input wire [31:0] poke_bits
);
    accord_path #(
        .AW_BASE(AW_BASE), .AW_FRAME(AW_FRAME), .AW_EVIDENCE(AW_EVIDENCE), .AW_WITNESS(AW_WITNESS), .AW_OUT(AW_OUT), .AW_PAYLOAD(AW_PAYLOAD),
        .T_MAX(T_MAX), .T_GUARD(T_GUARD), .ENTER_WORDS(ENTER_WORDS), .FRAME_WORDS(FRAME_WORDS), .FRAME_DROP(FRAME_DROP), .OUT_WORDS(OUT_WORDS),
        .TIMER_DEPTH(TIMER_DEPTH), .HIST_SHIFT(HIST_SHIFT)
    ) path (
        .clk(clk), .rst_n(rst_n), .fault_in(fault_in), .enter_tvalid(s_base_tvalid), .enter_tready(s_base_tready),
        .s_base_tdata(s_base_tdata), .s_base_tlast(s_base_tlast), .s_base_tvalid(s_base_tvalid), .s_base_tready(s_base_tready),
        .s_frame_tdata(s_frame_tdata), .s_frame_tlast(s_frame_tlast), .s_frame_tvalid(s_frame_tvalid), .s_frame_tready(s_frame_tready),
        .m_out_tdata(m_out_tdata), .m_out_tlast(m_out_tlast), .m_out_tvalid(m_out_tvalid), .m_out_tready(m_out_tready),
        .s_axi_awaddr(s_axi_awaddr), .s_axi_awvalid(s_axi_awvalid), .s_axi_awready(s_axi_awready), .s_axi_wdata(s_axi_wdata),
        .s_axi_wstrb(4'hF), .s_axi_wvalid(s_axi_wvalid), .s_axi_wready(s_axi_wready), .s_axi_bresp(s_axi_bresp),
        .s_axi_bvalid(s_axi_bvalid), .s_axi_bready(s_axi_bready), .s_axi_araddr(s_axi_araddr), .s_axi_arvalid(s_axi_arvalid),
        .s_axi_arready(s_axi_arready), .s_axi_rdata(s_axi_rdata), .s_axi_rresp(s_axi_rresp), .s_axi_rvalid(s_axi_rvalid),
        .s_axi_rready(s_axi_rready));
    assign ev_base        = s_base_tvalid & s_base_tready;
    assign ev_frame       = s_frame_tvalid & s_frame_tready;
    assign ev_evidence_in = path.pe_tvalid & path.pe_tready;
    assign ev_witness_in  = path.pw_tvalid & path.pw_tready;
    assign ev_evidence    = path.se_tvalid & path.se_tready;
    assign ev_witness     = path.sw_tvalid & path.sw_tready;
    assign ev_write       = path.pa_en & (|path.pa_we);
    assign ev_read        = path.pb_en;
    assign ev_addr        = path.pb_en ? path.pb_addr >> 2 : path.pa_addr >> 2;
    assign ev_out         = path.co_tvalid & path.co_tready;
    assign ev_expired     = path.expired;
    assign ev_retired     = path.retired;
    always @(posedge clk) if (poke_en) path.shell.payload_buffer.mem[poke_addr[AW_PAYLOAD-1:0]] <= path.shell.payload_buffer.mem[poke_addr[AW_PAYLOAD-1:0]] ^ poke_bits;
endmodule
