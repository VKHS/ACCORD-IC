// Two marks for an instrument outside the chip. The energy of a frame is measured on the supply rails: an instrument samples voltage and current and, in the
// same time base, these two lines. They say which part of its trace belongs to a frame (hw/measure/README.md).
//
//   busy    high while a frame is in the accelerator: from the first word of its image until the last word of its result has left.
//           The power is integrated where it is high, the idle power is taken where it is low
//   frame   changes its level with every result that has left, so that one frame lies between two edges
//
// The block listens to the two streams of accord_ultra96 (`moving`) and gives nothing back to the design. Both lines come out of a register, one cycle behind
// what they mark, and carry no glitch. hw/ultra96/overlay.tcl puts it beside the accelerator when ACCORD_MARKER is set.
`timescale 1ns / 1ps
module accord_marker #(
    parameter integer IMAGE_WORDS = 769,     // words of an image packet with its header
    parameter integer OUT_WORDS   = 12,      // words of an output packet
    parameter integer COUNT_BITS  = 5        // of the number of frames in the accelerator; its deadline timer holds 16
) (
    input  wire       clk,
    input  wire       rst_n,
    input  wire [1:0] moving,                // a word moves: [0] on the image stream, [1] on the output stream
    output reg        busy,
    output reg        frame
);
    localparam integer IW = $clog2(IMAGE_WORDS), OW = $clog2(OUT_WORDS);
    reg  [IW-1:0]         image_word;        // the place of the next word in its packet
    reg  [OW-1:0]         out_word;
    reg  [COUNT_BITS-1:0] held;              // frames whose image has begun and whose result has not left

    wire enters = moving[0] & image_word == {IW{1'b0}};
    wire leaves = moving[1] & {{(32-OW){1'b0}}, out_word} == OUT_WORDS - 1;
    wire [COUNT_BITS-1:0] then = held + {{(COUNT_BITS-1){1'b0}}, enters} - {{(COUNT_BITS-1){1'b0}}, leaves};

    always @(posedge clk)
        if (!rst_n) begin
            image_word <= {IW{1'b0}};
            out_word   <= {OW{1'b0}};
            held       <= {COUNT_BITS{1'b0}};
            busy       <= 1'b0;
            frame      <= 1'b0;
        end else begin
            if (moving[0]) image_word <= {{(32-IW){1'b0}}, image_word} == IMAGE_WORDS - 1 ? {IW{1'b0}} : image_word + 1'b1;
            if (moving[1]) out_word   <= leaves ? {OW{1'b0}} : out_word + 1'b1;
            held   <= then;
            busy   <= then != {COUNT_BITS{1'b0}};
            if (leaves) frame <= ~frame;
        end

`ifdef FORMAL
    // Words and frames are counted here a second time, and one arbitrary frame is followed: it is in the accelerator from the first word of its image to
    // the last word of its result. The surroundings keep two rules: a word of a result belongs to a frame that is inside, and there are never more
    // frames inside than the counter holds.
    (* anyconst *) reg [7:0] some;
    reg [31:0] image_at = 32'd0, out_at = 32'd0;               // the place of the next word in its packet
    reg [7:0]  entered = 8'd0, left = 8'd0;                    // images that have begun, results that have left
    reg        here = 1'b0, past = 1'b0;
    wire       begins = moving[0] && image_at == 0;
    wire       ends   = moving[1] && out_at == OUT_WORDS - 1;
    always @(posedge clk) begin
        past <= 1'b1;
        if (!past) assume (!rst_n);
        assume (!moving[1] || entered != left);
        assume (!begins || entered - left != {{(8-COUNT_BITS){1'b0}}, {COUNT_BITS{1'b1}}});
        if (!rst_n) begin
            image_at <= 0; out_at <= 0; entered <= 8'd0; left <= 8'd0; here <= 1'b0;
        end else begin
            if (moving[0]) image_at <= image_at == IMAGE_WORDS - 1 ? 0 : image_at + 1;
            if (moving[1]) out_at   <= ends ? 0 : out_at + 1;
            if (begins) entered <= entered + 1'b1;
            if (ends)   left    <= left + 1'b1;
            if (begins && entered == some)  here <= 1'b1;
            else if (ends && left == some)  here <= 1'b0;
        end
        if (past && $past(rst_n)) begin
            assert (!here || busy);                                                               // a frame inside is marked
            assert (busy == (entered != left));                                                   // and nothing else is
            assert (frame == left[0]);                                                            // an edge for every result, and no other
            assert (here == ((some - left) < entered - left));
            assert ({{(8-COUNT_BITS){1'b0}}, held} == entered - left);
            assert ({{(32-IW){1'b0}}, image_word} == image_at && image_at < IMAGE_WORDS);
            assert ({{(32-OW){1'b0}}, out_word} == out_at && out_at < OUT_WORDS);
            if ($past(past) && $past(rst_n, 2) && $past(moving) == 2'b00)
                assert (busy == $past(busy) && frame == $past(frame));                            // without a word nothing changes
        end
        cover (past && rst_n && held == 2);                                                       // the next image comes before the result of the last
        cover (past && rst_n && $past(busy) && !busy && left == 2);
        cover (past && rst_n && !$past(busy) && busy && left == 1);
    end
`endif
endmodule
