// The complete relation path in one module: the shell with its queues, payload buffer, deadline timer and probe, the
// producer IP, the checker IP, and one control port for all three. Everything here is Verilog that open tools read:
// the shell is written by hand, the two IPs come out of the C++ sources through the open HLS flow (hls/bambu,
// hw/gen).
//
//   s_base     base packets of the base engine: the only stream the base path needs
//   s_frame    frame packets of the base engine for the producer: the lattice as it is made, and a copy of the logits
//   enter      the handshake of the stream a frame enters the programmable logic with (observed): its time begins there
//   m_out      output packets, one per frame, in order
//   s_axi      control, 1 KB: 0x000 the probe, 0x100 the producer IP, 0x200 the checker IP
//   fault_in   escalation input of an external fault monitor; tie to 0 if there is none
//
// accord_system.v puts the base engine in front of it. hw/path simulates it alone, with the PS in the place of the base
// engine, because a PS can send frames no trained network would produce.
`timescale 1ns / 1ps
module accord_path #(
    parameter integer AW_BASE     = 6,       // the parameters of the shell (accord_pl_shell.v)
    parameter integer AW_FRAME    = 11,
    parameter integer AW_EVIDENCE = 11,
    parameter integer AW_WITNESS  = 8,
    parameter integer AW_OUT      = 6,
    parameter integer AW_PAYLOAD  = 9,
    parameter integer T_MAX       = 80000,
    parameter integer T_GUARD     = 2032,
    parameter integer ENTER_WORDS = 11,
    parameter integer FRAME_WORDS = 523,
    parameter integer FRAME_DROP  = 0,
    parameter integer OUT_WORDS   = 12,
    parameter integer TIMER_DEPTH = 8,
    parameter integer HIST_SHIFT  = 12
) (
    (* X_INTERFACE_INFO = "xilinx.com:signal:clock:1.0 clk CLK" *)
    (* X_INTERFACE_PARAMETER = "ASSOCIATED_BUSIF s_base:s_frame:m_out:s_axi, ASSOCIATED_RESET rst_n" *)
    input  wire        clk,
    (* X_INTERFACE_INFO = "xilinx.com:signal:reset:1.0 rst_n RST" *)
    (* X_INTERFACE_PARAMETER = "POLARITY ACTIVE_LOW" *)
    input  wire        rst_n,
    input  wire        enter_tvalid,
    input  wire        enter_tready,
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
    input  wire        fault_in,
    input  wire [9:0]  s_axi_awaddr,
    input  wire        s_axi_awvalid,
    output wire        s_axi_awready,
    input  wire [31:0] s_axi_wdata,
    input  wire [3:0]  s_axi_wstrb,
    input  wire        s_axi_wvalid,
    output wire        s_axi_wready,
    output wire [1:0]  s_axi_bresp,
    output wire        s_axi_bvalid,
    input  wire        s_axi_bready,
    input  wire [9:0]  s_axi_araddr,
    input  wire        s_axi_arvalid,
    output wire        s_axi_arready,
    output wire [31:0] s_axi_rdata,
    output wire [1:0]  s_axi_rresp,
    output wire        s_axi_rvalid,
    input  wire        s_axi_rready
);
    // ---------------------------------------------------------------------------------------- control port
    wire [7:0]  ctl_awaddr, ctl_araddr;
    wire [31:0] ctl_wdata;
    wire [3:0]  ctl_wstrb;
    wire        ctl_bready, ctl_rready;
    wire [2:0]  ctl_awvalid, ctl_awready, ctl_wvalid, ctl_wready, ctl_bvalid, ctl_arvalid, ctl_arready, ctl_rvalid;
    wire [95:0] ctl_rdata;
    wire [5:0]  ctl_bresp, ctl_rresp;
    accord_axil_decoder control (
        .clk(clk), .rst_n(rst_n),
        .s_awaddr(s_axi_awaddr), .s_awvalid(s_axi_awvalid), .s_awready(s_axi_awready), .s_wdata(s_axi_wdata), .s_wstrb(s_axi_wstrb),
        .s_wvalid(s_axi_wvalid), .s_wready(s_axi_wready), .s_bresp(s_axi_bresp), .s_bvalid(s_axi_bvalid), .s_bready(s_axi_bready),
        .s_araddr(s_axi_araddr), .s_arvalid(s_axi_arvalid), .s_arready(s_axi_arready), .s_rdata(s_axi_rdata), .s_rresp(s_axi_rresp),
        .s_rvalid(s_axi_rvalid), .s_rready(s_axi_rready),
        .m_awaddr(ctl_awaddr), .m_awvalid(ctl_awvalid), .m_awready(ctl_awready), .m_wdata(ctl_wdata), .m_wstrb(ctl_wstrb),
        .m_wvalid(ctl_wvalid), .m_bvalid(ctl_bvalid), .m_bready(ctl_bready), .m_araddr(ctl_araddr), .m_arvalid(ctl_arvalid),
        .m_arready(ctl_arready), .m_rdata(ctl_rdata), .m_rvalid(ctl_rvalid), .m_rready(ctl_rready));

    // ---------------------------------------------------------------------------------------- between the parts
    wire [31:0] pe_tdata, pw_tdata, sb_tdata, se_tdata, sw_tdata, co_tdata;     // producer, shell and checker streams
    wire        pe_tlast, pe_tvalid, pe_tready, pw_tlast, pw_tvalid, pw_tready;
    wire        sb_tlast, sb_tvalid, sb_tready, se_tlast, se_tvalid, se_tready, sw_tlast, sw_tvalid, sw_tready;
    wire        co_tlast, co_tvalid, co_tready;
    wire [31:0] sf_tdata;
    wire        sf_tlast, sf_tvalid, sf_tready;
    wire [31:0] pa_addr, pa_din, pa_dout, pb_addr, pb_dout, retired;
    wire [3:0]  pa_we;
    wire        pa_en, pb_en, expired;

    accord_pl_shell #(
        .AW_BASE(AW_BASE), .AW_EVIDENCE(AW_EVIDENCE), .AW_WITNESS(AW_WITNESS), .AW_OUT(AW_OUT), .AW_PAYLOAD(AW_PAYLOAD),
        .T_MAX(T_MAX), .T_GUARD(T_GUARD), .ENTER_WORDS(ENTER_WORDS), .FRAME_WORDS(FRAME_WORDS), .FRAME_DROP(FRAME_DROP), .AW_FRAME(AW_FRAME),
        .OUT_WORDS(OUT_WORDS), .TIMER_DEPTH(TIMER_DEPTH), .HIST_SHIFT(HIST_SHIFT)
    ) shell (
        .clk(clk), .rst_n(rst_n),
        .enter_tvalid(enter_tvalid), .enter_tready(enter_tready),
        .s_base_tdata(s_base_tdata), .s_base_tlast(s_base_tlast), .s_base_tvalid(s_base_tvalid), .s_base_tready(s_base_tready),
        .s_frame_tdata(s_frame_tdata), .s_frame_tlast(s_frame_tlast), .s_frame_tvalid(s_frame_tvalid), .s_frame_tready(s_frame_tready),
        .m_frame_tdata(sf_tdata), .m_frame_tlast(sf_tlast), .m_frame_tvalid(sf_tvalid), .m_frame_tready(sf_tready),
        .m_out_tdata(m_out_tdata), .m_out_tlast(m_out_tlast), .m_out_tvalid(m_out_tvalid), .m_out_tready(m_out_tready),
        .s_evidence_tdata(pe_tdata), .s_evidence_tlast(pe_tlast), .s_evidence_tvalid(pe_tvalid), .s_evidence_tready(pe_tready),
        .s_witness_tdata(pw_tdata), .s_witness_tlast(pw_tlast), .s_witness_tvalid(pw_tvalid), .s_witness_tready(pw_tready),
        .pa_addr(pa_addr), .pa_en(pa_en), .pa_we(pa_we), .pa_din(pa_din), .pa_dout(pa_dout), .retired(retired),
        .m_base_tdata(sb_tdata), .m_base_tlast(sb_tlast), .m_base_tvalid(sb_tvalid), .m_base_tready(sb_tready),
        .m_evidence_tdata(se_tdata), .m_evidence_tlast(se_tlast), .m_evidence_tvalid(se_tvalid), .m_evidence_tready(se_tready),
        .m_witness_tdata(sw_tdata), .m_witness_tlast(sw_tlast), .m_witness_tvalid(sw_tvalid), .m_witness_tready(sw_tready),
        .s_out_tdata(co_tdata), .s_out_tlast(co_tlast), .s_out_tvalid(co_tvalid), .s_out_tready(co_tready),
        .pb_addr(pb_addr), .pb_en(pb_en), .pb_dout(pb_dout), .expired(expired),
        .s_axi_awaddr(ctl_awaddr), .s_axi_awvalid(ctl_awvalid[0]), .s_axi_awready(ctl_awready[0]), .s_axi_wdata(ctl_wdata),
        .s_axi_wstrb(ctl_wstrb), .s_axi_wvalid(ctl_wvalid[0]), .s_axi_wready(ctl_wready[0]), .s_axi_bresp(ctl_bresp[1:0]),
        .s_axi_bvalid(ctl_bvalid[0]), .s_axi_bready(ctl_bready), .s_axi_araddr(ctl_araddr), .s_axi_arvalid(ctl_arvalid[0]),
        .s_axi_arready(ctl_arready[0]), .s_axi_rdata(ctl_rdata[31:0]), .s_axi_rresp(ctl_rresp[1:0]), .s_axi_rvalid(ctl_rvalid[0]),
        .s_axi_rready(ctl_rready));

    accord_producer_ip #(.AW_PAYLOAD(AW_PAYLOAD)) producer (
        .ap_clk(clk), .ap_rst_n(rst_n),
        .s_frame_tdata(sf_tdata), .s_frame_tlast(sf_tlast), .s_frame_tvalid(sf_tvalid), .s_frame_tready(sf_tready),
        .m_evidence_tdata(pe_tdata), .m_evidence_tlast(pe_tlast), .m_evidence_tvalid(pe_tvalid), .m_evidence_tready(pe_tready),
        .m_witness_tdata(pw_tdata), .m_witness_tlast(pw_tlast), .m_witness_tvalid(pw_tvalid), .m_witness_tready(pw_tready),
        .payload_Addr_A(pa_addr), .payload_EN_A(pa_en), .payload_WEN_A(pa_we), .payload_Din_A(pa_din), .payload_Dout_A(pa_dout),
        .retired(retired),
        .s_axi_control_awaddr(ctl_awaddr), .s_axi_control_awvalid(ctl_awvalid[1]), .s_axi_control_awready(ctl_awready[1]),
        .s_axi_control_wdata(ctl_wdata), .s_axi_control_wstrb(ctl_wstrb), .s_axi_control_wvalid(ctl_wvalid[1]),
        .s_axi_control_wready(ctl_wready[1]), .s_axi_control_bresp(ctl_bresp[3:2]), .s_axi_control_bvalid(ctl_bvalid[1]),
        .s_axi_control_bready(ctl_bready), .s_axi_control_araddr(ctl_araddr), .s_axi_control_arvalid(ctl_arvalid[1]),
        .s_axi_control_arready(ctl_arready[1]), .s_axi_control_rdata(ctl_rdata[63:32]), .s_axi_control_rresp(ctl_rresp[3:2]),
        .s_axi_control_rvalid(ctl_rvalid[1]), .s_axi_control_rready(ctl_rready));

    accord_checker_ip #(.AW_PAYLOAD(AW_PAYLOAD)) checker_ip (
        .ap_clk(clk), .ap_rst_n(rst_n),
        .s_base_tdata(sb_tdata), .s_base_tlast(sb_tlast), .s_base_tvalid(sb_tvalid), .s_base_tready(sb_tready),
        .s_evidence_tdata(se_tdata), .s_evidence_tlast(se_tlast), .s_evidence_tvalid(se_tvalid), .s_evidence_tready(se_tready),
        .s_witness_tdata(sw_tdata), .s_witness_tlast(sw_tlast), .s_witness_tvalid(sw_tvalid), .s_witness_tready(sw_tready),
        .m_out_tdata(co_tdata), .m_out_tlast(co_tlast), .m_out_tvalid(co_tvalid), .m_out_tready(co_tready),
        .payload_Addr_A(pb_addr), .payload_EN_A(pb_en), .payload_Dout_A(pb_dout),
        .deadline_expired(expired), .fault_in(fault_in),
        .s_axi_control_awaddr(ctl_awaddr), .s_axi_control_awvalid(ctl_awvalid[2]), .s_axi_control_awready(ctl_awready[2]),
        .s_axi_control_wdata(ctl_wdata), .s_axi_control_wstrb(ctl_wstrb), .s_axi_control_wvalid(ctl_wvalid[2]),
        .s_axi_control_wready(ctl_wready[2]), .s_axi_control_bresp(ctl_bresp[5:4]), .s_axi_control_bvalid(ctl_bvalid[2]),
        .s_axi_control_bready(ctl_bready), .s_axi_control_araddr(ctl_araddr), .s_axi_control_arvalid(ctl_arvalid[2]),
        .s_axi_control_arready(ctl_arready[2]), .s_axi_control_rdata(ctl_rdata[95:64]), .s_axi_control_rresp(ctl_rresp[5:4]),
        .s_axi_control_rvalid(ctl_rvalid[2]), .s_axi_control_rready(ctl_rready));
endmodule
