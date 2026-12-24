// The DMA of the relation path for a Zynq-7000: two read channels (base packets, frame packets) and one write channel
// (output packets) on one 64-bit AXI3 port, with the registers of the direct register mode of the AXI DMA.
//
// To the PS it looks like the two DMA cores of the block design in hw/pl, so accord/driver.py makes the same calls:
//   0x000  base packets out (MM2S), output packets in (S2MM)         0x100  frame packets out (MM2S)
//     0x00 / 0x30  control   [0] run   [2] reset: clears run and status when the channel is idle
//     0x04 / 0x34  status    [0] halted   [1] idle   [4] buffer full before TLAST (S2MM)   [5] SLVERR   [6] DECERR
//                            [12] a transfer is complete; writing 1 clears it
//     0x18 / 0x48  address   of the first word, a multiple of 4
//     0x28 / 0x58  length    in bytes, a multiple of 4; writing it starts a transfer when run is set and the channel idle.
//                            S2MM: once the transfer is complete, the bytes received
// Interrupts and scatter-gather are left out.
//
// The base packets go first. A read channel asks only for what its queue can take, so no beat ever waits on the read
// port, and frame packets the producer does not take never hold up a base packet: the base path stays free of the
// speculative layer up to the memory port.
//
// Identifiers on the port: 0 base packets, 1 frame packets, 2 output packets. Read data is told apart by it, in any order.
`timescale 1ns / 1ps
module accord_dma #(
    parameter integer AW = 5                // each channel has a queue of 2**AW beats of 64 bits
) (
    input  wire        clk,
    input  wire        rst_n,
    // the streams of the path
    output wire [31:0] m_base_tdata,
    output wire        m_base_tlast,
    output wire        m_base_tvalid,
    input  wire        m_base_tready,
    output wire [31:0] m_frame_tdata,
    output wire        m_frame_tlast,
    output wire        m_frame_tvalid,
    input  wire        m_frame_tready,
    input  wire [31:0] s_out_tdata,
    input  wire        s_out_tlast,
    input  wire        s_out_tvalid,
    output wire        s_out_tready,
    // registers, AXI4-Lite
    input  wire [8:0]  s_axi_awaddr,
    input  wire        s_axi_awvalid,
    output wire        s_axi_awready,
    input  wire [31:0] s_axi_wdata,
    input  wire        s_axi_wvalid,
    output wire        s_axi_wready,
    output reg         s_axi_bvalid,
    input  wire        s_axi_bready,
    input  wire [8:0]  s_axi_araddr,
    input  wire        s_axi_arvalid,
    output wire        s_axi_arready,
    output reg  [31:0] s_axi_rdata,
    output reg         s_axi_rvalid,
    input  wire        s_axi_rready,
    // memory, AXI3, 64 bits
    output reg  [31:0] m_axi_araddr,
    output reg  [3:0]  m_axi_arlen,
    output reg  [1:0]  m_axi_arid,
    output wire [3:0]  m_axi_arqos,
    output reg         m_axi_arvalid,
    input  wire        m_axi_arready,
    input  wire [63:0] m_axi_rdata,
    input  wire [1:0]  m_axi_rresp,
    input  wire [1:0]  m_axi_rid,
    input  wire        m_axi_rvalid,
    output wire        m_axi_rready,
    output wire [31:0] m_axi_awaddr,
    output wire [3:0]  m_axi_awlen,
    output wire [1:0]  m_axi_awid,
    output wire        m_axi_awvalid,
    input  wire        m_axi_awready,
    output wire [63:0] m_axi_wdata,
    output wire [7:0]  m_axi_wstrb,
    output wire        m_axi_wlast,
    output wire        m_axi_wvalid,
    input  wire        m_axi_wready,
    input  wire [1:0]  m_axi_bresp,
    input  wire        m_axi_bvalid,
    output wire        m_axi_bready
);
    localparam integer BASE = 0, FRAME = 1, OUT = 2;                         // the channels, and their bits below

    // ---------------------------------------------------------------------------------------- registers
    wire wr = s_axi_awvalid & s_axi_wvalid & ~s_axi_bvalid;                  // one write and one read at a time
    wire rd = s_axi_arvalid & ~s_axi_rvalid;
    assign s_axi_awready = wr;
    assign s_axi_wready  = wr;
    assign s_axi_arready = rd;

    reg  [2:0]  run, complete, start;
    reg  [2:0]  err [0:2];                                                   // DECERR, SLVERR, cut
    reg  [29:0] address [0:2];
    reg  [21:0] length;
    wire [2:0]  busy, done;
    wire [1:0]  failed [0:2];
    wire        cut;
    wire [21:0] received;

    // the channel and the register a write or a read is for
    function [2:0] channel(input [8:0] a);
        channel = {a[8] == 1'b0 && a[7:4] >= 4'h3 && a[7:4] <= 4'h5, a[8] == 1'b1 && a[7:4] <= 4'h2, a[8] == 1'b0 && a[7:4] <= 4'h2};
    endfunction
    function [5:0] register(input [8:0] a);                                  // the offset within a channel
        register = a[8] == 1'b0 && a[7:4] >= 4'h3 ? a[5:0] - 6'h30 : a[5:0];
    endfunction
    wire [2:0] wch = channel(s_axi_awaddr) & {3{wr}};
    wire [5:0] wreg = register(s_axi_awaddr), rreg = register(s_axi_araddr);
    wire [2:0] rch = channel(s_axi_araddr);
    wire [1:0] rsel = rch[OUT] ? 2'd2 : rch[FRAME] ? 2'd1 : 2'd0;

    integer k, j;
    always @(posedge clk) begin
        if (!rst_n) begin
            run      <= 3'd0;
            complete <= 3'd0;
            start    <= 3'd0;
            for (k = 0; k < 3; k = k + 1) err[k] <= 3'd0;
        end else begin
            start <= 3'd0;
            for (k = 0; k < 3; k = k + 1) begin
                if (wch[k] && wreg == 6'h00) begin
                    run[k] <= s_axi_wdata[0];
                    if (s_axi_wdata[2] && !busy[k]) begin
                        run[k]      <= 1'b0;
                        complete[k] <= 1'b0;
                        err[k]      <= 3'd0;
                    end
                end
                if (wch[k] && wreg == 6'h04 && s_axi_wdata[12]) complete[k] <= 1'b0;
                if (wch[k] && wreg == 6'h28 && run[k] && !busy[k] && !start[k] && s_axi_wdata[23:2] != 22'd0) start[k] <= 1'b1;
                if (done[k]) begin
                    complete[k] <= 1'b1;
                    err[k]      <= {failed[k] == 2'd3, failed[k] == 2'd2, k == OUT && cut};
                end
            end
        end
    end
    always @(posedge clk) begin
        for (j = 0; j < 3; j = j + 1) if (wch[j] && wreg == 6'h18) address[j] <= s_axi_wdata[31:2];
        if (wr) length <= s_axi_wdata[23:2];
    end

    wire [2:0]  idle = ~busy & ~start & ~done;
    reg  [31:0] value;
    always @(*) begin
        value = 32'd0;
        if (rch != 3'd0) case (rreg)
            6'h00:   value = {15'd0, 1'b1, 14'd0, 1'b1, run[rsel]};
            6'h04:   value = {19'd0, complete[rsel], 5'd0, err[rsel], 2'd0, idle[rsel], ~run[rsel]};
            6'h18:   value = {address[rsel], 2'b00};
            6'h28:   value = rch[OUT] ? {8'd0, received, 2'b00} : 32'd0;
            default: value = 32'd0;
        endcase
    end
    always @(posedge clk) begin
        if (!rst_n) begin
            s_axi_bvalid <= 1'b0;
            s_axi_rvalid <= 1'b0;
        end else begin
            if (wr)                s_axi_bvalid <= 1'b1;
            else if (s_axi_bready) s_axi_bvalid <= 1'b0;
            if (rd)                s_axi_rvalid <= 1'b1;
            else if (s_axi_rready) s_axi_rvalid <= 1'b0;
        end
        if (rd) s_axi_rdata <= value;
    end

    // ---------------------------------------------------------------------------------------- the read channels
    wire [1:0]  ask_valid, ask_ready;
    wire [28:0] ask_beat [0:1];
    wire [3:0]  ask_len  [0:1];
    accord_dma_mm2s #(.AW(AW)) base (
        .clk(clk), .rst_n(rst_n), .start(start[BASE]), .address(address[BASE]), .length(length), .busy(busy[BASE]), .done(done[BASE]),
        .failed(failed[BASE]), .ask_valid(ask_valid[0]), .ask_ready(ask_ready[0]), .ask_beat(ask_beat[0]), .ask_len(ask_len[0]),
        .beat_valid(m_axi_rvalid & ~m_axi_rid[0]), .beat_data(m_axi_rdata), .beat_resp(m_axi_rresp),
        .m_tdata(m_base_tdata), .m_tlast(m_base_tlast), .m_tvalid(m_base_tvalid), .m_tready(m_base_tready));
    accord_dma_mm2s #(.AW(AW)) frame (
        .clk(clk), .rst_n(rst_n), .start(start[FRAME]), .address(address[FRAME]), .length(length), .busy(busy[FRAME]), .done(done[FRAME]),
        .failed(failed[FRAME]), .ask_valid(ask_valid[1]), .ask_ready(ask_ready[1]), .ask_beat(ask_beat[1]), .ask_len(ask_len[1]),
        .beat_valid(m_axi_rvalid & m_axi_rid[0]), .beat_data(m_axi_rdata), .beat_resp(m_axi_rresp),
        .m_tdata(m_frame_tdata), .m_tlast(m_frame_tlast), .m_tvalid(m_frame_tvalid), .m_tready(m_frame_tready));

    // one request at a time on the port, the base channel first
    wire open = ~m_axi_arvalid | m_axi_arready;
    assign ask_ready    = {open & ~ask_valid[0], open};
    assign m_axi_rready = 1'b1;
    assign m_axi_arqos  = {4{~m_axi_arid[0]}};
    always @(posedge clk) begin
        if (!rst_n)    m_axi_arvalid <= 1'b0;
        else if (open) m_axi_arvalid <= |ask_valid;
        if (open) begin
            m_axi_araddr <= {ask_valid[0] ? ask_beat[0] : ask_beat[1], 3'b000};
            m_axi_arlen  <= ask_valid[0] ? ask_len[0] : ask_len[1];
            m_axi_arid   <= {1'b0, ~ask_valid[0]};
        end
    end

    // ---------------------------------------------------------------------------------------- the write channel
    wire [28:0] out_beat;
    accord_dma_s2mm #(.AW(AW)) out (
        .clk(clk), .rst_n(rst_n), .start(start[OUT]), .address(address[OUT]), .length(length), .busy(busy[OUT]), .done(done[OUT]),
        .received(received), .cut(cut), .failed(failed[OUT]),
        .s_tdata(s_out_tdata), .s_tlast(s_out_tlast), .s_tvalid(s_out_tvalid), .s_tready(s_out_tready),
        .ask_valid(m_axi_awvalid), .ask_ready(m_axi_awready), .ask_beat(out_beat), .ask_len(m_axi_awlen),
        .beat_data(m_axi_wdata), .beat_strb(m_axi_wstrb), .beat_last(m_axi_wlast), .beat_valid(m_axi_wvalid), .beat_ready(m_axi_wready),
        .answer_valid(m_axi_bvalid), .answer_resp(m_axi_bresp));
    assign m_axi_awaddr = {out_beat, 3'b000};
    assign m_axi_awid   = 2'd2;
    assign m_axi_bready = 1'b1;
endmodule
