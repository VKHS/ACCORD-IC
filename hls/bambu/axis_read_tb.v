// Sends 40 words with pauses to the module of axis_read.cpp and compares the words taken at the pins with its count.
`timescale 1ns / 1ps
module axis_read_tb;
    reg clk = 1'b0, rst_n = 1'b0, valid = 1'b0;
    reg [32:0] data = 33'd0;
    wire ready, done, idle;
    wire [31:0] taken;
    integer sent = 0, wait_for = 0, cycle = 0;
    always #2.5 clk = ~clk;
    axis_read dut (.clock(clk), .reset(rst_n), .start_port(rst_n), .s_TDATA(data), .s_TVALID(valid), .s_TREADY(ready),
                   .done_port(done), .idle_port(idle), .taken(taken));
    always @(posedge clk) begin
        cycle <= cycle + 1;
        if (cycle == 5) rst_n <= 1'b1;
        if (valid && ready) begin
            sent <= sent + 1;
            valid <= 1'b0;
            wait_for <= (sent * 7) % 5;                 // pauses of 0 to 4 cycles
        end else if (!valid && rst_n && sent < 40) begin
            if (wait_for == 0) begin valid <= 1'b1; data <= sent + 1; end
            else wait_for <= wait_for - 1;
        end
        if (cycle == 2000) begin
            $display("%0d words taken at the pins, %0d counted", sent, taken);
            $finish;
        end
    end
endmodule
