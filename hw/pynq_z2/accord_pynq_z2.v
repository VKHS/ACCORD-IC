// The relation path on a PYNQ-Z2 (Zynq-7020): the processor and the open programmable logic beside it.
//
// The only vendor primitives are the processor itself (PS7) and a clock buffer. The PS gives the clock (FCLK0), reaches the
// registers through M_AXI_GP0, and shares its DDR memory through S_AXI_HP3, the memory port whose pins enter the logic closest
// to those of M_AXI_GP0 (those of S_AXI_HP0 lie farthest away). Its own pins, to the DDR and to the peripherals, are set up by
// the boot loader of the board and do not appear here.
//
// The logic is reset once after configuration and whenever the PS pulls FCLK_RESET0.
//
// LEDs: LD0 beats as long as the clock runs; LD1 to LD3 light up while base packets go in, frame packets go in and output
// packets come out.
`timescale 1ns / 1ps
module accord_pynq_z2 (
    output wire [3:0] led
);
    wire [3:0] fclk, fclk_resetn;
    wire       clk;
    BUFG clock_buffer (.I(fclk[0]), .O(clk));

    reg  [7:0] settle = 8'd0;                    // zero after configuration
    reg  [1:0] released = 2'd0;
    always @(posedge clk) begin
        released <= {released[0], fclk_resetn[0]};
        if (!released[1])     settle <= 8'd0;
        else if (!settle[7])  settle <= settle + 8'd1;
    end
    wire rst_n = settle[7];

    wire [31:0] gp_araddr, gp_rdata, gp_awaddr, gp_wdata, hp_araddr, hp_awaddr;
    wire [63:0] hp_rdata, hp_wdata;
    wire [11:0] gp_arid, gp_rid, gp_awid, gp_bid;
    wire [7:0]  hp_wstrb;
    wire [5:0]  hp_rid, unused_hp_bid;
    wire [3:0]  gp_arlen, gp_awlen, gp_wstrb, hp_arlen, hp_awlen, hp_arqos;
    wire [1:0]  gp_arburst, gp_rresp, gp_awburst, gp_bresp, hp_arid, hp_rresp, hp_awid, hp_bresp;
    wire        gp_arvalid, gp_arready, gp_rlast, gp_rvalid, gp_rready, gp_awvalid, gp_awready, gp_wvalid, gp_wready, gp_bvalid, gp_bready;
    wire        hp_arvalid, hp_arready, hp_rvalid, hp_rready, hp_awvalid, hp_awready, hp_wlast, hp_wvalid, hp_wready, hp_bvalid, hp_bready;
    wire [2:0]  moving;

    PS7 ps (
        .FCLKCLK(fclk), .FCLKRESETN(fclk_resetn), .FCLKCLKTRIGN(4'd0),
        // registers
        .MAXIGP0ACLK(clk),
        .MAXIGP0ARADDR(gp_araddr), .MAXIGP0ARLEN(gp_arlen), .MAXIGP0ARBURST(gp_arburst), .MAXIGP0ARID(gp_arid),
        .MAXIGP0ARVALID(gp_arvalid), .MAXIGP0ARREADY(gp_arready),
        .MAXIGP0RDATA(gp_rdata), .MAXIGP0RRESP(gp_rresp), .MAXIGP0RLAST(gp_rlast), .MAXIGP0RID(gp_rid), .MAXIGP0RVALID(gp_rvalid),
        .MAXIGP0RREADY(gp_rready),
        .MAXIGP0AWADDR(gp_awaddr), .MAXIGP0AWLEN(gp_awlen), .MAXIGP0AWBURST(gp_awburst), .MAXIGP0AWID(gp_awid),
        .MAXIGP0AWVALID(gp_awvalid), .MAXIGP0AWREADY(gp_awready),
        .MAXIGP0WDATA(gp_wdata), .MAXIGP0WSTRB(gp_wstrb), .MAXIGP0WVALID(gp_wvalid), .MAXIGP0WREADY(gp_wready),
        .MAXIGP0BRESP(gp_bresp), .MAXIGP0BID(gp_bid), .MAXIGP0BVALID(gp_bvalid), .MAXIGP0BREADY(gp_bready),
        // packets: 8 bytes per beat, incrementing addresses, bufferable
        .SAXIHP3ACLK(clk),
        .SAXIHP3ARADDR(hp_araddr), .SAXIHP3ARLEN(hp_arlen), .SAXIHP3ARID({4'd0, hp_arid}), .SAXIHP3ARQOS(hp_arqos),
        .SAXIHP3ARSIZE(2'b11), .SAXIHP3ARBURST(2'b01), .SAXIHP3ARCACHE(4'b0011), .SAXIHP3ARLOCK(2'b00), .SAXIHP3ARPROT(3'b000),
        .SAXIHP3ARVALID(hp_arvalid), .SAXIHP3ARREADY(hp_arready),
        .SAXIHP3RDATA(hp_rdata), .SAXIHP3RRESP(hp_rresp), .SAXIHP3RID(hp_rid), .SAXIHP3RVALID(hp_rvalid), .SAXIHP3RREADY(hp_rready),
        .SAXIHP3AWADDR(hp_awaddr), .SAXIHP3AWLEN(hp_awlen), .SAXIHP3AWID({4'd0, hp_awid}), .SAXIHP3AWQOS(4'd0),
        .SAXIHP3AWSIZE(2'b11), .SAXIHP3AWBURST(2'b01), .SAXIHP3AWCACHE(4'b0011), .SAXIHP3AWLOCK(2'b00), .SAXIHP3AWPROT(3'b000),
        .SAXIHP3AWVALID(hp_awvalid), .SAXIHP3AWREADY(hp_awready),
        .SAXIHP3WDATA(hp_wdata), .SAXIHP3WSTRB(hp_wstrb), .SAXIHP3WLAST(hp_wlast), .SAXIHP3WID({4'd0, hp_awid}),
        .SAXIHP3WVALID(hp_wvalid), .SAXIHP3WREADY(hp_wready),
        .SAXIHP3BRESP(hp_bresp), .SAXIHP3BID(unused_hp_bid), .SAXIHP3BVALID(hp_bvalid), .SAXIHP3BREADY(hp_bready),
        .SAXIHP3RDISSUECAP1EN(1'b0), .SAXIHP3WRISSUECAP1EN(1'b0));

    accord_zynq logic_ (
        .clk(clk), .rst_n(rst_n),
        .s_gp_araddr(gp_araddr), .s_gp_arlen(gp_arlen), .s_gp_arburst(gp_arburst), .s_gp_arid(gp_arid), .s_gp_arvalid(gp_arvalid),
        .s_gp_arready(gp_arready), .s_gp_rdata(gp_rdata), .s_gp_rresp(gp_rresp), .s_gp_rlast(gp_rlast), .s_gp_rid(gp_rid),
        .s_gp_rvalid(gp_rvalid), .s_gp_rready(gp_rready),
        .s_gp_awaddr(gp_awaddr), .s_gp_awlen(gp_awlen), .s_gp_awburst(gp_awburst), .s_gp_awid(gp_awid), .s_gp_awvalid(gp_awvalid),
        .s_gp_awready(gp_awready), .s_gp_wdata(gp_wdata), .s_gp_wstrb(gp_wstrb), .s_gp_wvalid(gp_wvalid), .s_gp_wready(gp_wready),
        .s_gp_bresp(gp_bresp), .s_gp_bid(gp_bid), .s_gp_bvalid(gp_bvalid), .s_gp_bready(gp_bready),
        .m_hp_araddr(hp_araddr), .m_hp_arlen(hp_arlen), .m_hp_arid(hp_arid), .m_hp_arqos(hp_arqos), .m_hp_arvalid(hp_arvalid),
        .m_hp_arready(hp_arready), .m_hp_rdata(hp_rdata), .m_hp_rresp(hp_rresp), .m_hp_rid(hp_rid[1:0]), .m_hp_rvalid(hp_rvalid),
        .m_hp_rready(hp_rready), .m_hp_awaddr(hp_awaddr), .m_hp_awlen(hp_awlen), .m_hp_awid(hp_awid), .m_hp_awvalid(hp_awvalid),
        .m_hp_awready(hp_awready), .m_hp_wdata(hp_wdata), .m_hp_wstrb(hp_wstrb), .m_hp_wlast(hp_wlast), .m_hp_wvalid(hp_wvalid),
        .m_hp_wready(hp_wready), .m_hp_bresp(hp_bresp), .m_hp_bvalid(hp_bvalid), .m_hp_bready(hp_bready),
        .moving(moving));

    // a word that moves keeps its LED on for about a tenth of a second
    reg [25:0] beat = 26'd0;
    reg [2:0]  seen = 3'd0, lit = 3'd0;
    always @(posedge clk) begin
        beat <= beat + 26'd1;
        if (beat[21:0] == 22'd0) begin
            lit  <= seen;
            seen <= moving;
        end else seen <= seen | moving;
    end
    assign led = {lit, beat[25]};
endmodule
