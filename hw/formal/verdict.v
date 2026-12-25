// The registers the shell puts around the deadline timer (hw/rtl/accord_pl_shell.v), proved on the shell itself.
//
// Beside the shell runs a second timer that sees the two streams as they are and drives nothing. The shell's timer is
// that timer a cycle later, state for state, and `expired` is its verdict:
//   * while the oldest frame stays the oldest, `expired` rises in the cycle in which the age of that frame exceeds the limit;
//   * after a frame has left, `expired` speaks of it for two more cycles, and of the next one from then on;
//   * `retired` counts a frame one cycle after its last word.
// Proved by verdict.sby (k-induction) with the limit, the packets and the queue of ages of the design; the other blocks of the
// shell are as small as they get, since the cone check of run.py shows that nothing of them reaches the timer.
`timescale 1ns / 1ps
module verdict #(
    parameter integer T_MAX = 80000, parameter integer T_GUARD = 2032, parameter integer ENTER_WORDS = 769, parameter integer OUT_WORDS = 12,
    parameter integer TIMER_DEPTH = 16
) (
    input wire clk, input wire rst_n,
    input wire enter_tvalid, input wire enter_tready, input wire s_out_tvalid, input wire m_out_tready
);
    localparam integer LIMIT    = T_MAX - T_GUARD;
    localparam integer AGE_BITS = $clog2(T_MAX + 1) + 1;
    localparam integer AB       = $clog2(TIMER_DEPTH);

    wire        expired, s_out_tready, d_expired, d_overflow;
    wire [31:0] retired, d_retired;
    accord_pl_shell #(.AW_BASE(1), .AW_FRAME(1), .AW_EVIDENCE(1), .AW_WITNESS(1), .AW_OUT(1), .AW_PAYLOAD(1), .T_MAX(T_MAX), .T_GUARD(T_GUARD),
                      .ENTER_WORDS(ENTER_WORDS), .FRAME_WORDS(2), .OUT_WORDS(OUT_WORDS), .TIMER_DEPTH(TIMER_DEPTH)) shell (
        .clk(clk), .rst_n(rst_n), .enter_tvalid(enter_tvalid), .enter_tready(enter_tready),
        .s_out_tdata(32'd0), .s_out_tlast(1'b0), .s_out_tvalid(s_out_tvalid), .s_out_tready(s_out_tready), .m_out_tready(m_out_tready),
        .s_base_tdata(32'd0), .s_base_tlast(1'b0), .s_base_tvalid(1'b0), .m_base_tready(1'b0),
        .s_frame_tdata(32'd0), .s_frame_tlast(1'b0), .s_frame_tvalid(1'b0), .m_frame_tready(1'b0),
        .s_evidence_tdata(32'd0), .s_evidence_tlast(1'b0), .s_evidence_tvalid(1'b0), .m_evidence_tready(1'b0),
        .s_witness_tdata(32'd0), .s_witness_tlast(1'b0), .s_witness_tvalid(1'b0), .m_witness_tready(1'b0),
        .pa_addr(32'd0), .pa_en(1'b0), .pa_we(4'd0), .pa_din(32'd0), .pb_addr(32'd0), .pb_en(1'b0),
        .s_axi_awaddr(8'd0), .s_axi_awvalid(1'b0), .s_axi_wdata(32'd0), .s_axi_wstrb(4'd0), .s_axi_wvalid(1'b0), .s_axi_bready(1'b0),
        .s_axi_araddr(8'd0), .s_axi_arvalid(1'b0), .s_axi_rready(1'b0),
        .expired(expired), .retired(retired));
    accord_deadline_timer #(.T_MAX(LIMIT), .IN_WORDS(ENTER_WORDS), .OUT_WORDS(OUT_WORDS), .DEPTH(TIMER_DEPTH), .AGE_BITS(AGE_BITS)) direct (
        .clk(clk), .rst_n(rst_n), .in_tvalid(enter_tvalid), .in_tready(enter_tready), .out_tvalid(s_out_tvalid), .out_tready(s_out_tready),
        .expired(d_expired), .retired(d_retired), .retire_strobe(leaves), .overflow(d_overflow));
    wire leaves;

    // the state of both timers, by name (yosys connects these wires when it flattens the design)
    (* hierconn *) wire [AB-1:0] \shell.deadline_timer.head , \shell.deadline_timer.tail , \direct.head , \direct.tail ;
    (* hierconn *) wire [AB:0]   \shell.deadline_timer.count , \direct.count ;
    (* hierconn *) wire [15:0]   \shell.deadline_timer.in_word , \shell.deadline_timer.out_word , \direct.in_word , \direct.out_word ;
    (* hierconn *) wire          \shell.deadline_timer.overflow , \shell.entered , \shell.sent ;
    // one arbitrary counter of the queue of ages, the same in both
    (* hierconn *) wire [AB-1:0] \shell.deadline_timer.f_k , \direct.f_k ;
    (* hierconn *) wire [AGE_BITS-1:0] \shell.deadline_timer.f_age_k , \direct.f_age_k ;
    (* hierconn *) wire          \shell.deadline_timer.f_live_k , \direct.f_live_k ;
    always @(*) assume (\shell.deadline_timer.f_k == \direct.f_k );

    reg [1:0] past;                         // cycles since the start, up to 3
    initial past = 2'd0;
    always @(posedge clk) if (past != 2'd3) past <= past + 2'd1;
    always @(*) if (past == 2'd0) assume (!rst_n);
    reg run1, run2, left1, left2;           // out of reset, and a frame has left, one and two cycles ago
    always @(posedge clk) begin
        run1  <= rst_n;
        run2  <= rst_n & run1;
        left1 <= rst_n & leaves;
        left2 <= rst_n & left1;
    end

    always @(posedge clk) if (past != 2'd0) begin
        assert (\shell.entered == $past(rst_n & enter_tvalid & enter_tready));
        assert (\shell.sent == $past(rst_n & s_out_tvalid & s_out_tready));
        if (!run1) begin                    // both begin empty
            assert (\shell.deadline_timer.head == 0 && \shell.deadline_timer.tail == 0 && \shell.deadline_timer.count == 0);
            assert (\shell.deadline_timer.in_word == 0 && \shell.deadline_timer.out_word == 0 && !\shell.deadline_timer.overflow && retired == 0);
            assert (\direct.head == 0 && \direct.tail == 0 && \direct.count == 0 && \direct.in_word == 0 && \direct.out_word == 0);
            assert (!d_overflow && d_retired == 0 && !\shell.deadline_timer.f_live_k && !\direct.f_live_k );
            assert (\shell.deadline_timer.f_age_k == 0 && \direct.f_age_k == 0);
        end else begin                      // ... and the shell's timer is the direct one a cycle ago
            assert (\shell.deadline_timer.head == $past(\direct.head ) && \shell.deadline_timer.tail == $past(\direct.tail ));
            assert (\shell.deadline_timer.count == $past(\direct.count ) && \shell.deadline_timer.overflow == $past(d_overflow));
            assert (\shell.deadline_timer.in_word == $past(\direct.in_word ) && \shell.deadline_timer.out_word == $past(\direct.out_word ));
            assert (\shell.deadline_timer.f_age_k == $past(\direct.f_age_k ) && \shell.deadline_timer.f_live_k == $past(\direct.f_live_k ));
            assert (retired == $past(d_retired));
        end
        // the verdict on the frame whose counter that is
        if (run2 && !d_overflow && !left1 && !left2 && \direct.head == \direct.f_k ) assert (expired == d_expired);
        if (run2 && $past(d_overflow, 2)) assert (expired);
        cover (run2 && expired && !d_overflow);
        cover (run2 && left2 && expired && !d_expired);
    end
endmodule
