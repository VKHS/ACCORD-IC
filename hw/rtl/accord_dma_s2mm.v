// The write channel of the DMA: words of a stream into memory (stream to memory-mapped).
//
// A transfer has a word address and the size of a buffer in words. It ends with the word that carries TLAST, or when the
// buffer is full; `received` then says how many words have come, and `cut` that the buffer was full before TLAST. The
// memory is written in 64-bit beats with byte enables, in bursts of at most 16 beats that never leave a block of 128 bytes
// (so none crosses a 4 KB boundary, as AXI3 asks).
//
// A burst is announced when all its beats are in the queue. The write channel of the memory port is therefore never held
// up by the stream.
`timescale 1ns / 1ps
module accord_dma_s2mm #(
    parameter integer AW = 5                // the queue has 2**AW beats (at least 16)
) (
    input  wire        clk,
    input  wire        rst_n,
    // a transfer
    input  wire        start,               // taken when the channel is not busy
    input  wire [29:0] address,             // of the first word, in words
    input  wire [21:0] length,              // words the buffer holds, at least 1
    output wire        busy,
    output reg         done,                // one cycle at the end of a transfer
    output reg  [21:0] received,            // words of the transfer so far
    output reg         cut,                 // with done: the buffer was full before the stream said TLAST
    output reg  [1:0]  failed,              // with done: 0, or the error the memory answered with (2 SLVERR, 3 DECERR)
    // the stream
    input  wire [31:0] s_tdata,
    input  wire        s_tlast,
    input  wire        s_tvalid,
    output wire        s_tready,
    // one write burst at a time: its address, its beats, its answer
    output wire        ask_valid,
    input  wire        ask_ready,
    output wire [28:0] ask_beat,            // address of the first beat, in units of 8 bytes
    output wire [3:0]  ask_len,             // beats of the burst, less one
    output wire [63:0] beat_data,
    output wire [7:0]  beat_strb,
    output wire        beat_last,
    output wire        beat_valid,
    input  wire        beat_ready,
    input  wire        answer_valid,
    input  wire [1:0]  answer_resp
);
    localparam [1:0] WAIT = 2'd0, ASK = 2'd1, BEATS = 2'd2, ANSWER = 2'd3;

    reg         active, closing;            // closing: the last word of the transfer has come
    reg         upper;                      // the next word is the upper half of its beat
    reg  [31:0] low;                        // the lower half, waiting for the upper
    reg         low_there;
    reg  [21:0] left;                       // words the buffer still takes
    wire        begins = start & ~active;

    // ---------------------------------------------------------------------------------------- words to beats
    wire        q_ready, q_valid, q_unused_last;
    wire [65:0] q_word;
    wire [AW+1:0] q_unused_level;
    assign s_tready  = active & ~closing & q_ready;
    wire   taken     = s_tvalid & s_tready;
    wire   last_word = s_tlast | left == 22'd1;
    wire   push      = taken & (upper | last_word);
    accord_axis_fifo #(.AW(AW), .DW(66)) queue (
        .clk(clk), .rst_n(rst_n),
        .s_axis_tdata(upper ? {1'b1, low_there, s_tdata, low} : {2'b01, 32'd0, s_tdata}), .s_axis_tlast(1'b0), .s_axis_tvalid(push),
        .s_axis_tready(q_ready),
        .m_axis_tdata(q_word), .m_axis_tlast(q_unused_last), .m_axis_tvalid(q_valid), .m_axis_tready(beat_valid & beat_ready),
        .occupancy(q_unused_level));

    // ---------------------------------------------------------------------------------------- beats to bursts
    reg  [1:0]  state;
    reg  [28:0] beat;                       // where the next burst begins
    reg  [4:0]  size;                       // beats of the burst
    reg  [4:0]  togo;                       // beats of the burst still to give out
    reg  [AW+1:0] have;                     // beats that have come and belong to no burst yet
    wire [4:0]  edge_ = 5'd16 - {1'b0, beat[3:0]};
    wire        whole = have >= {{(AW-3){1'b0}}, edge_};
    wire        some  = have != {(AW+2){1'b0}};
    wire        go    = state == WAIT & active & (whole | (closing & some));
    wire [4:0]  next  = whole ? edge_ : have[4:0];
    wire        over  = state == WAIT & active & closing & ~some;
    assign busy       = active;
    assign ask_valid  = state == ASK;
    assign ask_beat   = beat;
    assign ask_len    = size[3:0] - 4'd1;
    assign beat_valid = state == BEATS & q_valid;
    assign beat_data  = q_word[63:0];
    assign beat_strb  = {{4{q_word[65]}}, {4{q_word[64]}}};
    assign beat_last  = togo == 5'd1;

    always @(posedge clk) begin
        if (!rst_n) begin
            active    <= 1'b0;
            closing   <= 1'b0;
            state     <= WAIT;
            have      <= {(AW+2){1'b0}};
            done      <= 1'b0;
            cut       <= 1'b0;
            failed    <= 2'd0;
            received  <= 22'd0;
            low_there <= 1'b0;
        end else begin
            done <= over;
            if (over) begin
                active  <= 1'b0;
                closing <= 1'b0;
            end
            if (begins) begin
                active    <= 1'b1;
                cut       <= 1'b0;
                failed    <= 2'd0;
                received  <= 22'd0;
                low_there <= 1'b0;
            end
            if (taken) begin
                received  <= received + 22'd1;
                low_there <= ~upper & ~last_word;
                if (last_word) begin
                    closing <= 1'b1;
                    cut     <= ~s_tlast;
                end
            end
            have <= have + {{(AW+1){1'b0}}, push} - (go ? {{(AW-3){1'b0}}, next} : {(AW+2){1'b0}});
            case (state)
                WAIT:   if (go) state <= ASK;
                ASK:    if (ask_ready) state <= BEATS;
                BEATS:  if (beat_valid & beat_ready & beat_last) state <= ANSWER;
                ANSWER: if (answer_valid) begin
                    state <= WAIT;
                    if (answer_resp[1]) failed <= answer_resp;
                end
            endcase
        end
    end
    always @(posedge clk) begin
        if (begins)                              left <= length;
        else if (taken)                          left <= left - 22'd1;
        if (begins)                              upper <= address[0];
        else if (taken)                          upper <= ~upper;
        if (taken & ~upper)                      low <= s_tdata;
        if (begins)                              beat <= address[29:1];
        else if (state == ANSWER & answer_valid) beat <= beat + {24'd0, size};
        if (go)                                  size <= next;
        if (go)                                  togo <= next;
        else if (beat_valid & beat_ready)        togo <= togo - 5'd1;
    end

`ifdef FORMAL
    // The stream keeps a word until it is taken; the memory takes and answers when it likes, one answer per burst.
    reg f_past = 1'b0;
    always @(posedge clk) f_past <= 1'b1;
    initial assume (!rst_n);
    always @(*) if (start) assume (length != 0);
    always @(*) if (state != ANSWER) assume (!answer_valid);
    always @(posedge clk) if (f_past && $past(rst_n) && rst_n && $past(s_tvalid && !s_tready))
        assume (s_tvalid && $stable(s_tdata) && $stable(s_tlast));
    wire [AW+1:0] f_level = q_unused_level;
    reg  [21:0] f_length;                                   // the size of the buffer
    reg  [29:0] f_first;                                    // where it begins
    reg  [22:0] f_done;                                     // beats of the transfer the memory has answered for
    always @(posedge clk) begin
        if (begins) begin
            f_length <= length;
            f_first  <= address;
        end
        if (begins) f_done <= 0;
        else if (state == ANSWER && answer_valid) f_done <= f_done + size;
    end
    wire [22:0] f_beats = ({1'b0, received} + f_first[0] + 23'd1) >> 1;      // beats the words so far begin or fill
    always @(posedge clk) if (f_past && rst_n) begin
        // a request and a beat stay as they are until they are taken
        if ($past(rst_n) && $past(ask_valid && !ask_ready)) assert (ask_valid && $stable(ask_beat) && $stable(ask_len));
        if ($past(rst_n) && $past(beat_valid && !beat_ready)) assert (beat_valid && $stable(beat_data) && $stable(beat_strb) && $stable(beat_last));
        // a burst has 1 to 16 beats, stays inside its 128 bytes, and all of it is in the queue before it is announced
        if (state != WAIT) assert (size >= 1 && size <= 16 && {1'b0, beat[3:0]} + size <= 5'd16 && active);
        if (state == ASK) assert (togo == size && f_level >= togo);
        if (state == BEATS) assert (togo >= 1 && togo <= size && f_level >= togo);
        if (state == ASK || state == BEATS) assert (f_level == have + togo); else assert (f_level == have);
        assert (f_level <= (1 << AW) + 1);
        // no word goes beyond the buffer, and outside a transfer there is none
        if (active) assert (received + left == f_length && received <= f_length && (closing || left != 0) && f_length != 0);
        if (active) assert (upper == (f_first[0] ^ received[0]));
        if (active && !closing && upper && received != 0) assert (low_there);
        if (low_there) assert (upper && active && !closing);
        if (active && closing) assert (received != 0 && (!cut || received == f_length));
        if (active && !closing) assert (!cut);
        if (!active) assert (!closing && state == WAIT && have == 0 && !s_tready);
        // every beat goes to its place: what is answered for, in a burst or in the queue are the beats of the words that have come
        if (active) assert (beat == f_first[29:1] + f_done);
        if (active) assert (f_done + (state != WAIT ? size : 0) + have + (low_there ? 1 : 0) == (received == 0 ? 0 : f_beats));
        if (done) assert (received != 0 && f_done == f_beats && (received == f_length || !cut));
        cover (done && received == 1);
        cover (done && cut);
        cover (done && failed == 2'd3);
        cover (beat_valid && beat_ready && beat_strb == 8'hF0);
    end
`endif
endmodule
