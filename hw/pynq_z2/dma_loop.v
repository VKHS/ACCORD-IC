// The DMA and the bridge of accord_zynq.v with a loop in the place of the relation path: what a read channel brings goes back
// to memory through the write channel, packet by packet, with pauses. So a transfer copies memory, and a test can use any
// address and any length (tests/test_zynq.py). A register of the path (address 0x000) counts the packets.
`timescale 1ns / 1ps
module dma_loop (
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
    wire        r_rready, r_bready, unused_dma_wready;
    accord_gp_bridge #(.IDW(12)) bridge (
        .clk(clk), .rst_n(rst_n),
        .s_araddr(s_gp_araddr), .s_arlen(s_gp_arlen), .s_arburst(s_gp_arburst), .s_arid(s_gp_arid), .s_arvalid(s_gp_arvalid),
        .s_arready(s_gp_arready), .s_rdata(s_gp_rdata), .s_rresp(s_gp_rresp), .s_rlast(s_gp_rlast), .s_rid(s_gp_rid),
        .s_rvalid(s_gp_rvalid), .s_rready(s_gp_rready),
        .s_awaddr(s_gp_awaddr), .s_awlen(s_gp_awlen), .s_awburst(s_gp_awburst), .s_awid(s_gp_awid), .s_awvalid(s_gp_awvalid),
        .s_awready(s_gp_awready), .s_wdata(s_gp_wdata), .s_wstrb(s_gp_wstrb), .s_wvalid(s_gp_wvalid), .s_wready(s_gp_wready),
        .s_bresp(s_gp_bresp), .s_bid(s_gp_bid), .s_bvalid(s_gp_bvalid), .s_bready(s_gp_bready),
        .m_araddr(r_araddr), .m_arvalid(r_arvalid), .m_arready(r_arready), .m_rdata(r_rdata), .m_rresp(4'b0000),
        .m_rvalid(r_rvalid), .m_rready(r_rready), .m_awaddr(r_awaddr), .m_awvalid(r_awvalid), .m_awready(r_awready),
        .m_wdata(r_wdata), .m_wstrb(r_wstrb), .m_bresp(4'b0000), .m_bvalid(r_bvalid), .m_bready(r_bready));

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

    reg         open, frames;                             // a packet is on its way, and from which channel
    reg  [15:0] noise;
    reg  [31:0] packets;
    wire        source = open ? frames : ~base_tvalid;
    wire        gap    = noise[1:0] == 2'b00;
    assign out_tdata    = source ? frame_tdata : base_tdata;
    assign out_tlast    = source ? frame_tlast : base_tlast;
    assign out_tvalid   = held | ((source ? frame_tvalid : base_tvalid) & ~gap);
    assign base_tready  = ~source & out_tvalid & out_tready;
    assign frame_tready = source & out_tvalid & out_tready;
    reg         held;                                     // a word that is shown stays
    always @(posedge clk) begin
        noise <= !rst_n ? 16'hACE1 : {noise[14:0], noise[15] ^ noise[13] ^ noise[12] ^ noise[10]};
        held  <= rst_n & out_tvalid & ~out_tready;
        if (!rst_n) begin
            open    <= 1'b0;
            packets <= 32'd0;
        end else if (out_tvalid & out_tready) begin
            open    <= ~out_tlast;
            frames  <= source;
            packets <= packets + {31'd0, out_tlast};
        end else if (out_tvalid) begin
            open    <= 1'b1;
            frames  <= source;
        end
    end

    // the register, and anything else in the quarter of the path reads as zero
    reg read_waits, write_waits;
    always @(posedge clk) begin
        read_waits  <= rst_n & ((r_arvalid[0] & r_arready[0]) | (read_waits & ~r_rready));
        write_waits <= rst_n & ((r_awvalid[0] & r_awready[0]) | (write_waits & ~r_bready));
    end
    assign r_arready[0]  = ~read_waits;
    assign r_awready[0]  = ~write_waits;
    assign r_rvalid[0]   = read_waits;
    assign r_bvalid[0]   = write_waits;
    assign r_rdata[31:0] = packets;

    assign moving = {out_tvalid & out_tready, frame_tvalid & frame_tready, base_tvalid & base_tready};
endmodule
