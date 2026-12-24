// The accelerator of the paper's Fig. 1 in one module: the Stable Base Engine and the relation path. Images go in, one stream;
// visible logits come out, one stream; the PS moves both and reads counters.
//
//   s_img    image packets: header, then the pixels (accord_sbe_input.v)
//   m_out    output packets: header, flags, the visible logits z = z_B + c dz_G
//   s_axi    control, 1 KB: 0x000 the probe, 0x100 the producer IP, 0x200 the checker IP
//
// The base engine (accord_sbe) gives z_B to the Base FIFO of the shell, and the lattice with a copy of z_B to the tap in front
// of the producer. The tap listens and never holds the engine back. The trunk of a frame therefore runs while the engine
// still computes, and the relation path adds little to the time after which the base logits are there.
//
// The time of a frame begins with the header of its image: the deadline counts from there.
`timescale 1ns / 1ps
module accord_system #(
    parameter integer AW_BASE     = 6,       // the parameters of the shell (accord_pl_shell.v)
    parameter integer AW_FRAME    = 11,
    parameter integer AW_EVIDENCE = 11,
    parameter integer AW_WITNESS  = 8,
    parameter integer AW_OUT      = 6,
    parameter integer AW_PAYLOAD  = 9,
    parameter integer T_MAX       = 80000,
    parameter integer T_GUARD     = 2032,
    parameter integer IMAGE_WORDS = 769,     // words of an image packet
    parameter integer FRAME_WORDS = 523,
    parameter integer OUT_WORDS   = 12,
    parameter integer TIMER_DEPTH = 16,
    parameter integer HIST_SHIFT  = 12
) (
    (* X_INTERFACE_INFO = "xilinx.com:signal:clock:1.0 clk CLK" *)
    (* X_INTERFACE_PARAMETER = "ASSOCIATED_BUSIF s_img:m_out:s_axi, ASSOCIATED_RESET rst_n" *)
    input  wire        clk,
    (* X_INTERFACE_INFO = "xilinx.com:signal:reset:1.0 rst_n RST" *)
    (* X_INTERFACE_PARAMETER = "POLARITY ACTIVE_LOW" *)
    input  wire        rst_n,
    input  wire [31:0] s_img_tdata,
    input  wire        s_img_tlast,
    input  wire        s_img_tvalid,
    output wire        s_img_tready,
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
    wire [31:0] frame_tdata, base_tdata;
    wire        frame_tlast, frame_tvalid, frame_tready, base_tlast, base_tvalid, base_tready;
    wire        unused = &{1'b0, s_img_tlast, frame_tready};    // packets are counted; the tap is always ready

    accord_sbe base_engine (
        .clk(clk), .rst_n(rst_n), .s_img_tdata(s_img_tdata), .s_img_tvalid(s_img_tvalid), .s_img_tready(s_img_tready),
        .m_frame_tdata(frame_tdata), .m_frame_tlast(frame_tlast), .m_frame_tvalid(frame_tvalid),
        .m_base_tdata(base_tdata), .m_base_tlast(base_tlast), .m_base_tvalid(base_tvalid), .m_base_tready(base_tready));

    accord_path #(
        .AW_BASE(AW_BASE), .AW_FRAME(AW_FRAME), .AW_EVIDENCE(AW_EVIDENCE), .AW_WITNESS(AW_WITNESS), .AW_OUT(AW_OUT), .AW_PAYLOAD(AW_PAYLOAD),
        .T_MAX(T_MAX), .T_GUARD(T_GUARD), .ENTER_WORDS(IMAGE_WORDS), .FRAME_WORDS(FRAME_WORDS), .FRAME_DROP(1), .OUT_WORDS(OUT_WORDS),
        .TIMER_DEPTH(TIMER_DEPTH), .HIST_SHIFT(HIST_SHIFT)
    ) relation_path (
        .clk(clk), .rst_n(rst_n), .enter_tvalid(s_img_tvalid), .enter_tready(s_img_tready),
        .s_base_tdata(base_tdata), .s_base_tlast(base_tlast), .s_base_tvalid(base_tvalid), .s_base_tready(base_tready),
        .s_frame_tdata(frame_tdata), .s_frame_tlast(frame_tlast), .s_frame_tvalid(frame_tvalid), .s_frame_tready(frame_tready),
        .m_out_tdata(m_out_tdata), .m_out_tlast(m_out_tlast), .m_out_tvalid(m_out_tvalid), .m_out_tready(m_out_tready), .fault_in(fault_in),
        .s_axi_awaddr(s_axi_awaddr), .s_axi_awvalid(s_axi_awvalid), .s_axi_awready(s_axi_awready), .s_axi_wdata(s_axi_wdata),
        .s_axi_wstrb(s_axi_wstrb), .s_axi_wvalid(s_axi_wvalid), .s_axi_wready(s_axi_wready), .s_axi_bresp(s_axi_bresp),
        .s_axi_bvalid(s_axi_bvalid), .s_axi_bready(s_axi_bready), .s_axi_araddr(s_axi_araddr), .s_axi_arvalid(s_axi_arvalid),
        .s_axi_arready(s_axi_arready), .s_axi_rdata(s_axi_rdata), .s_axi_rresp(s_axi_rresp), .s_axi_rvalid(s_axi_rvalid),
        .s_axi_rready(s_axi_rready));
endmodule
