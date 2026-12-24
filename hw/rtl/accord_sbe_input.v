// The front of the base engine: an image packet (header, then the pixels row by row, red, green, blue, four bytes per word)
// becomes a stream of pixels. A pixel p goes on as p - 128, which is its top bit flipped. The header waits in a queue
// beside the engine until the frame's results are written.
//
// Packets have a fixed length and are counted, like all packets that come from the PS.
`timescale 1ns / 1ps
module accord_sbe_input #(
    parameter integer WORDS = 768           // words of pixels; a multiple of 3
) (
    input  wire        clk,
    input  wire        rst_n,
    input  wire [31:0] s_tdata,
    input  wire        s_tvalid,
    output wire        s_tready,
    output wire [31:0] head,                // the header, given out when it comes
    output wire        head_valid,
    input  wire        head_ready,
    output wire [23:0] m_data,              // three signed bytes, red lowest
    output wire        m_valid,
    input  wire        m_ready
);
    localparam integer CW = $clog2(WORDS + 1);
    reg  [CW-1:0] left;                     // words of the packet still to come; 0: a header is next
    reg  [1:0]    part;                     // pixels given out since the last whole group of three words, modulo 4
    reg  [23:0]   rest;                     // bytes that have come and not gone: part of them, lowest first
    wire          heading = left == {CW{1'b0}} & part == 2'd0;
    wire          whole   = part == 2'd3;   // three bytes are left over: a pixel without a new word
    wire [23:0]   bytes   = part == 2'd0 ? s_tdata[23:0] : part == 2'd1 ? {s_tdata[15:0], rest[7:0]} : part == 2'd2 ? {s_tdata[7:0], rest[15:0]} : rest;
    assign head       = s_tdata;
    assign head_valid = heading & s_tvalid;
    assign m_valid    = ~heading & (whole | s_tvalid);
    assign m_data     = bytes ^ 24'h808080;
    assign s_tready   = heading ? head_ready : (~whole & m_ready);
    wire          take  = s_tvalid & s_tready;
    wire          given = m_valid & m_ready;
    always @(posedge clk) begin
        if (!rst_n) begin
            left <= {CW{1'b0}};
            part <= 2'd0;
        end else begin
            if (take)  left <= heading ? WORDS[CW-1:0] : left - 1'b1;
            if (given) part <= part + 2'd1;
        end
        if (take) rest <= part == 2'd0 ? {16'd0, s_tdata[31:24]} : part == 2'd1 ? {8'd0, s_tdata[31:16]} : s_tdata[31:8];
    end
endmodule
