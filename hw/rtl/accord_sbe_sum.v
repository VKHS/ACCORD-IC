// The sum of N signed values of W bits: a tree of additions with a register after every second level.
`timescale 1ns / 1ps
module accord_sbe_sum #(
    parameter integer N = 16,
    parameter integer W = 10
) (
    input  wire                             clk,
    input  wire        [N*W-1:0]            x,
    output wire signed [W+$clog2(N)-1:0]    y
);
    localparam integer L = $clog2(N);
    localparam integer T = W + L;                               // every node is as wide as the result; synthesis trims it
    genvar i, l;
    generate
        for (l = L; l >= 0; l = l - 1) begin : level             // level l has 2**l nodes: L holds the values, 0 the sum
            wire [(T<<l)-1:0] node;
            for (i = 0; i < (1 << l); i = i + 1) begin : at
                if (l == L) begin : leaf
                    if (i < N) begin : used
                        assign node[i*T +: T] = {{L{x[i*W+W-1]}}, x[i*W +: W]};
                    end else begin : none
                        assign node[i*T +: T] = {T{1'b0}};
                    end
                end else if ((L - l) % 2 == 0 || l == 0) begin : held
                    reg [T-1:0] s;
                    always @(posedge clk) s <= level[l+1].node[2*i*T +: T] + level[l+1].node[(2*i+1)*T +: T];
                    assign node[i*T +: T] = s;
                end else begin : through
                    assign node[i*T +: T] = level[l+1].node[2*i*T +: T] + level[l+1].node[(2*i+1)*T +: T];
                end
            end
        end
    endgenerate
    assign y = level[0].node;
endmodule
