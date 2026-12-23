// Self-checking testbench of accord_deadline_timer (Icarus Verilog: make -C hw/rtl test).
`timescale 1ns / 1ps
module tb_deadline_timer;
    localparam integer T_MAX = 40, BASE_WORDS = 3, OUT_WORDS = 4, DEPTH = 4;
    reg clk = 0, rst_n = 0;
    reg in_tvalid = 0, in_tready = 1;
    reg out_tvalid = 0, out_tready = 1;
    wire expired, overflow, retire_strobe;
    wire [31:0] elapsed, frames, retired;
    integer errors = 0, checks = 0;
    integer strobes = 0, last_age = 0;      // retirement strobes seen, and `elapsed` at the last one

    accord_deadline_timer #(.T_MAX(T_MAX), .BASE_WORDS(BASE_WORDS), .OUT_WORDS(OUT_WORDS), .DEPTH(DEPTH)) dut (
        .clk(clk), .rst_n(rst_n), .in_tvalid(in_tvalid), .in_tready(in_tready), .out_tvalid(out_tvalid),
        .out_tready(out_tready), .expired(expired), .elapsed(elapsed), .frames(frames), .retired(retired),
        .retire_strobe(retire_strobe), .overflow(overflow));

    always #1 clk = ~clk;
    always @(posedge clk) if (rst_n && retire_strobe) begin
        strobes  = strobes + 1;
        last_age = elapsed;
    end

    task check(input cond, input [8*56-1:0] what);
        begin
            checks = checks + 1;
            if (cond !== 1'b1) begin       // an unknown value is a failure too
                errors = errors + 1;
                $display("FAIL %0s (t=%0t frames=%0d elapsed=%0d expired=%0d overflow=%0d retired=%0d)", what, $time, frames, elapsed, expired, overflow, retired);
            end
        end
    endtask

    task base_packet;                    // BASE_WORDS beats in a row: one frame enters
        integer n;
        begin
            for (n = 0; n < BASE_WORDS; n = n + 1) begin @(negedge clk); in_tvalid = 1; end
            @(negedge clk); in_tvalid = 0;
        end
    endtask

    task out_packet;                     // OUT_WORDS beats in a row: the oldest frame retires
        integer n;
        begin
            for (n = 0; n < OUT_WORDS; n = n + 1) begin @(negedge clk); out_tvalid = 1; end
            @(negedge clk); out_tvalid = 0;
        end
    endtask

    task wait_cycles(input integer n);
        integer i;
        begin for (i = 0; i < n; i = i + 1) @(negedge clk); end
    endtask

    integer e0, r0, s0;
    initial begin
        wait_cycles(3); rst_n = 1; wait_cycles(1);
        check(frames == 0 && !expired && elapsed == 0 && retired == 0, "idle after reset");

        // one frame, retired in time
        base_packet;
        check(frames == 1 && !expired, "one frame in the system");
        check(elapsed == BASE_WORDS - 1, "the age starts at the header word of the packet");
        wait_cycles(10);
        check(elapsed >= 10 && elapsed <= 16 && !expired, "age counts cycles");
        begin : partial                  // all but the last word of the output packet: the frame is still there
            integer n;
            for (n = 0; n < OUT_WORDS - 1; n = n + 1) begin @(negedge clk); out_tvalid = 1; end
            @(negedge clk); out_tvalid = 0;
        end
        check(frames == 1 && retired == 0, "the frame stays until the last word of its output packet");
        @(negedge clk); out_tvalid = 1; @(negedge clk); out_tvalid = 0;
        check(frames == 0 && !expired && elapsed == 0, "retired: nothing left");
        check(retired == 1, "the retired count moves with the last word");
        check(strobes == 1 && last_age > 14 && last_age < T_MAX, "one strobe, with the frame's time in the system");

        // one frame that is not retired: expired exactly after T_MAX cycles
        base_packet;
        e0 = elapsed;
        wait_cycles(T_MAX - e0);
        check(elapsed == T_MAX && !expired, "at T_MAX the frame is still in time");
        wait_cycles(1);
        check(elapsed == T_MAX + 1 && expired, "one cycle later it has expired");
        out_packet;
        check(frames == 0 && !expired, "an expired frame retires and frees its counter");

        // three frames in the system have three ages; they retire oldest first
        base_packet; wait_cycles(12); base_packet; wait_cycles(12); base_packet;
        check(frames == 3 && elapsed >= 30 && !expired, "head of the queue is the oldest frame");
        wait_cycles(8);
        check(expired, "the oldest frame expires first");
        out_packet;
        check(frames == 2 && !expired && elapsed >= 20 && elapsed < T_MAX, "then the head is the second frame");
        out_packet; out_packet;
        check(frames == 0 && !expired, "all retired");
        check(retired == 5, "five frames have left the gate");

        // a stalled handshake is not a word: tvalid without tready counts nothing
        in_tready = 0; in_tvalid = 1; wait_cycles(6); in_tvalid = 0; in_tready = 1;
        check(frames == 0, "no frame enters while tready is low");
        base_packet;
        out_tready = 0; out_tvalid = 1; wait_cycles(9); out_tvalid = 0; out_tready = 1;
        check(frames == 1 && retired == 5, "no frame retires while the output is stalled");
        out_packet;
        check(frames == 0, "retired after the stall");

        // a burst: packets follow each other without a gap and are told apart by their word count
        begin : burst
            integer n;
            for (n = 0; n < 3 * BASE_WORDS; n = n + 1) begin @(negedge clk); in_tvalid = 1; end
            @(negedge clk); in_tvalid = 0;
        end
        check(frames == 3, "three packets in one burst are three frames");
        begin : burst_out
            integer n;
            for (n = 0; n < 3 * OUT_WORDS; n = n + 1) begin @(negedge clk); out_tvalid = 1; end
            @(negedge clk); out_tvalid = 0;
        end
        check(frames == 0 && !overflow && retired == 9, "three output packets in one burst retire them");

        // entering and retiring in the same cycle keeps the count
        base_packet;
        begin : both
            integer n;
            // align the last output word with the header word of the next base packet
            for (n = 0; n < OUT_WORDS - 1; n = n + 1) begin @(negedge clk); out_tvalid = 1; end
            @(negedge clk); in_tvalid = 1;            // last output word and a header word together
            @(negedge clk); out_tvalid = 0;
            for (n = 0; n < BASE_WORDS - 2; n = n + 1) @(negedge clk);
            @(negedge clk); in_tvalid = 0;
        end
        check(frames == 1 && !overflow && elapsed < 10, "one out, one in: the new frame is the head and young");
        out_packet;
        check(frames == 0, "empty again");

        // an output packet with no frame in the system frees no counter; it is still an output packet
        r0 = retired;
        s0 = strobes;
        check(s0 == retired, "one strobe per retired frame so far");
        out_packet;
        check(frames == 0 && !expired && !overflow, "a stray output packet is ignored");
        check(strobes == s0, "and gives no strobe");
        check(retired == r0 + 1, "the retired count follows every output packet");

        // more frames than counters: overflow latches and the gate is told to retire base logits only
        base_packet; base_packet; base_packet; base_packet;
        check(frames == DEPTH && !overflow, "the queue is full");
        base_packet;
        check(overflow && expired, "a frame with no counter: overflow, fail closed");
        r0 = retired;
        out_packet; out_packet; out_packet; out_packet;
        check(overflow && expired && frames == 0, "overflow stays until reset");
        out_packet;                      // the frame that got no counter retires as well
        check(retired == r0 + 5, "the frame without a counter is counted when it retires");
        rst_n = 0; wait_cycles(2); rst_n = 1; wait_cycles(1);
        check(!overflow && !expired && frames == 0 && retired == 0, "reset clears it");

        if (errors == 0) $display("PASS %0d checks", checks);
        else $display("FAILED %0d of %0d checks", errors, checks);
        $finish;
    end
endmodule
