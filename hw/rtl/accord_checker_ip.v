// The checker IP: the core from the open HLS flow (accord_checker_hls.v, hls/bambu/build.py) with a control block around it, so that
// the registers are those Vitis HLS gives the same function. A wrapper with these ports around the core of another HLS tool is
// all it takes to use that one instead.
//
//   control words     0x10 BURST: output packets per TLAST
//   counters          as in hls/include/accord_top.h, CheckerCounter
`timescale 1ns / 1ps
module accord_checker_ip #(
    parameter integer AW_PAYLOAD = 9        // log2 of the words of the payload buffer
) (
    (* X_INTERFACE_INFO = "xilinx.com:signal:clock:1.0 ap_clk CLK" *)
    (* X_INTERFACE_PARAMETER = "ASSOCIATED_BUSIF s_base:s_evidence:s_witness:m_out:s_axi_control, ASSOCIATED_RESET ap_rst_n" *)
    input  wire        ap_clk,
    (* X_INTERFACE_INFO = "xilinx.com:signal:reset:1.0 ap_rst_n RST" *)
    (* X_INTERFACE_PARAMETER = "POLARITY ACTIVE_LOW" *)
    input  wire        ap_rst_n,
    input  wire [31:0] s_base_tdata,
    input  wire        s_base_tlast,
    input  wire        s_base_tvalid,
    output wire        s_base_tready,
    input  wire [31:0] s_evidence_tdata,
    input  wire        s_evidence_tlast,
    input  wire        s_evidence_tvalid,
    output wire        s_evidence_tready,
    input  wire [31:0] s_witness_tdata,
    input  wire        s_witness_tlast,
    input  wire        s_witness_tvalid,
    output wire        s_witness_tready,
    output wire [31:0] m_out_tdata,
    output wire        m_out_tlast,
    output wire        m_out_tvalid,
    input  wire        m_out_tready,
    // the guarded read port of the payload buffer: byte address, the word a cycle later; no way to write
    output wire [31:0] payload_Addr_A,
    output wire        payload_EN_A,
    input  wire [31:0] payload_Dout_A,
    input  wire        deadline_expired,
    input  wire        fault_in,
    input  wire [7:0]  s_axi_control_awaddr,
    input  wire        s_axi_control_awvalid,
    output wire        s_axi_control_awready,
    input  wire [31:0] s_axi_control_wdata,
    input  wire [3:0]  s_axi_control_wstrb,
    input  wire        s_axi_control_wvalid,
    output wire        s_axi_control_wready,
    output wire [1:0]  s_axi_control_bresp,
    output wire        s_axi_control_bvalid,
    input  wire        s_axi_control_bready,
    input  wire [7:0]  s_axi_control_araddr,
    input  wire        s_axi_control_arvalid,
    output wire        s_axi_control_arready,
    output wire [31:0] s_axi_control_rdata,
    output wire [1:0]  s_axi_control_rresp,
    output wire        s_axi_control_rvalid,
    input  wire        s_axi_control_rready
);
    wire [127:0] words;
    wire         start, done, idle;
    // the tool gives every memory two ports; one at a time is in use, and register CLASH says if that ever fails
    wire [AW_PAYLOAD-1:0] pa0, pa1;
    wire        pe0, pe1;
    wire [4:0]  ca0, ca1;
    wire        ce0, ce1, cw0, cw1;
    wire [31:0] cd0, cd1;
    wire        c0 = ce0 & cw0, c1 = ce1 & cw1;
    assign payload_EN_A   = pe0 | pe1;
    assign payload_Addr_A = {{(30-AW_PAYLOAD){1'b0}}, pe1 ? pa1 : pa0, 2'b00};
    // A word that is not valid is never used. Four-state simulators are given a defined one all the same, because the
    // generated control logic compares it before it looks at valid.
`ifdef SYNTHESIS
    wire [32:0] base_w     = {s_base_tlast, s_base_tdata};
    wire [32:0] evidence_w = {s_evidence_tlast, s_evidence_tdata};
    wire [32:0] witness_w  = {s_witness_tlast, s_witness_tdata};
`else
    wire [32:0] base_w     = s_base_tvalid ? {s_base_tlast, s_base_tdata} : 33'd0;
    wire [32:0] evidence_w = s_evidence_tvalid ? {s_evidence_tlast, s_evidence_tdata} : 33'd0;
    wire [32:0] witness_w  = s_witness_tvalid ? {s_witness_tlast, s_witness_tdata} : 33'd0;
`endif
    accord_checker_hls hls (
        .clock(ap_clk), .reset(ap_rst_n), .start_port(start), .done_port(done), .idle_port(idle),
        .s_base_TDATA(base_w), .s_base_TVALID(s_base_tvalid), .s_base_TREADY(s_base_tready),
        .s_evidence_TDATA(evidence_w), .s_evidence_TVALID(s_evidence_tvalid), .s_evidence_TREADY(s_evidence_tready),
        .s_witness_TDATA(witness_w), .s_witness_TVALID(s_witness_tvalid), .s_witness_TREADY(s_witness_tready),
        .m_out_TDATA({m_out_tlast, m_out_tdata}), .m_out_TVALID(m_out_tvalid), .m_out_TREADY(m_out_tready),
        .payload_address0(pa0), .payload_address1(pa1), .payload_ce0(pe0), .payload_ce1(pe1),
        .payload_q0(payload_Dout_A), .payload_q1(payload_Dout_A),
        .counters_address0(ca0), .counters_address1(ca1), .counters_ce0(ce0), .counters_ce1(ce1),
        .counters_we0(cw0), .counters_we1(cw1), .counters_d0(cd0), .counters_d1(cd1),
        .deadline_expired(deadline_expired), .fault_in(fault_in), .burst(words[31:0]));
    accord_ip_regs regs (
        .clk(ap_clk), .rst_n(ap_rst_n), .start(start), .done(done), .idle(idle), .words(words),
        .count_we(c0 | c1), .count_addr(c1 ? ca1 : ca0), .count_data(c1 ? cd1 : cd0), .clash((pe0 & pe1) | (c0 & c1)),
        .s_axi_awaddr(s_axi_control_awaddr), .s_axi_awvalid(s_axi_control_awvalid), .s_axi_awready(s_axi_control_awready),
        .s_axi_wdata(s_axi_control_wdata), .s_axi_wstrb(s_axi_control_wstrb), .s_axi_wvalid(s_axi_control_wvalid),
        .s_axi_wready(s_axi_control_wready), .s_axi_bresp(s_axi_control_bresp), .s_axi_bvalid(s_axi_control_bvalid),
        .s_axi_bready(s_axi_control_bready), .s_axi_araddr(s_axi_control_araddr), .s_axi_arvalid(s_axi_control_arvalid),
        .s_axi_arready(s_axi_control_arready), .s_axi_rdata(s_axi_control_rdata), .s_axi_rresp(s_axi_control_rresp),
        .s_axi_rvalid(s_axi_control_rvalid), .s_axi_rready(s_axi_control_rready));
endmodule
