// The programmable logic of the Ultra96-V2 (Zynq UltraScale+ ZU3EG) in open RTL, from port to port of the PS: the complete
// accelerator (accord_system: base engine and relation path), the DMA that moves its images and its results, and the bridge
// from the PS to their registers. The PS does DMA and control and nothing else, as in the paper (Sec. 3).
//
//   s_ctl   M_AXI_HPM0_FPD of the PS, AXI4, 32 bits: control. 0x0000 the accelerator (probe, producer IP, checker IP),
//           0x1000 the DMA
//   m_mem   S_AXI_HP0_FPD of the PS, AXI4, 64 bits: images from the DDR memory, output packets into it
//
// There is no vendor block in it. hw/ultra96/run.py simulates this module under the PS driver with a memory and a register master
// at its two ports; hw/ultra96/overlay.tcl puts it beside the PS in Vivado.
`timescale 1ns / 1ps
module accord_ultra96 #(
    parameter integer AW_BASE     = 6,       // the parameters of the shell (accord_pl_shell.v)
    parameter integer AW_FRAME    = 11,
    parameter integer AW_EVIDENCE = 11,
    parameter integer AW_WITNESS  = 8,
    parameter integer AW_OUT      = 6,
    parameter integer AW_PAYLOAD  = 9,
    parameter integer T_MAX       = 80000,
    parameter integer T_GUARD     = 2032,
    parameter integer IMAGE_WORDS = 769,
    parameter integer FRAME_WORDS = 523,
    parameter integer OUT_WORDS   = 12,
    parameter integer TIMER_DEPTH = 16,
    parameter integer HIST_SHIFT  = 12
) (
    (* X_INTERFACE_PARAMETER = "ASSOCIATED_BUSIF s_ctl:m_mem, ASSOCIATED_RESET rst_n" *)
    input  wire        clk,
    (* X_INTERFACE_PARAMETER = "POLARITY ACTIVE_LOW" *)
    input  wire        rst_n,
    // the PS reads and writes registers
    input  wire [39:0] s_ctl_araddr,
    input  wire [7:0]  s_ctl_arlen,
    input  wire [2:0]  s_ctl_arsize,         // 32 bits, as wide as the port
    input  wire [1:0]  s_ctl_arburst,
    input  wire [15:0] s_ctl_arid,
    input  wire        s_ctl_arvalid,
    output wire        s_ctl_arready,
    output wire [31:0] s_ctl_rdata,
    output wire [1:0]  s_ctl_rresp,
    output wire        s_ctl_rlast,
    output wire [15:0] s_ctl_rid,
    output wire        s_ctl_rvalid,
    input  wire        s_ctl_rready,
    input  wire [39:0] s_ctl_awaddr,
    input  wire [7:0]  s_ctl_awlen,
    input  wire [2:0]  s_ctl_awsize,
    input  wire [1:0]  s_ctl_awburst,
    input  wire [15:0] s_ctl_awid,
    input  wire        s_ctl_awvalid,
    output wire        s_ctl_awready,
    input  wire [31:0] s_ctl_wdata,
    input  wire [3:0]  s_ctl_wstrb,
    input  wire        s_ctl_wlast,
    input  wire        s_ctl_wvalid,
    output wire        s_ctl_wready,
    output wire [1:0]  s_ctl_bresp,
    output wire [15:0] s_ctl_bid,
    output wire        s_ctl_bvalid,
    input  wire        s_ctl_bready,
    // the DMA reads and writes memory
    output wire [39:0] m_mem_araddr,
    output wire [7:0]  m_mem_arlen,
    output wire [2:0]  m_mem_arsize,
    output wire [1:0]  m_mem_arburst,
    output wire [3:0]  m_mem_arcache,
    output wire [2:0]  m_mem_arprot,
    output wire        m_mem_arvalid,
    input  wire        m_mem_arready,
    input  wire [63:0] m_mem_rdata,
    input  wire [1:0]  m_mem_rresp,
    input  wire        m_mem_rlast,
    input  wire        m_mem_rvalid,
    output wire        m_mem_rready,
    output wire [39:0] m_mem_awaddr,
    output wire [7:0]  m_mem_awlen,
    output wire [2:0]  m_mem_awsize,
    output wire [1:0]  m_mem_awburst,
    output wire [3:0]  m_mem_awcache,
    output wire [2:0]  m_mem_awprot,
    output wire        m_mem_awvalid,
    input  wire        m_mem_awready,
    output wire [63:0] m_mem_wdata,
    output wire [7:0]  m_mem_wstrb,
    output wire        m_mem_wlast,
    output wire        m_mem_wvalid,
    input  wire        m_mem_wready,
    input  wire [1:0]  m_mem_bresp,
    input  wire        m_mem_bvalid,
    output wire        m_mem_bready,
    // status, for a lamp or a counter: a word moves on the image stream, on the output stream
    output wire [1:0]  moving
);
    wire [1:0]  r_wready;
    // the size of an access is the width of the port, WLAST follows from the length, RLAST from what was asked for, and a
    // register block takes address and data of a write together
    wire unused = &{1'b0, s_ctl_arsize, s_ctl_awsize, s_ctl_wlast, m_mem_rlast, s_ctl_araddr[39:32], s_ctl_awaddr[39:32], r_wready};

    wire [9:0]  r_araddr, r_awaddr;
    wire [1:0]  r_arvalid, r_arready, r_rvalid, r_awvalid, r_awready, r_bvalid;
    wire [63:0] r_rdata;
    wire [31:0] r_wdata;
    wire [3:0]  r_rresp, r_bresp, r_wstrb;
    wire        r_rready, r_bready;
    accord_reg_bridge #(.IDW(16)) bridge (
        .clk(clk), .rst_n(rst_n),
        .s_araddr(s_ctl_araddr[31:0]), .s_arlen(s_ctl_arlen), .s_arburst(s_ctl_arburst), .s_arid(s_ctl_arid), .s_arvalid(s_ctl_arvalid),
        .s_arready(s_ctl_arready), .s_rdata(s_ctl_rdata), .s_rresp(s_ctl_rresp), .s_rlast(s_ctl_rlast), .s_rid(s_ctl_rid),
        .s_rvalid(s_ctl_rvalid), .s_rready(s_ctl_rready), .s_awaddr(s_ctl_awaddr[31:0]), .s_awlen(s_ctl_awlen), .s_awburst(s_ctl_awburst),
        .s_awid(s_ctl_awid), .s_awvalid(s_ctl_awvalid), .s_awready(s_ctl_awready), .s_wdata(s_ctl_wdata), .s_wstrb(s_ctl_wstrb),
        .s_wvalid(s_ctl_wvalid), .s_wready(s_ctl_wready), .s_bresp(s_ctl_bresp), .s_bid(s_ctl_bid), .s_bvalid(s_ctl_bvalid),
        .s_bready(s_ctl_bready),
        .m_araddr(r_araddr), .m_arvalid(r_arvalid), .m_arready(r_arready), .m_rdata(r_rdata), .m_rresp(r_rresp), .m_rvalid(r_rvalid),
        .m_rready(r_rready), .m_awaddr(r_awaddr), .m_awvalid(r_awvalid), .m_awready(r_awready), .m_wdata(r_wdata), .m_wstrb(r_wstrb),
        .m_bresp(r_bresp), .m_bvalid(r_bvalid), .m_bready(r_bready));

    wire [31:0] img_tdata, out_tdata;
    wire        img_tlast, img_tvalid, img_tready, out_tlast, out_tvalid, out_tready;
    accord_dma dma (
        .clk(clk), .rst_n(rst_n),
        .m_img_tdata(img_tdata), .m_img_tlast(img_tlast), .m_img_tvalid(img_tvalid), .m_img_tready(img_tready),
        .s_out_tdata(out_tdata), .s_out_tlast(out_tlast), .s_out_tvalid(out_tvalid), .s_out_tready(out_tready),
        .s_axi_awaddr(r_awaddr[8:0]), .s_axi_awvalid(r_awvalid[1]), .s_axi_awready(r_awready[1]), .s_axi_wdata(r_wdata),
        .s_axi_wvalid(r_awvalid[1]), .s_axi_wready(r_wready[1]), .s_axi_bvalid(r_bvalid[1]), .s_axi_bready(r_bready),
        .s_axi_araddr(r_araddr[8:0]), .s_axi_arvalid(r_arvalid[1]), .s_axi_arready(r_arready[1]), .s_axi_rdata(r_rdata[63:32]),
        .s_axi_rvalid(r_rvalid[1]), .s_axi_rready(r_rready),
        .m_axi_araddr(m_mem_araddr[31:0]), .m_axi_arlen(m_mem_arlen[3:0]), .m_axi_arvalid(m_mem_arvalid), .m_axi_arready(m_mem_arready),
        .m_axi_rdata(m_mem_rdata), .m_axi_rresp(m_mem_rresp), .m_axi_rvalid(m_mem_rvalid), .m_axi_rready(m_mem_rready),
        .m_axi_awaddr(m_mem_awaddr[31:0]), .m_axi_awlen(m_mem_awlen[3:0]), .m_axi_awvalid(m_mem_awvalid), .m_axi_awready(m_mem_awready),
        .m_axi_wdata(m_mem_wdata), .m_axi_wstrb(m_mem_wstrb), .m_axi_wlast(m_mem_wlast), .m_axi_wvalid(m_mem_wvalid),
        .m_axi_wready(m_mem_wready), .m_axi_bresp(m_mem_bresp), .m_axi_bvalid(m_mem_bvalid), .m_axi_bready(m_mem_bready));
    assign r_rresp[3:2] = 2'b00;
    assign r_bresp[3:2] = 2'b00;
    // bursts of up to 16 beats of 64 bits, at rising addresses, in normal memory that no cache of the PL knows about
    assign m_mem_araddr[39:32] = 8'd0;
    assign m_mem_awaddr[39:32] = 8'd0;
    assign m_mem_arlen[7:4]    = 4'd0;
    assign m_mem_awlen[7:4]    = 4'd0;
    assign m_mem_arsize        = 3'd3;
    assign m_mem_awsize        = 3'd3;
    assign m_mem_arburst       = 2'b01;
    assign m_mem_awburst       = 2'b01;
    assign m_mem_arcache       = 4'b0011;
    assign m_mem_awcache       = 4'b0011;
    assign m_mem_arprot        = 3'b000;
    assign m_mem_awprot        = 3'b000;

    accord_system #(
        .AW_BASE(AW_BASE), .AW_FRAME(AW_FRAME), .AW_EVIDENCE(AW_EVIDENCE), .AW_WITNESS(AW_WITNESS), .AW_OUT(AW_OUT), .AW_PAYLOAD(AW_PAYLOAD),
        .T_MAX(T_MAX), .T_GUARD(T_GUARD), .IMAGE_WORDS(IMAGE_WORDS), .FRAME_WORDS(FRAME_WORDS), .OUT_WORDS(OUT_WORDS),
        .TIMER_DEPTH(TIMER_DEPTH), .HIST_SHIFT(HIST_SHIFT)
    ) accelerator (
        .clk(clk), .rst_n(rst_n),
        .s_img_tdata(img_tdata), .s_img_tlast(img_tlast), .s_img_tvalid(img_tvalid), .s_img_tready(img_tready),
        .m_out_tdata(out_tdata), .m_out_tlast(out_tlast), .m_out_tvalid(out_tvalid), .m_out_tready(out_tready),
        .fault_in(1'b0),
        .s_axi_awaddr(r_awaddr), .s_axi_awvalid(r_awvalid[0]), .s_axi_awready(r_awready[0]), .s_axi_wdata(r_wdata), .s_axi_wstrb(r_wstrb),
        .s_axi_wvalid(r_awvalid[0]), .s_axi_wready(r_wready[0]), .s_axi_bresp(r_bresp[1:0]), .s_axi_bvalid(r_bvalid[0]), .s_axi_bready(r_bready),
        .s_axi_araddr(r_araddr), .s_axi_arvalid(r_arvalid[0]), .s_axi_arready(r_arready[0]), .s_axi_rdata(r_rdata[31:0]), .s_axi_rresp(r_rresp[1:0]),
        .s_axi_rvalid(r_rvalid[0]), .s_axi_rready(r_rready));
    assign moving = {out_tvalid & out_tready, img_tvalid & img_tready};
endmodule
