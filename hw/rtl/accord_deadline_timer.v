// Deadline timer of the trusted gate (DeadlineOK of Eq. 2).
//
// Frames enter the Base FIFO and retire from the checker IP in the same order, so the timer keeps a queue of
// ages: one saturating cycle counter per frame in the system. A counter starts when the header word of the
// frame's base packet enters the Base FIFO and is released when the checker IP has written the last word of
// the frame's output packet. The head of the queue is the oldest frame in the system, which is the frame
// the checker IP is serving or will serve next. `expired` says that this frame has been in the system for
// more than T_MAX cycles; the checker IP samples it while it waits for the producer and before Commit, and
// such a frame retires its base logits.
//
// Packets are told apart by counting words (a base packet has BASE_WORDS words, an output packet OUT_WORDS),
// not by TLAST, so a DMA burst that carries many packets in one transfer is timed frame by frame.
//
// The timer only observes the two AXI4-Stream handshakes; it drives neither stream. It belongs to the
// trusted layer: nothing from the producer reaches it. If more than DEPTH frames were ever in the system
// (the block design sizes the Base FIFO so that this cannot happen), `overflow` latches and `expired` stays
// high until reset: the gate then retires base logits only.
//
// `retired` counts the output packets the checker IP has completed since reset: the frames that have left
// the gate. The producer IP reads it for its frame window (it takes frame a only when frame a - NONREUSE
// has retired, so that it never writes a slot of the payload buffer that is still in use).
`timescale 1ns / 1ps
module accord_deadline_timer #(
    parameter integer T_MAX      = 80000,   // deadline in cycles (0.40 ms at 200 MHz)
    parameter integer BASE_WORDS = 11,      // words of a base packet
    parameter integer OUT_WORDS  = 12,      // words of an output packet
    parameter integer DEPTH      = 16       // frames that can be in the system at once; a power of two
) (
    input  wire        clk,
    input  wire        rst_n,
    // base stream into the Base FIFO (observed)
    input  wire        in_tvalid,
    input  wire        in_tready,
    // output stream of the checker IP (observed)
    input  wire        out_tvalid,
    input  wire        out_tready,
    output wire        expired,    // the oldest frame in the system is older than T_MAX cycles
    output wire [31:0] elapsed,    // cycles the oldest frame has been in the system (0 when there is none)
    output wire [31:0] frames,     // frames in the system
    output reg  [31:0] retired,    // output packets completed since reset: frames that have left the gate
    output reg         overflow    // more than DEPTH frames were in the system
);
    localparam integer AB = (DEPTH > 1) ? $clog2(DEPTH) : 1;

    reg [31:0]   age [0:DEPTH-1];
    reg          live [0:DEPTH-1];
    reg [AB-1:0] head, tail;
    reg [AB:0]   count;
    reg [15:0]   in_word, out_word;
    integer      k;

    wire in_beat   = in_tvalid & in_tready;
    wire out_beat  = out_tvalid & out_tready;
    wire push      = in_beat & (in_word == 16'd0);                 // the header word of a base packet
    wire out_last  = out_beat & (out_word == OUT_WORDS - 1);       // the last word of an output packet
    wire pop       = out_beat & (out_word == OUT_WORDS - 1) & (count != 0);   // ... which frees the oldest counter
    wire push_ok   = push & (count != DEPTH || pop);

    always @(posedge clk) begin
        if (!rst_n) begin
            head <= {AB{1'b0}};
            tail <= {AB{1'b0}};
            count <= {(AB+1){1'b0}};
            in_word <= 16'd0;
            out_word <= 16'd0;
            retired <= 32'd0;
            overflow <= 1'b0;
            for (k = 0; k < DEPTH; k = k + 1) begin
                age[k]  <= 32'd0;
                live[k] <= 1'b0;
            end
        end else begin
            for (k = 0; k < DEPTH; k = k + 1)
                if (live[k] && age[k] != 32'hFFFF_FFFF) age[k] <= age[k] + 32'd1;
            if (in_beat)  in_word  <= (in_word  == BASE_WORDS - 1) ? 16'd0 : in_word + 16'd1;
            if (out_beat) out_word <= (out_word == OUT_WORDS - 1)  ? 16'd0 : out_word + 16'd1;
            if (out_last) retired <= retired + 32'd1;
            if (pop) begin
                live[head] <= 1'b0;
                head <= head + 1'b1;
            end
            if (push_ok) begin
                age[tail]  <= 32'd0;
                live[tail] <= 1'b1;
                tail <= tail + 1'b1;
            end
            if (push & ~push_ok) overflow <= 1'b1;
            count <= count + (push_ok ? 1'b1 : 1'b0) - (pop ? 1'b1 : 1'b0);
        end
    end

    assign frames  = {{(31-AB){1'b0}}, count};
    assign elapsed = (count != 0) ? age[head] : 32'd0;
    assign expired = overflow | ((count != 0) & (age[head] > T_MAX));
endmodule
