// One read channel of the DMA: words from memory onto a stream (memory-mapped to stream).
//
// A transfer is a number of 32-bit words from a word address. The channel reads 64-bit beats, in bursts that begin at
// the first word and from then on at multiples of 128 bytes: a burst has at most 16 beats and never crosses a 4 KB
// boundary, as AXI3 asks. The first and the last beat may hold a word that does not belong to the transfer; it is
// dropped. TLAST is up with the last word.
//
// The channel asks only for what its queue can take, so a beat that comes back is always taken. Read data therefore never
// waits in the memory port, and a stream that stands still holds up nobody else on the port.
//
// An error answer ends the transfer: what is still on its way is taken and dropped, and `failed` says what it was.
`timescale 1ns / 1ps
module accord_dma_mm2s #(
    parameter integer AW = 5                // the queue has 2**AW beats (at least 16)
) (
    input  wire        clk,
    input  wire        rst_n,
    // a transfer
    input  wire        start,               // taken when the channel is not busy
    input  wire [29:0] address,             // of the first word, in words
    input  wire [21:0] length,              // in words, at least 1
    output wire        busy,
    output reg         done,                // one cycle at the end of a transfer
    output reg  [1:0]  failed,              // with done: 0, or the error the memory answered with (2 SLVERR, 3 DECERR)
    // read requests, and the beats that answer them
    output reg         ask_valid,
    input  wire        ask_ready,
    output wire [28:0] ask_beat,            // address of the first beat, in units of 8 bytes
    output wire [3:0]  ask_len,             // beats of the burst, less one
    input  wire        beat_valid,
    input  wire [63:0] beat_data,
    input  wire [1:0]  beat_resp,
    // the stream
    output wire [31:0] m_tdata,
    output wire        m_tlast,
    output wire        m_tvalid,
    input  wire        m_tready
);
    localparam [AW:0] QUEUE = 1 << AW;

    reg         active, sized, bad;
    reg  [28:0] beat;                       // the next beat to ask for
    reg  [21:0] beats;                      // beats still to ask for
    reg  [4:0]  size;                       // beats of the next burst
    reg  [AW:0] room;                       // places of the queue that no beat has been asked for
    reg  [21:0] words;                      // words still to give out
    reg         upper;                      // the next word is the upper half of its beat
    wire        begins = start & ~active;
    wire [22:0] span   = {1'b0, length} + {22'd0, address[0]} + 23'd1;       // twice the number of beats, rounded up
    wire [4:0]  edge_  = 5'd16 - {1'b0, beat[3:0]};                          // beats up to the next multiple of 128 bytes
    wire        asked  = ask_valid & ask_ready;

    wire [63:0] q_data;
    wire        q_valid, q_ready, q_unused_last, q_unused_ready;
    wire [AW+1:0] q_unused_level;
    accord_axis_fifo #(.AW(AW), .DW(64)) queue (
        .clk(clk), .rst_n(rst_n),
        .s_axis_tdata(beat_data), .s_axis_tlast(1'b0), .s_axis_tvalid(beat_valid), .s_axis_tready(q_unused_ready),
        .m_axis_tdata(q_data), .m_axis_tlast(q_unused_last), .m_axis_tvalid(q_valid), .m_axis_tready(q_ready),
        .occupancy(q_unused_level));

    assign busy     = active;
    assign ask_beat = beat;
    assign ask_len  = size[3:0] - 4'd1;
    assign m_tvalid = q_valid & active & ~bad;
    assign m_tdata  = upper ? q_data[63:32] : q_data[31:0];
    assign m_tlast  = words == 22'd1;
    wire   given    = m_tvalid & m_tready;
    assign q_ready  = bad | (given & (upper | m_tlast));
    wire   freed    = q_valid & q_ready;
    // everything asked for has come and gone, and nothing more will be asked for
    wire   over     = active & (bad ? (~ask_valid & room == QUEUE) : (given & m_tlast));

    always @(posedge clk) begin
        if (!rst_n) begin
            active    <= 1'b0;
            sized     <= 1'b0;
            bad       <= 1'b0;
            ask_valid <= 1'b0;
            done      <= 1'b0;
            failed    <= 2'd0;
            room      <= QUEUE;
            beats     <= 22'd0;
        end else begin
            done <= over;
            if (over) begin
                active <= 1'b0;
                bad    <= 1'b0;
                beats  <= 22'd0;
            end
            if (begins) begin
                active <= 1'b1;
                failed <= 2'd0;
                beats  <= span[22:1];
            end
            if (active & beat_valid & beat_resp[1]) begin
                bad    <= 1'b1;
                failed <= beat_resp;
            end
            // a burst: its size is worked out in one cycle, it is asked for once the queue has room for the largest
            if (active & ~bad & ~sized & beats != 22'd0) sized <= 1'b1;
            if (sized & ~ask_valid & room[AW:4] != 0)    ask_valid <= ~bad;
            if (bad & ~ask_valid)                        sized <= 1'b0;
            if (asked) begin
                ask_valid <= 1'b0;
                sized     <= 1'b0;
                beats     <= beats - {17'd0, size};
            end
            room <= room - (asked ? {{(AW-4){1'b0}}, size} : {(AW+1){1'b0}}) + {{AW{1'b0}}, freed};
        end
    end
    always @(posedge clk) begin
        if (begins)                  beat <= address[29:1];
        else if (asked)              beat <= beat + {24'd0, size};
        if (~sized)                  size <= beats < {17'd0, edge_} ? beats[4:0] : edge_;
        if (begins)                  words <= length;
        else if (given)              words <= words - 22'd1;
        if (begins)                  upper <= address[0];
        else if (given)              upper <= ~upper;
    end

`ifdef FORMAL
    // The memory answers every beat that was asked for, some time, in order, and nothing else; the stream takes a word when
    // it likes. Sizes are small so that whole transfers fit into the proof's depth; the bounds hold for any length.
    reg f_past = 1'b0;
    always @(posedge clk) f_past <= 1'b1;
    initial assume (!rst_n);
    reg [AW:0] f_owed;                                      // beats asked for and not yet answered
    always @(posedge clk) f_owed <= !rst_n ? 0 : f_owed + (asked ? {{(AW-4){1'b0}}, size} : 0) - {{AW{1'b0}}, beat_valid};
    always @(*) if (f_owed == 0) assume (!beat_valid);
    always @(*) if (start) assume (length != 0);
    wire [AW+1:0] f_level = q_unused_level;
    always @(posedge clk) if (f_past && rst_n) begin
        // the queue takes every beat that comes
        assert (room <= QUEUE && f_owed <= QUEUE && f_level <= QUEUE);
        assert ({3'd0, room} + f_owed + f_level == QUEUE);
        if (beat_valid) assert (q_unused_ready);
        // a request stays as it is until it is taken; a burst has 1 to 16 beats and stays inside its 128 bytes
        if ($past(rst_n) && $past(ask_valid && !ask_ready)) assert (ask_valid && $stable(ask_beat) && $stable(ask_len));
        if (ask_valid) assert (sized);
        if (sized) assert (active && size >= 1 && size <= 16 && {1'b0, beat[3:0]} + size <= 5'd16 && {17'd0, size} <= beats);
        if (ask_valid) assert (room >= 16);
        // nothing is asked for, on its way or in the queue outside a transfer
        if (!active) assert (!sized && !ask_valid && !bad && room == QUEUE && !m_tvalid && beats == 0);
        // exactly the beats that hold the words of the transfer are read: no word is missing, none is left over
        if (active && !bad) begin
            assert (words != 0);
            assert ({3'd0, beats} + f_owed + f_level == ({3'd0, words} + upper + 25'd1) >> 1);
        end
        // the stream keeps a word until it is taken, unless the transfer has failed
        if ($past(rst_n) && $past(m_tvalid && !m_tready) && !bad) assert (m_tvalid && $stable(m_tdata) && $stable(m_tlast));
        cover (done && failed == 0 && $past(words) == 1);
        cover (done && failed == 2'd2);
        cover (given && upper && !m_tlast);
    end
`endif
endmodule
