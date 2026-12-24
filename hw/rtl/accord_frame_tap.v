// The tap in front of the producer IP: where the speculative layer listens to the base engine.
//
// The base engine puts the lattice of a frame and a copy of its logits onto a stream while it computes. With DROP = 1 that
// stream is never held back: s_tready is constant. A frame is taken as a whole if there is room for all of it when its
// header comes, and otherwise passed over as a whole. So a producer that is slow, or that has stopped, loses its own work and
// nothing else, and the base path does not depend on the speculative layer (Theorem 1 of the paper needs that the base
// engine is never back-pressured). A frame that was passed over retires its base logits at its deadline.
//
// With DROP = 0 the tap is a queue that holds the stream back. That is for a PS that plays the base engine and may send
// many frames at once; it has a DMA channel of its own for them.
//
// Behind the header the producer gets one word more: how many frames came before this one, those passed over included.
// The producer compares it with the count of retired frames, and stays in step when a frame is missing.
//
// Packets have WORDS words and are counted.
`timescale 1ns / 1ps
module accord_frame_tap #(
    parameter integer AW    = 11,           // the tap holds 2**AW + 1 words
    parameter integer WORDS = 523,          // words of a frame packet
    parameter integer DROP  = 1
) (
    input  wire          clk,
    input  wire          rst_n,
    input  wire [31:0]   s_tdata,
    input  wire          s_tlast,
    input  wire          s_tvalid,
    output wire          s_tready,
    output wire [31:0]   m_tdata,
    output wire          m_tlast,
    output wire          m_tvalid,
    input  wire          m_tready,
    output wire [AW+1:0] occupancy,         // words that wait
    output reg  [31:0]   dropped            // frames passed over
);
    localparam integer CW = $clog2(WORDS);
    localparam integer SPARE = (1 << AW) + 1 - WORDS;          // a frame fits as long as no more words than this wait
    localparam [AW+1:0] ROOM = SPARE[AW+1:0];

    // ---------------------------------------------------------------------------------------- in
    reg  [CW-1:0] at;                       // words of the packet that have come
    reg           keep;                     // the packet is being taken
    reg  [31:0]   number;                   // frames so far
    wire          heading = at == {CW{1'b0}};
    wire          q_ready, n_ready, n_valid;
    wire          fits    = occupancy <= ROOM & n_ready;
    wire          chosen  = heading ? (DROP == 0 | fits) : keep;
    wire          beat    = s_tvalid & s_tready;
    wire          push    = beat & chosen;
    assign s_tready = DROP != 0 ? 1'b1 : (q_ready & (~heading | n_ready));
    always @(posedge clk) begin
        if (!rst_n) begin
            at      <= {CW{1'b0}};
            keep    <= 1'b0;
            number  <= 32'd0;
            dropped <= 32'd0;
        end else if (beat) begin
            at <= at == WORDS[CW-1:0] - 1'b1 ? {CW{1'b0}} : at + 1'b1;
            if (heading) begin
                keep   <= chosen;
                number <= number + 32'd1;
                if (!chosen) dropped <= dropped + 32'd1;
            end
        end
    end

    // ---------------------------------------------------------------------------------------- the words, and the numbers
    wire [31:0] q_data, n_data;
    wire        q_last, q_valid, n_last;
    wire [4:0]  n_level;
    wire        second;                     // the number goes out next
    accord_axis_fifo #(.AW(AW), .DW(32)) words (
        .clk(clk), .rst_n(rst_n), .s_axis_tdata(s_tdata), .s_axis_tlast(s_tlast), .s_axis_tvalid(push), .s_axis_tready(q_ready),
        .m_axis_tdata(q_data), .m_axis_tlast(q_last), .m_axis_tvalid(q_valid), .m_axis_tready(m_tready & ~second), .occupancy(occupancy));
    accord_axis_fifo #(.AW(3), .DW(32)) numbers (
        .clk(clk), .rst_n(rst_n), .s_axis_tdata(number), .s_axis_tlast(1'b0), .s_axis_tvalid(push & heading), .s_axis_tready(n_ready),
        .m_axis_tdata(n_data), .m_axis_tlast(n_last), .m_axis_tvalid(n_valid), .m_axis_tready(m_tready & second), .occupancy(n_level));

    // ---------------------------------------------------------------------------------------- out
    reg  [CW-1:0] gone;                     // words of the packet that have gone, the number not counted
    reg           told;                     // the number of this packet has gone
    assign second   = gone == {{(CW-1){1'b0}}, 1'b1} & ~told;
    assign m_tvalid = second ? n_valid : q_valid;
    assign m_tdata  = second ? n_data : q_data;
    assign m_tlast  = ~second & q_last;
    always @(posedge clk) begin
        if (!rst_n) begin
            gone <= {CW{1'b0}};
            told <= 1'b0;
        end else if (m_tvalid & m_tready) begin
            told <= second;
            if (!second) gone <= gone == WORDS[CW-1:0] - 1'b1 ? {CW{1'b0}} : gone + 1'b1;
        end
    end
    wire unused = &{1'b0, n_last, n_level};

`ifdef FORMAL
    // Nothing is assumed about either side but the reset. A counter outside follows the words that went in and out.
    reg f_past = 1'b0;
    always @(posedge clk) f_past <= 1'b1;
    initial assume (!rst_n);
    localparam integer FW = CW + 1;
    reg  [AW+2:0]  f_owed;                  // words of taken packets still to come in
    always @(posedge clk) if (!rst_n) f_owed <= 0; else f_owed <= f_owed + (push & heading ? WORDS : 0) - (push ? 1 : 0);
    always @(posedge clk) if (f_past && rst_n) begin
        // the base engine is never held back, and no word of a taken packet is lost
        if (DROP != 0) assert (s_tready);
        if (push) assert (q_ready);
        if (push && heading) assert (n_ready);
        // the packet being taken has its places
        assert (f_owed == (keep && !heading ? WORDS - at : 0));
        if (DROP != 0) assert (occupancy + f_owed <= (1 << AW) + 1);
        assert (at < WORDS && gone < WORDS);
        // the header first, then the number: nothing of a packet goes out twice
        if (told) assert (gone == 1);
        cover (dropped == 1 && m_tvalid && second);
        cover (gone == WORDS - 1 && m_tvalid && m_tready);
    end
`endif
endmodule
