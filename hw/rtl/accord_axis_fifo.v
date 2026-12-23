// AXI4-Stream FIFO of the relation path (Base FIFO, evidence queue, witness queue, output queue).
//
// A synchronous first-word-fall-through FIFO: a memory of 2**AW words with a registered read, and one
// output register in front of the master side. The memory is written and read in the same clock domain and
// never at the same address in the same cycle, so it maps to a block RAM or to distributed RAM.
//
//   s_axis_*   slave side: a word is taken in every cycle with tvalid and tready
//   m_axis_*   master side: tvalid and the word stay unchanged until tready takes the word
//   occupancy  words stored now (memory and output register), for the probe
//
// The FIFO holds up to 2**AW + 1 words. It neither drops nor repeats nor reorders a word; hw/formal proves
// this, the bound on the occupancy and the stability of the master side for a small instance.
`timescale 1ns / 1ps
module accord_axis_fifo #(
    parameter integer AW = 6,       // the memory has 2**AW words
    parameter integer DW = 32       // data width (tlast is stored beside the data)
) (
    input  wire          clk,
    input  wire          rst_n,
    input  wire [DW-1:0] s_axis_tdata,
    input  wire          s_axis_tlast,
    input  wire          s_axis_tvalid,
    output wire          s_axis_tready,
    output wire [DW-1:0] m_axis_tdata,
    output wire          m_axis_tlast,
    output wire          m_axis_tvalid,
    input  wire          m_axis_tready,
    output wire [AW+1:0] occupancy
);
    reg [DW:0] mem [0:(1<<AW)-1];
    reg [AW:0] wptr, rptr;              // one bit more than the address: full and empty differ
    reg [DW:0] out_data;
    reg        out_valid;

    wire [AW:0] level    = wptr - rptr;                         // words in the memory
    wire        full     = level[AW];                           // 2**AW words
    wire        do_write = s_axis_tvalid & s_axis_tready;
    wire        out_take = out_valid & m_axis_tready;
    wire        do_read  = (level != 0) & (~out_valid | out_take);

    assign s_axis_tready = ~full;
    assign m_axis_tvalid = out_valid;
    assign m_axis_tdata  = out_data[DW-1:0];
    assign m_axis_tlast  = out_data[DW];
    assign occupancy     = {1'b0, level} + {{(AW+1){1'b0}}, out_valid};

    always @(posedge clk) begin
        if (do_write) mem[wptr[AW-1:0]] <= {s_axis_tlast, s_axis_tdata};
        if (do_read)  out_data <= mem[rptr[AW-1:0]];
    end

    always @(posedge clk) begin
        if (!rst_n) begin
            wptr <= {(AW+1){1'b0}};
            rptr <= {(AW+1){1'b0}};
            out_valid <= 1'b0;
        end else begin
            if (do_write) wptr <= wptr + 1'b1;
            if (do_read)  rptr <= rptr + 1'b1;
            if (do_read)       out_valid <= 1'b1;
            else if (out_take) out_valid <= 1'b0;
        end
    end

`ifdef FORMAL
    // ------------------------------------------------------------------------------------------ properties
    // Proved by hw/formal/axis_fifo.sby (k-induction). The environment is constrained only as AXI4-Stream
    // requires of a master: once it shows a word, it keeps the word until it is taken.
    reg f_past;
    initial f_past = 1'b0;
    always @(posedge clk) f_past <= 1'b1;
    always @(*) if (!f_past) assume (!rst_n);

    always @(posedge clk)
        if (f_past && $past(rst_n) && rst_n && $past(s_axis_tvalid && !s_axis_tready))
            assume (s_axis_tvalid && $stable(s_axis_tdata) && $stable(s_axis_tlast));

    // One arbitrary word is followed from the slave side to the master side: the word written when the write
    // pointer is f_slot. f_in: it has gone in; f_reg: it stands in the output register; f_out: it has come out.
    (* anyconst *) reg [DW:0] f_word;
    (* anyconst *) reg [AW:0] f_slot;
    reg         f_in, f_reg, f_out;
    wire [AW:0] f_ahead = f_slot - rptr;        // words that leave the memory before it
    reg  [AW:0] f_taken_in, f_taken_out;        // words taken in at the slave side / given out at the master side

    always @(posedge clk) begin
        if (!rst_n) begin
            f_in  <= 1'b0;
            f_reg <= 1'b0;
            f_out <= 1'b0;
            f_taken_in  <= {(AW+1){1'b0}};
            f_taken_out <= {(AW+1){1'b0}};
        end else begin
            if (s_axis_tvalid && s_axis_tready) f_taken_in  <= f_taken_in + 1'b1;
            if (m_axis_tvalid && m_axis_tready) f_taken_out <= f_taken_out + 1'b1;
            if (do_write && wptr == f_slot && !f_in) f_in <= 1'b1;
            if (do_read && rptr == f_slot && f_in && !f_reg && !f_out) f_reg <= 1'b1;
            else if (out_take && f_reg) begin
                f_reg <= 1'b0;
                f_out <= 1'b1;
            end
        end
    end

    always @(posedge clk) if (f_past && rst_n) begin
        // the occupancy never exceeds the capacity
        assert (level <= (1 << AW));
        assert (occupancy <= (1 << AW) + 1);
        // words are counted in and out: the followed word goes in as word number f_slot ...
        assert (f_taken_in == wptr);
        assert (occupancy == {1'b0, f_taken_in - f_taken_out});        // words taken in and not yet given out
        assert (f_taken_out == rptr - {{AW{1'b0}}, out_valid});
        if (do_write && wptr == f_slot && !f_in) assume ({s_axis_tlast, s_axis_tdata} == f_word);
        // it is found unchanged in the memory, then in the output register, and it comes out once
        if (!f_in) assert (!f_reg && !f_out && f_ahead >= level);
        if (f_in && !f_reg && !f_out) begin
            assert (f_ahead < level);
            assert (mem[f_slot[AW-1:0]] == f_word);
        end
        if (f_reg) begin
            assert (f_in && !f_out && out_valid && out_data == f_word);
            assert (rptr == f_slot + 1'b1);
            assert (f_taken_out == f_slot);                     // ... and stands at the master side as number f_slot
        end
        if (f_out) assert (f_in && !f_reg);
    end

    // the master side keeps its word until it is taken
    always @(posedge clk)
        if (f_past && $past(rst_n) && rst_n && $past(m_axis_tvalid && !m_axis_tready))
            assert (m_axis_tvalid && $stable(m_axis_tdata) && $stable(m_axis_tlast));
    // an empty FIFO shows nothing, and a word that was taken is not shown again
    always @(posedge clk) if (f_past && rst_n) begin
        if (level == 0 && !out_valid) assert (occupancy == 0);
        cover (f_out);
        cover (full && out_valid);
    end
`endif
endmodule
