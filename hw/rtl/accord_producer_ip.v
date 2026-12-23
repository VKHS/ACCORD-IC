// The producer IP from the open HLS flow: hw/gen/accord_producer_hls.v, with the pins of the IP that Vitis HLS
// exports from the same source (see accord_checker_ip.v).
//
//   control words     0x10 SCHEDULER (0 gap, 1 level), 0x18 and 0x1C SLACK (64 bits, signed; negative: unlimited)
//   counters          as in hls/include/accord_top.h, ProducerCounter
`timescale 1ns / 1ps
module accord_producer_ip #(
    parameter integer AW_PAYLOAD = 9        // log2 of the words of the payload buffer
) (
    (* X_INTERFACE_INFO = "xilinx.com:signal:clock:1.0 ap_clk CLK" *)
    (* X_INTERFACE_PARAMETER = "ASSOCIATED_BUSIF s_frame:m_evidence:m_witness:s_axi_control, ASSOCIATED_RESET ap_rst_n" *)
    input  wire        ap_clk,
    (* X_INTERFACE_INFO = "xilinx.com:signal:reset:1.0 ap_rst_n RST" *)
    (* X_INTERFACE_PARAMETER = "POLARITY ACTIVE_LOW" *)
    input  wire        ap_rst_n,
    input  wire [31:0] s_frame_tdata,
    input  wire        s_frame_tlast,
    input  wire        s_frame_tvalid,
    output wire        s_frame_tready,
    output wire [31:0] m_evidence_tdata,
    output wire        m_evidence_tlast,
    output wire        m_evidence_tvalid,
    input  wire        m_evidence_tready,
    output wire [31:0] m_witness_tdata,
    output wire        m_witness_tlast,
    output wire        m_witness_tvalid,
    input  wire        m_witness_tready,
    // the write port of the payload buffer: byte address; the read data are not used
    output wire [31:0] payload_Addr_A,
    output wire        payload_EN_A,
    output wire [3:0]  payload_WEN_A,
    output wire [31:0] payload_Din_A,
    input  wire [31:0] payload_Dout_A,
    input  wire [31:0] retired,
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
    wire [AW_PAYLOAD-1:0] pa0, pa1;
    wire        pe0, pe1, pw0, pw1;
    wire [31:0] pd0, pd1;
    wire [4:0]  ca0, ca1;
    wire        ce0, ce1, cw0, cw1;
    wire [31:0] cd0, cd1;
    wire        p0 = pe0 & pw0, p1 = pe1 & pw1, c0 = ce0 & cw0, c1 = ce1 & cw1;
    assign payload_EN_A   = p0 | p1;
    assign payload_WEN_A  = {4{p0 | p1}};
    assign payload_Addr_A = {{(30-AW_PAYLOAD){1'b0}}, p1 ? pa1 : pa0, 2'b00};
    assign payload_Din_A  = p1 ? pd1 : pd0;
`ifdef SYNTHESIS
    wire [32:0] frame_w = {s_frame_tlast, s_frame_tdata};
`else
    wire [32:0] frame_w = s_frame_tvalid ? {s_frame_tlast, s_frame_tdata} : 33'd0;      // see accord_checker_ip.v
`endif
    accord_producer_hls hls (
        .clock(ap_clk), .reset(ap_rst_n), .start_port(start), .done_port(done), .idle_port(idle),
        .s_frame_TDATA(frame_w), .s_frame_TVALID(s_frame_tvalid), .s_frame_TREADY(s_frame_tready),
        .m_evidence_TDATA({m_evidence_tlast, m_evidence_tdata}), .m_evidence_TVALID(m_evidence_tvalid), .m_evidence_TREADY(m_evidence_tready),
        .m_witness_TDATA({m_witness_tlast, m_witness_tdata}), .m_witness_TVALID(m_witness_tvalid), .m_witness_TREADY(m_witness_tready),
        .payload_address0(pa0), .payload_address1(pa1), .payload_ce0(pe0), .payload_ce1(pe1), .payload_we0(pw0), .payload_we1(pw1),
        .payload_d0(pd0), .payload_d1(pd1),
        .counters_address0(ca0), .counters_address1(ca1), .counters_ce0(ce0), .counters_ce1(ce1),
        .counters_we0(cw0), .counters_we1(cw1), .counters_d0(cd0), .counters_d1(cd1),
        .retired(retired), .scheduler(words[31:0]), .slack(words[127:64]));
    accord_ip_regs regs (
        .clk(ap_clk), .rst_n(ap_rst_n), .start(start), .done(done), .idle(idle), .words(words),
        .count_we(c0 | c1), .count_addr(c1 ? ca1 : ca0), .count_data(c1 ? cd1 : cd0), .clash((p0 & p1) | (c0 & c1)),
        .s_axi_awaddr(s_axi_control_awaddr), .s_axi_awvalid(s_axi_control_awvalid), .s_axi_awready(s_axi_control_awready),
        .s_axi_wdata(s_axi_control_wdata), .s_axi_wstrb(s_axi_control_wstrb), .s_axi_wvalid(s_axi_control_wvalid),
        .s_axi_wready(s_axi_control_wready), .s_axi_bresp(s_axi_control_bresp), .s_axi_bvalid(s_axi_control_bvalid),
        .s_axi_bready(s_axi_control_bready), .s_axi_araddr(s_axi_control_araddr), .s_axi_arvalid(s_axi_control_arvalid),
        .s_axi_arready(s_axi_control_arready), .s_axi_rdata(s_axi_control_rdata), .s_axi_rresp(s_axi_control_rresp),
        .s_axi_rvalid(s_axi_control_rvalid), .s_axi_rready(s_axi_control_rready));
endmodule
