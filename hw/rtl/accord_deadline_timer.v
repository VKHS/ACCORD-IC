// Deadline timer of the trusted gate (DeadlineOK of Eq. 2).
//
// Frames enter the programmable logic and retire from the checker IP in the same order, so the timer keeps a queue of
// ages: one saturating cycle counter per frame in the system. A counter starts when the header word of the packet the
// frame enters with is taken (its image; or its base packet, when the PS plays the base engine) and is released when the
// checker IP has written the last word of the frame's output packet. The head of the queue is the oldest frame in the system, which is the frame
// the checker IP is serving or will serve next. `expired` says that this frame has been in the system for
// more than T_MAX cycles; the checker IP samples it while it waits for the producer and before Commit, and
// such a frame retires its base logits.
//
// Packets are told apart by counting words (an entering packet has IN_WORDS words, an output packet OUT_WORDS),
// not by TLAST, so a DMA burst that carries many packets in one transfer is timed frame by frame.
//
// The timer only observes the two AXI4-Stream handshakes; it drives neither stream. It belongs to the
// trusted layer: nothing from the producer reaches it. If more than DEPTH frames were ever in the system
// (DEPTH is chosen so that this cannot happen), `overflow` latches and `expired` stays
// high until reset: the gate then retires base logits only.
//
// `retired` counts the output packets the checker IP has completed since reset: the frames that have left
// the gate. The producer IP reads it for its frame window (it takes frame a only when frame a - NONREUSE
// has retired, so that it never writes a slot of the payload buffer that is still in use).
//
// `retire_strobe` is high in the cycle in which the oldest frame retires; `elapsed` is then the number of
// cycles that frame spent in the system. The probe records it.
`timescale 1ns / 1ps
module accord_deadline_timer #(
    parameter integer T_MAX      = 80000,   // deadline in cycles (0.40 ms at 200 MHz)
    parameter integer IN_WORDS   = 11,      // words of an entering packet
    parameter integer OUT_WORDS  = 12,      // words of an output packet
    parameter integer DEPTH      = 8,       // frames that can be in the system at once; a power of two
    parameter integer AGE_BITS   = 32       // width of an age counter; it stops at 2**AGE_BITS - 1, which must exceed T_MAX
) (
    input  wire        clk,
    input  wire        rst_n,
    // the stream frames enter with (observed)
    input  wire        in_tvalid,
    input  wire        in_tready,
    // output stream of the checker IP (observed)
    input  wire        out_tvalid,
    input  wire        out_tready,
    output wire        expired,    // the oldest frame in the system is older than T_MAX cycles
    output wire [31:0] elapsed,    // cycles the oldest frame has been in the system (0 when there is none)
    output wire [31:0] frames,     // frames in the system
    output reg  [31:0] retired,    // output packets completed since reset: frames that have left the gate
    output wire        retire_strobe,   // the oldest frame retires in this cycle; `elapsed` is its time in the system
    output reg         overflow    // more than DEPTH frames were in the system
);
    localparam integer AB = (DEPTH > 1) ? $clog2(DEPTH) : 1;

    reg [AGE_BITS-1:0] age [0:DEPTH-1];
    reg          live [0:DEPTH-1];
    reg [AB-1:0] head, tail;
    reg [AB:0]   count;
    reg [15:0]   in_word, out_word;
    reg          at_header, at_last;                               // the next word that comes is a header; is the last of a packet
    integer      k;

    wire in_beat   = in_tvalid & in_tready;
    wire out_beat  = out_tvalid & out_tready;
    wire push      = in_beat & at_header;                          // the header word of an entering packet
    wire out_last  = out_beat & at_last;                           // the last word of an output packet
    wire pop       = out_last & (count != 0);                      // ... which frees the oldest counter
    wire push_ok   = push & (count != DEPTH || pop);

    always @(posedge clk) begin
        if (!rst_n) begin
            head <= {AB{1'b0}};
            tail <= {AB{1'b0}};
            count <= {(AB+1){1'b0}};
            in_word <= 16'd0;
            out_word <= 16'd0;
            at_header <= 1'b1;
            at_last <= OUT_WORDS == 1;
            retired <= 32'd0;
            overflow <= 1'b0;
            for (k = 0; k < DEPTH; k = k + 1) begin
                age[k]  <= {AGE_BITS{1'b0}};
                live[k] <= 1'b0;
            end
        end else begin
            for (k = 0; k < DEPTH; k = k + 1)
                if (live[k] && age[k] != {AGE_BITS{1'b1}}) age[k] <= age[k] + 1'b1;
            if (in_beat) begin
                in_word   <= (in_word == IN_WORDS - 1) ? 16'd0 : in_word + 16'd1;
                at_header <= in_word == IN_WORDS - 1;
            end
            if (out_beat) begin
                out_word  <= at_last ? 16'd0 : out_word + 16'd1;
                at_last   <= at_last ? OUT_WORDS == 1 : out_word == OUT_WORDS - 2;
            end
            if (out_last) retired <= retired + 32'd1;
            if (pop) begin
                live[head] <= 1'b0;
                head <= head + 1'b1;
            end
            if (push_ok) begin
                age[tail]  <= {AGE_BITS{1'b0}};
                live[tail] <= 1'b1;
                tail <= tail + 1'b1;
            end
            if (push & ~push_ok) overflow <= 1'b1;
            count <= count + (push_ok ? 1'b1 : 1'b0) - (pop ? 1'b1 : 1'b0);
        end
    end

    assign retire_strobe = pop;
    assign frames  = {{(31-AB){1'b0}}, count};
    wire [31:0] head_age = age[head];
    assign elapsed = (count != 0) ? head_age : 32'd0;
    assign expired = overflow | ((count != 0) & (head_age > T_MAX));

`ifdef FORMAL
    // ------------------------------------------------------------------------------------------ properties
    // Proved by hw/formal/deadline_timer.sby (k-induction) for a small instance. Nothing is assumed about the
    // two observed streams.
    reg f_past;
    initial f_past = 1'b0;
    always @(posedge clk) f_past <= 1'b1;
    always @(*) if (!f_past) assume (!rst_n);

    // The specification, written again from the four observed pins alone: words are counted on handshakes, a
    // frame enters with the first word of its packet and retires with the last word of an output packet.
    reg [15:0]   f_in_word, f_out_word;
    wire         f_in_beat  = in_tvalid & in_tready;
    wire         f_out_beat = out_tvalid & out_tready;
    wire         f_enter    = f_in_beat & (f_in_word == 16'd0);
    wire         f_last     = f_out_beat & (f_out_word == OUT_WORDS - 1);

    // One arbitrary frame is followed: the frame that gets a counter when f_id frames have got one before.
    // f_age counts, outside the timer, the cycles since its header word.
    localparam integer FW = AB + 2;
    (* anyconst *) reg [FW-1:0] f_id;
    (* anyconst *) reg [AB-1:0] f_k;            // one arbitrary counter of the queue
    reg [FW-1:0] f_pushed, f_popped;            // frames that got a counter, counters released
    reg          f_in, f_gone;
    reg [AGE_BITS-1:0] f_age;
    reg [7:0]    f_beats;                       // output words since reset, modulo 256

    wire [FW-1:0] f_count = f_pushed - f_popped;                  // frames in the system
    wire          f_leave = f_last & (f_count != 0);              // the oldest frame retires
    wire          f_take  = f_enter & (f_count != DEPTH || f_leave);   // the entering frame gets a counter
    wire [FW-1:0] f_ahead = f_id - f_popped;    // frames that retire before the followed one
    wire [AB-1:0] f_slot  = f_id[AB-1:0];
    wire [AB-1:0] f_rel   = f_k - head;
    wire [AGE_BITS-1:0] f_age_k = age[f_k];     // what that counter holds: hw/formal/verdict.v compares two timers
    wire          f_live_k = live[f_k];
    wire [7:0]    f_words = retired[7:0] * OUT_WORDS + out_word[7:0];     // modulo 256, as f_beats

    always @(posedge clk) begin
        if (!rst_n) begin
            f_in_word  <= 16'd0;
            f_out_word <= 16'd0;
            f_pushed <= {FW{1'b0}};
            f_popped <= {FW{1'b0}};
            f_in     <= 1'b0;
            f_gone   <= 1'b0;
            f_age    <= {AGE_BITS{1'b0}};
            f_beats  <= 8'd0;
        end else begin
            if (f_in_beat)  f_in_word  <= (f_in_word  == IN_WORDS - 1) ? 16'd0 : f_in_word + 16'd1;
            if (f_out_beat) f_out_word <= (f_out_word == OUT_WORDS - 1)  ? 16'd0 : f_out_word + 16'd1;
            if (f_take)  f_pushed <= f_pushed + 1'b1;
            if (f_leave) f_popped <= f_popped + 1'b1;
            if (f_take && f_pushed == f_id && !f_in) begin
                f_in  <= 1'b1;
                f_age <= {AGE_BITS{1'b0}};
            end else if (f_in && !f_gone && f_age != {AGE_BITS{1'b1}}) f_age <= f_age + 1'b1;
            if (f_leave && f_in && !f_gone && f_popped == f_id) f_gone <= 1'b1;
            if (f_out_beat) f_beats <= f_beats + 8'd1;
        end
    end

    always @(posedge clk) if (f_past && rst_n) begin
        // the timer counts the words and the frames as the specification does
        assert (in_word == f_in_word && out_word == f_out_word);
        assert (in_word < IN_WORDS && out_word < OUT_WORDS);
        assert (at_header == (in_word == 16'd0) && at_last == (out_word == OUT_WORDS - 1));
        assert (count <= DEPTH && count == f_count);
        assert (head == f_popped[AB-1:0] && tail == f_pushed[AB-1:0]);
        assert (live[f_k] == ({1'b0, f_rel} < count));
        assert (retire_strobe == f_leave);
        // the count of retired frames is the count of output words divided by the packet length
        assert (f_beats == f_words);
        // the followed frame keeps its own counter from its header word until it retires ...
        if (!f_in) assert (!f_gone);
        if (f_in && !f_gone) begin
            assert (f_ahead < count);
            assert (live[f_slot] && age[f_slot] == f_age);
            // ... and when it is the oldest frame, the timer shows its age and judges it against T_MAX
            if (f_ahead == 0) begin
                assert (elapsed == f_age);
                if (!overflow) assert (expired == (f_age > T_MAX));
            end
        end
        // without a frame nothing expires; an overflow stays, and holds `expired` high
        if (count == 0 && !overflow) assert (!expired && elapsed == 32'd0);
        if (overflow) assert (expired);
        if ($past(rst_n) && $past(overflow)) assert (overflow);
        if ($past(rst_n) && $past(f_enter && !f_take)) assert (overflow);
        cover (f_gone && !overflow);
        cover (expired && !overflow);
        cover (overflow);
        cover (f_in && !f_gone && f_age == {AGE_BITS{1'b1}});      // a counter that has stopped at its top
    end
`endif
endmodule
