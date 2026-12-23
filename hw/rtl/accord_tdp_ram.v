// Payload buffer of the speculative layer (paper Fig. 1: "q8; guarded read port").
//
// A memory of 2**AW 32-bit words with two ports in one clock domain:
//
//   port A   the write port, held by the producer IP: 32-bit byte address, enable, four byte write enables
//            (the signals of an HLS bram interface). It also reads, because the interface has a data output.
//   port B   the read port, held by the checker IP: byte address and enable. It has no write enable and no
//            data input, so nothing can be written through it.
//
// A read takes one cycle. The memory maps to one block RAM.
`timescale 1ns / 1ps
module accord_tdp_ram #(
    parameter integer AW = 9        // 2**AW words
) (
    input  wire        clk,
    input  wire [31:0] a_addr,
    input  wire        a_en,
    input  wire [3:0]  a_we,
    input  wire [31:0] a_din,
    output reg  [31:0] a_dout,
    input  wire [31:0] b_addr,
    input  wire        b_en,
    output reg  [31:0] b_dout
);
    reg [31:0] mem [0:(1<<AW)-1];
    wire [AW-1:0] a_word = a_addr[AW+1:2];
    wire [AW-1:0] b_word = b_addr[AW+1:2];

`ifndef FORMAL                          // the proof does not rely on what the memory holds at the start
    integer k;
    initial begin
        a_dout = 32'd0;
        b_dout = 32'd0;
        for (k = 0; k < (1 << AW); k = k + 1) mem[k] = 32'd0;
    end
`endif

    always @(posedge clk) begin
        if (a_en) begin
            a_dout <= mem[a_word];
            if (a_we[0]) mem[a_word][7:0]   <= a_din[7:0];
            if (a_we[1]) mem[a_word][15:8]  <= a_din[15:8];
            if (a_we[2]) mem[a_word][23:16] <= a_din[23:16];
            if (a_we[3]) mem[a_word][31:24] <= a_din[31:24];
        end
    end

    always @(posedge clk) begin
        if (b_en) b_dout <= mem[b_word];
    end

`ifdef FORMAL
    // Proved by hw/formal/tdp_ram.sby: a word read through port B is the word last written through port A, or
    // what the memory held at the start if it was never written (one arbitrary address is followed), and port B
    // never changes the memory.
    reg f_past;
    initial f_past = 1'b0;
    always @(posedge clk) f_past <= 1'b1;

    (* anyconst *) reg [AW-1:0] f_addr;
    reg [31:0] f_data;
    initial assume (f_data == mem[f_addr]);
    always @(posedge clk)
        if (a_en && a_word == f_addr) begin
            if (a_we[0]) f_data[7:0]   <= a_din[7:0];
            if (a_we[1]) f_data[15:8]  <= a_din[15:8];
            if (a_we[2]) f_data[23:16] <= a_din[23:16];
            if (a_we[3]) f_data[31:24] <= a_din[31:24];
        end
    always @(*) assert (mem[f_addr] == f_data);
    always @(posedge clk)
        if (f_past && $past(b_en) && $past(b_word) == f_addr) assert (b_dout == $past(f_data));
    always @(posedge clk)
        if (f_past && !$past(a_en && a_word == f_addr && a_we != 4'd0)) assert ($stable(f_data) && mem[f_addr] == $past(mem[f_addr]));
`endif
endmodule
