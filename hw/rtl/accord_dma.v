// The DMA of the accelerator: images out of the memory of the PS (MM2S) and output packets into it (S2MM), on one 64-bit AXI4
// port, with the registers of the direct register mode of the AXI DMA:
//
//     0x00 / 0x30  control   [0] run   [2] reset: clears run and status when the channel is idle
//     0x04 / 0x34  status    [0] halted   [1] idle   [4] buffer full before TLAST (S2MM)   [5] SLVERR   [6] DECERR
//                            [12] a transfer is complete; writing 1 clears it
//     0x18 / 0x48  address   of the first word, a multiple of 4
//     0x28 / 0x58  length    in bytes, a multiple of 4; writing it starts a transfer when run is set and the channel idle.
//                            S2MM: once the transfer is complete, the bytes received
// Interrupts and scatter-gather are left out.
//
// The read channel asks only for what its queue can take, so no beat ever waits on the read port. Bursts have at most 16
// beats and stay inside a block of 128 bytes, which every AXI port of the PS takes without splitting.
`timescale 1ns / 1ps
module accord_dma #(
    parameter integer AW = 5                // each channel has a queue of 2**AW beats of 64 bits
) (
    input  wire        clk,
    input  wire        rst_n,
    // the streams of the accelerator
    output wire [31:0] m_img_tdata,
    output wire        m_img_tlast,
    output wire        m_img_tvalid,
    input  wire        m_img_tready,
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
    // memory, 64 bits
    output wire [31:0] m_axi_araddr,
    output wire [3:0]  m_axi_arlen,
    output wire        m_axi_arvalid,
    input  wire        m_axi_arready,
    input  wire [63:0] m_axi_rdata,
    input  wire [1:0]  m_axi_rresp,
    input  wire        m_axi_rvalid,
    output wire        m_axi_rready,
    output wire [31:0] m_axi_awaddr,
    output wire [3:0]  m_axi_awlen,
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
    localparam integer IMG = 0, OUT = 1;                                     // the channels, and their bits below

    // ---------------------------------------------------------------------------------------- registers
    wire wr = s_axi_awvalid & s_axi_wvalid & ~s_axi_bvalid;                  // one write and one read at a time
    wire rd = s_axi_arvalid & ~s_axi_rvalid;
    assign s_axi_awready = wr;
    assign s_axi_wready  = wr;
    assign s_axi_arready = rd;

    reg  [1:0]  run, complete, start;
    reg  [2:0]  err [0:1];                                                   // DECERR, SLVERR, cut
    reg  [29:0] address [0:1];
    reg  [21:0] length;
    wire [1:0]  busy, done;
    wire [1:0]  failed [0:1];
    wire        cut;
    wire [21:0] received;

    // the channel and the register a write or a read is for
    function [1:0] channel(input [8:0] a);
        channel = {a[8:4] >= 5'h03 && a[8:4] <= 5'h05, a[8:4] <= 5'h02};
    endfunction
    function [5:0] register(input [8:0] a);                                  // the offset within a channel
        register = a[7:4] >= 4'h3 ? a[5:0] - 6'h30 : a[5:0];
    endfunction
    wire [1:0] wch = channel(s_axi_awaddr) & {2{wr}};
    wire [5:0] wreg = register(s_axi_awaddr), rreg = register(s_axi_araddr);
    wire [1:0] rch = channel(s_axi_araddr);
    wire       rsel = rch[OUT];

    integer k, j;
    always @(posedge clk) begin
        if (!rst_n) begin
            run      <= 2'd0;
            complete <= 2'd0;
            start    <= 2'd0;
            for (k = 0; k < 2; k = k + 1) err[k] <= 3'd0;
        end else begin
            start <= 2'd0;
            for (k = 0; k < 2; k = k + 1) begin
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
        for (j = 0; j < 2; j = j + 1) if (wch[j] && wreg == 6'h18) address[j] <= s_axi_wdata[31:2];
        if (wr) length <= s_axi_wdata[23:2];
    end

    wire [1:0]  idle = ~busy & ~start & ~done;
    wire [2:0]  r_err = err[rsel];
    wire [29:0] r_address = address[rsel];
    reg  [31:0] value;
    always @(*) begin
        value = 32'd0;
        if (rch != 2'd0) case (rreg)
            6'h00:   value = {15'd0, 1'b1, 14'd0, 1'b1, run[rsel]};
            6'h04:   value = {19'd0, complete[rsel], 5'd0, r_err, 2'd0, idle[rsel], ~run[rsel]};
            6'h18:   value = {r_address, 2'b00};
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

    // ---------------------------------------------------------------------------------------- the read channel
    wire [28:0] img_beat;
    accord_dma_mm2s #(.AW(AW)) img (
        .clk(clk), .rst_n(rst_n), .start(start[IMG]), .address(address[IMG]), .length(length), .busy(busy[IMG]), .done(done[IMG]),
        .failed(failed[IMG]), .ask_valid(m_axi_arvalid), .ask_ready(m_axi_arready), .ask_beat(img_beat), .ask_len(m_axi_arlen),
        .beat_valid(m_axi_rvalid), .beat_data(m_axi_rdata), .beat_resp(m_axi_rresp),
        .m_tdata(m_img_tdata), .m_tlast(m_img_tlast), .m_tvalid(m_img_tvalid), .m_tready(m_img_tready));
    assign m_axi_araddr = {img_beat, 3'b000};
    assign m_axi_rready = 1'b1;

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
    assign m_axi_bready = 1'b1;
endmodule
