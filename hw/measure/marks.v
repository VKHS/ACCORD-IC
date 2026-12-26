// The marks beside the simulated overlay, where hw/ultra96/overlay.tcl puts them on the board, and a list of their edges: the cycle, `busy`, `frame`.
// hw/measure/rehearse.py builds the simulation with this file. It listens to the design and drives nothing in it.
`timescale 1ns / 1ps
module marks_beside #(parameter integer IMAGE_WORDS = 769, OUT_WORDS = 12) (input wire clk, input wire rst_n, input wire [1:0] moving);
    wire       busy, frame;
    reg [1:0]  was = 2'b00;
    reg [63:0] n   = 64'd0;
    reg        on  = 1'b0;                       // the reset has been: before it a simulated register holds anything
    integer    list;
    accord_marker #(.IMAGE_WORDS(IMAGE_WORDS), .OUT_WORDS(OUT_WORDS)) marker (.clk(clk), .rst_n(rst_n), .moving(moving), .busy(busy), .frame(frame));
    initial list = $fopen("marks.txt", "w");
    always @(posedge clk) begin
        n   <= n + 64'd1;
        on  <= on | ~rst_n;
        was <= on ? {frame, busy} : 2'b00;
        if (on & {frame, busy} != was) begin
            $fwrite(list, "%0d %b %b\n", n, busy, frame);
            $fflush(list);
        end
    end
    final $fclose(list);
endmodule
bind accord_ultra96 marks_beside #(.IMAGE_WORDS(IMAGE_WORDS), .OUT_WORDS(OUT_WORDS)) marks (.clk(clk), .rst_n(rst_n), .moving(moving));
