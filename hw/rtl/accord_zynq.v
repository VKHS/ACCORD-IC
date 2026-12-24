// The programmable logic of an overlay for a Zynq-7000, in open RTL from port to port: the complete relation path
// (accord_path), the DMA that feeds it, and the bridge from the general-purpose port of the PS to their registers.
//
//   s_gp   M_AXI_GP0 of the PS, AXI3: control. 0x0000 the path (probe, producer IP, checker IP), 0x1000 the DMA
//   m_hp   S_AXI_HP0 of the PS, AXI3, 64 bits: packets from and to the DDR memory
//
// There is no vendor block in it, so this module is what the simulation of hw/pynq_z2 runs under the PS driver, and what
// hw/pynq_z2/accord_pynq_z2.v puts beside the processor on the board.
`timescale 1ns / 1ps
module accord_zynq #(
    parameter integer AW_BASE     = 6,       // the parameters of the shell (accord_pl_shell.v)
    parameter integer AW_EVIDENCE = 11,
    parameter integer AW_WITNESS  = 8,
    parameter integer AW_OUT      = 6,
    parameter integer AW_PAYLOAD  = 9,
    parameter integer T_MAX       = 80000,
    parameter integer T_GUARD     = 2032,
    parameter integer BASE_WORDS  = 11,
    parameter integer OUT_WORDS   = 12,
    parameter integer TIMER_DEPTH = 8,
    parameter integer HIST_SHIFT  = 12
) (
    input  wire        clk,
    input  wire        rst_n,
    // general-purpose port: the PS reads and writes registers
    input  wire [31:0] s_gp_araddr,
    input  wire [3:0]  s_gp_arlen,
    input  wire [1:0]  s_gp_arburst,
    input  wire [11:0] s_gp_arid,
    input  wire        s_gp_arvalid,
    output wire        s_gp_arready,
    output wire [31:0] s_gp_rdata,
    output wire [1:0]  s_gp_rresp,
    output wire        s_gp_rlast,
    output wire [11:0] s_gp_rid,
    output wire        s_gp_rvalid,
    input  wire        s_gp_rready,
    input  wire [31:0] s_gp_awaddr,
    input  wire [3:0]  s_gp_awlen,
    input  wire [1:0]  s_gp_awburst,
    input  wire [11:0] s_gp_awid,
    input  wire        s_gp_awvalid,
    output wire        s_gp_awready,
    input  wire [31:0] s_gp_wdata,
    input  wire [3:0]  s_gp_wstrb,
    input  wire        s_gp_wvalid,
    output wire        s_gp_wready,
    output wire [1:0]  s_gp_bresp,
    output wire [11:0] s_gp_bid,
    output wire        s_gp_bvalid,
    input  wire        s_gp_bready,
    // high-performance port: the DMA reads and writes memory
    output wire [31:0] m_hp_araddr,
    output wire [3:0]  m_hp_arlen,
    output wire [1:0]  m_hp_arid,
    output wire [3:0]  m_hp_arqos,
    output wire        m_hp_arvalid,
    input  wire        m_hp_arready,
    input  wire [63:0] m_hp_rdata,
    input  wire [1:0]  m_hp_rresp,
    input  wire [1:0]  m_hp_rid,
    input  wire        m_hp_rvalid,
    output wire        m_hp_rready,
    output wire [31:0] m_hp_awaddr,
    output wire [3:0]  m_hp_awlen,
    output wire [1:0]  m_hp_awid,
    output wire        m_hp_awvalid,
    input  wire        m_hp_awready,
    output wire [63:0] m_hp_wdata,
    output wire [7:0]  m_hp_wstrb,
    output wire        m_hp_wlast,
    output wire        m_hp_wvalid,
    input  wire        m_hp_wready,
    input  wire [1:0]  m_hp_bresp,
    input  wire        m_hp_bvalid,
    output wire        m_hp_bready,
    // a word moves on: [0] base packets in, [1] frame packets in, [2] output packets out
    output wire [2:0]  moving
);
    wire [9:0]  r_araddr, r_awaddr;
    wire [1:0]  r_arvalid, r_arready, r_rvalid, r_awvalid, r_awready, r_bvalid;
    wire [63:0] r_rdata;
    wire [31:0] r_wdata;
    wire [3:0]  r_wstrb;
    wire [1:0]  path_rresp, path_bresp;
    wire        r_rready, r_bready, unused_path_wready, unused_dma_wready;
    accord_gp_bridge #(.IDW(12)) bridge (
        .clk(clk), .rst_n(rst_n),
        .s_araddr(s_gp_araddr), .s_arlen(s_gp_arlen), .s_arburst(s_gp_arburst), .s_arid(s_gp_arid), .s_arvalid(s_gp_arvalid),
        .s_arready(s_gp_arready), .s_rdata(s_gp_rdata), .s_rresp(s_gp_rresp), .s_rlast(s_gp_rlast), .s_rid(s_gp_rid),
        .s_rvalid(s_gp_rvalid), .s_rready(s_gp_rready),
        .s_awaddr(s_gp_awaddr), .s_awlen(s_gp_awlen), .s_awburst(s_gp_awburst), .s_awid(s_gp_awid), .s_awvalid(s_gp_awvalid),
        .s_awready(s_gp_awready), .s_wdata(s_gp_wdata), .s_wstrb(s_gp_wstrb), .s_wvalid(s_gp_wvalid), .s_wready(s_gp_wready),
        .s_bresp(s_gp_bresp), .s_bid(s_gp_bid), .s_bvalid(s_gp_bvalid), .s_bready(s_gp_bready),
        .m_araddr(r_araddr), .m_arvalid(r_arvalid), .m_arready(r_arready), .m_rdata(r_rdata), .m_rresp({2'b00, path_rresp}),
        .m_rvalid(r_rvalid), .m_rready(r_rready), .m_awaddr(r_awaddr), .m_awvalid(r_awvalid), .m_awready(r_awready),
        .m_wdata(r_wdata), .m_wstrb(r_wstrb), .m_bresp({2'b00, path_bresp}), .m_bvalid(r_bvalid), .m_bready(r_bready));

    wire [31:0] base_tdata, frame_tdata, out_tdata;
    wire        base_tlast, base_tvalid, base_tready, frame_tlast, frame_tvalid, frame_tready, out_tlast, out_tvalid, out_tready;
    accord_dma dma (
        .clk(clk), .rst_n(rst_n),
        .m_base_tdata(base_tdata), .m_base_tlast(base_tlast), .m_base_tvalid(base_tvalid), .m_base_tready(base_tready),
        .m_frame_tdata(frame_tdata), .m_frame_tlast(frame_tlast), .m_frame_tvalid(frame_tvalid), .m_frame_tready(frame_tready),
        .s_out_tdata(out_tdata), .s_out_tlast(out_tlast), .s_out_tvalid(out_tvalid), .s_out_tready(out_tready),
        .s_axi_awaddr(r_awaddr[8:0]), .s_axi_awvalid(r_awvalid[1]), .s_axi_awready(r_awready[1]), .s_axi_wdata(r_wdata),
        .s_axi_wvalid(r_awvalid[1]), .s_axi_wready(unused_dma_wready), .s_axi_bvalid(r_bvalid[1]), .s_axi_bready(r_bready),
        .s_axi_araddr(r_araddr[8:0]), .s_axi_arvalid(r_arvalid[1]), .s_axi_arready(r_arready[1]), .s_axi_rdata(r_rdata[63:32]),
        .s_axi_rvalid(r_rvalid[1]), .s_axi_rready(r_rready),
        .m_axi_araddr(m_hp_araddr), .m_axi_arlen(m_hp_arlen), .m_axi_arid(m_hp_arid), .m_axi_arqos(m_hp_arqos), .m_axi_arvalid(m_hp_arvalid),
        .m_axi_arready(m_hp_arready), .m_axi_rdata(m_hp_rdata), .m_axi_rresp(m_hp_rresp), .m_axi_rid(m_hp_rid), .m_axi_rvalid(m_hp_rvalid),
        .m_axi_rready(m_hp_rready), .m_axi_awaddr(m_hp_awaddr), .m_axi_awlen(m_hp_awlen), .m_axi_awid(m_hp_awid), .m_axi_awvalid(m_hp_awvalid),
        .m_axi_awready(m_hp_awready), .m_axi_wdata(m_hp_wdata), .m_axi_wstrb(m_hp_wstrb), .m_axi_wlast(m_hp_wlast), .m_axi_wvalid(m_hp_wvalid),
        .m_axi_wready(m_hp_wready), .m_axi_bresp(m_hp_bresp), .m_axi_bvalid(m_hp_bvalid), .m_axi_bready(m_hp_bready));

    accord_path #(
        .AW_BASE(AW_BASE), .AW_EVIDENCE(AW_EVIDENCE), .AW_WITNESS(AW_WITNESS), .AW_OUT(AW_OUT), .AW_PAYLOAD(AW_PAYLOAD),
        .T_MAX(T_MAX), .T_GUARD(T_GUARD), .BASE_WORDS(BASE_WORDS), .OUT_WORDS(OUT_WORDS), .TIMER_DEPTH(TIMER_DEPTH),
        .HIST_SHIFT(HIST_SHIFT)
    ) path (
        .clk(clk), .rst_n(rst_n),
        .s_base_tdata(base_tdata), .s_base_tlast(base_tlast), .s_base_tvalid(base_tvalid), .s_base_tready(base_tready),
        .s_frame_tdata(frame_tdata), .s_frame_tlast(frame_tlast), .s_frame_tvalid(frame_tvalid), .s_frame_tready(frame_tready),
        .m_out_tdata(out_tdata), .m_out_tlast(out_tlast), .m_out_tvalid(out_tvalid), .m_out_tready(out_tready),
        .fault_in(1'b0),
        .s_axi_awaddr(r_awaddr), .s_axi_awvalid(r_awvalid[0]), .s_axi_awready(r_awready[0]), .s_axi_wdata(r_wdata),
        .s_axi_wstrb(r_wstrb), .s_axi_wvalid(r_awvalid[0]), .s_axi_wready(unused_path_wready), .s_axi_bresp(path_bresp),
        .s_axi_bvalid(r_bvalid[0]), .s_axi_bready(r_bready),
        .s_axi_araddr(r_araddr), .s_axi_arvalid(r_arvalid[0]), .s_axi_arready(r_arready[0]), .s_axi_rdata(r_rdata[31:0]),
        .s_axi_rresp(path_rresp), .s_axi_rvalid(r_rvalid[0]), .s_axi_rready(r_rready));

    assign moving = {out_tvalid & out_tready, frame_tvalid & frame_tready, base_tvalid & base_tready};
endmodule
