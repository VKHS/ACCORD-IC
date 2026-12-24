// clamp((sum * mult + bias) >> SHIFT, LO, UP) in four cycles: one 27 x 18 multiplier with its adder.
`timescale 1ns / 1ps
module accord_sbe_requant #(
    parameter integer ACC   = 18,
    parameter integer MB    = 26,
    parameter integer BB    = 47,
    parameter integer SHIFT = 30,
    parameter integer BO    = 8,
    parameter integer LO    = -128,
    parameter integer UP    = 127
) (
    input  wire                  clk,
    input  wire                  rst_n,
    input  wire                  valid,
    input  wire signed [ACC-1:0] sum,
    input  wire        [MB-1:0]  mult,
    input  wire signed [BB-1:0]  bias,
    output reg         [BO-1:0]  out,
    output reg                   out_valid
);
    reg  signed [ACC-1:0]  a;
    reg  signed [MB:0]     m;
    reg  signed [BB-1:0]   b0, b1;
    reg  signed [ACC+MB:0] prod;
    reg  signed [47:0]     s;
    reg  [2:0]             v;
    wire signed [47:0]     level = s >>> SHIFT;
    wire signed [47:0]     lower = {{16{LO[31]}}, LO}, upper = {{16{UP[31]}}, UP};
    always @(posedge clk) begin
        a    <= sum;
        m    <= {1'b0, mult};
        b0   <= bias;
        prod <= a * m;
        b1   <= b0;
        s    <= {{(47-ACC-MB){prod[ACC+MB]}}, prod} + {{(48-BB){b1[BB-1]}}, b1};
        out  <= level < lower ? LO[BO-1:0] : level > upper ? UP[BO-1:0] : level[BO-1:0];
        if (!rst_n) begin
            v         <= 3'd0;
            out_valid <= 1'b0;
        end else begin
            v         <= {v[1:0], valid};
            out_valid <= v[2];
        end
    end
endmodule
