// Control registers of one IP whose Verilog comes from the open HLS flow (hls/bambu): an AXI4-Lite slave with the
// layout and the start and done protocol of the s_axilite interface that Vitis HLS puts around an IP, so that
// the PS driver sees no difference between the two (accord/regmap.py, REGMAP in accord/virtual.py).
//
//   0x00  CTRL     [0] start: writing 1 runs the IP once; reads 1 until the IP has begun
//                  [1] done, [3] ready: a call has finished since CTRL was read last
//                  [2] idle
//                  [7] restart: the IP starts again whenever it is done
//   0x04  CLASH    [0] the IP has used both of its counter ports or both of its payload ports in one cycle. The tool
//                  gives every memory two ports and the wrappers join them, which is right as long as only one is in
//                  use at a time; this bit must read 0
//   0x10 .. 0x1C   four words the PS writes and the IP reads (their meaning: the wrapper of the IP)
//   0x80 + 4 k     COUNTERS[k], k = 0 .. 31: written by the IP, read by the PS
//
// The counters are a memory without reset. The IP keeps its own counts through a reset as well: they start from
// zero when the device is configured.
`timescale 1ns / 1ps
module accord_ip_regs (
    input  wire         clk,
    input  wire         rst_n,
    // the IP
    output wire         start,
    input  wire         done,
    input  wire         idle,
    output wire [127:0] words,             // the words at 0x10, 0x14, 0x18, 0x1C, lowest first
    input  wire         count_we,
    input  wire [4:0]   count_addr,
    input  wire [31:0]  count_data,
    input  wire         clash,
    // AXI4-Lite slave
    input  wire [7:0]   s_axi_awaddr,
    input  wire         s_axi_awvalid,
    output wire         s_axi_awready,
    input  wire [31:0]  s_axi_wdata,
    input  wire [3:0]   s_axi_wstrb,
    input  wire         s_axi_wvalid,
    output wire         s_axi_wready,
    output wire [1:0]   s_axi_bresp,
    output reg          s_axi_bvalid,
    input  wire         s_axi_bready,
    input  wire [7:0]   s_axi_araddr,
    input  wire         s_axi_arvalid,
    output wire         s_axi_arready,
    output reg  [31:0]  s_axi_rdata,
    output wire [1:0]   s_axi_rresp,
    output reg          s_axi_rvalid,
    input  wire         s_axi_rready
);
    // One write and one read at a time. A write is taken when its address and its data are both there.
    wire wr = s_axi_awvalid & s_axi_wvalid & ~s_axi_bvalid;
    wire rd = s_axi_arvalid & ~s_axi_rvalid;
    assign s_axi_awready = wr;
    assign s_axi_wready  = wr;
    assign s_axi_arready = rd;
    assign s_axi_bresp   = 2'b00;
    assign s_axi_rresp   = 2'b00;
    wire [5:0] wword = s_axi_awaddr[7:2];
    wire [5:0] rword = s_axi_araddr[7:2];

    // ---------------------------------------------------------------------------------------- start and done
    // The IP takes a start in its first state. How many cycles after done it is back there depends on its schedule, and only its
    // idle output tells: it is up in the first state as long as start is down. So a start that is owed waits until idle is
    // up. Then it is shown for one cycle, and that is the cycle in which the IP takes it.
    reg  owed, start_q, done_q, restart, clash_q;
    wire wr_ctrl = wr & (wword == 6'd0) & s_axi_wstrb[0];
    wire rd_ctrl = rd & (rword == 6'd0);
    wire give    = owed & idle;
    assign start = start_q;
    always @(posedge clk) begin
        if (!rst_n) begin
            owed    <= 1'b0;
            start_q <= 1'b0;
            done_q  <= 1'b0;
            restart <= 1'b0;
            clash_q <= 1'b0;
        end else begin
            if (wr_ctrl) restart <= s_axi_wdata[7];
            start_q <= give;
            if (give)                                                       owed <= 1'b0;
            else if ((wr_ctrl & s_axi_wdata[0]) | (done & restart))         owed <= 1'b1;
            if (done)                      done_q  <= 1'b1;
            else if (rd_ctrl)              done_q  <= 1'b0;
            if (clash)                     clash_q <= 1'b1;
        end
    end

    // ---------------------------------------------------------------------------------------- words of the PS
    reg [31:0] word [0:3];
    integer b;
    always @(posedge clk) begin
        if (!rst_n) begin
            word[0] <= 32'd0;
            word[1] <= 32'd0;
            word[2] <= 32'd0;
            word[3] <= 32'd0;
        end else if (wr && wword[5:2] == 4'd1) begin
            for (b = 0; b < 4; b = b + 1)
                if (s_axi_wstrb[b]) word[wword[1:0]][8*b +: 8] <= s_axi_wdata[8*b +: 8];
        end
    end
    assign words = {word[3], word[2], word[1], word[0]};

    // ---------------------------------------------------------------------------------------- counters of the IP
    reg [31:0] counters [0:31];
    integer i;
    initial for (i = 0; i < 32; i = i + 1) counters[i] = 32'd0;
    always @(posedge clk) if (count_we) counters[count_addr] <= count_data;

    // ---------------------------------------------------------------------------------------- read
    wire [31:0] counter_word = counters[rword[4:0]];
    wire [31:0] control_word = word[rword[1:0]];
    reg  [31:0] value;
    always @(*) begin
        value = 32'd0;
        if (rword[5])                value = counter_word;
        else if (rword[5:2] == 4'd1) value = control_word;
        else if (rword == 6'd0)      value = {24'd0, restart, 3'd0, done_q, idle & ~owed, done_q, owed | start_q};
        else if (rword == 6'd1)      value = {31'd0, clash_q};
    end
    always @(posedge clk) begin
        if (!rst_n) begin
            s_axi_bvalid <= 1'b0;
            s_axi_rvalid <= 1'b0;
            s_axi_rdata  <= 32'd0;
        end else begin
            if (wr)                s_axi_bvalid <= 1'b1;
            else if (s_axi_bready) s_axi_bvalid <= 1'b0;
            if (rd) begin
                s_axi_rvalid <= 1'b1;
                s_axi_rdata  <= value;
            end else if (s_axi_rready) s_axi_rvalid <= 1'b0;
        end
    end

`ifdef FORMAL
    // The IP as this block sees it: it leaves its first state when it sees start there, runs for any number of cycles and
    // says done once. It is back in its first state in that cycle or any number of cycles later. Its idle output is up in the
    // first state as long as start is down.
    reg f_past = 1'b0;
    always @(posedge clk) f_past <= 1'b1;
    initial assume (!rst_n);
    reg f_first, f_running, f_done;
    (* anyseq *) wire f_ends, f_back;
    always @(posedge clk) begin
        if (!rst_n) begin
            f_first   <= 1'b1;
            f_running <= 1'b0;
            f_done    <= 1'b0;
        end else begin
            if (f_first) begin
                f_first   <= !start;
                f_running <= start;
            end else if (f_running) begin
                f_running <= !f_ends;
                f_first   <= f_ends && f_back;
            end else f_first <= f_back;
            f_done <= f_running & f_ends;
        end
    end
    always @(*) begin
        assume (idle == (f_first && !start));
        assume (done == f_done);
    end
    // the master keeps a request until it is taken
    always @(posedge clk) if (f_past && $past(rst_n) && rst_n) begin
        if ($past(s_axi_awvalid && !s_axi_awready)) assume (s_axi_awvalid && $stable(s_axi_awaddr));
        if ($past(s_axi_wvalid && !s_axi_wready))   assume (s_axi_wvalid && $stable(s_axi_wdata) && $stable(s_axi_wstrb));
        if ($past(s_axi_arvalid && !s_axi_arready)) assume (s_axi_arvalid && $stable(s_axi_araddr));
    end
    // responses: one for every request, held until it is taken
    always @(posedge clk) if (f_past && $past(rst_n) && rst_n) begin
        if ($past(s_axi_bvalid && !s_axi_bready)) assert (s_axi_bvalid);
        if ($past(s_axi_rvalid && !s_axi_rready)) assert (s_axi_rvalid && $stable(s_axi_rdata));
        if ($rose(s_axi_bvalid)) assert ($past(wr));
        if ($rose(s_axi_rvalid)) assert ($past(rd));
        if ($past(wr)) assert (s_axi_bvalid);
        if ($past(rd)) assert (s_axi_rvalid);
    end
    // Calls. A start is owed when it was asked for, by a write or by done with restart set, and has not begun; requests that meet
    // are one request, as in the interface this block copies. Every start that is shown begins a call, every call was
    // asked for, and an IP that waits in its first state begins a call that is owed in the next cycle.
    reg f_owed;
    always @(posedge clk)
        if (!rst_n)                                                    f_owed <= 1'b0;
        else if (wr_ctrl && s_axi_wdata[0])                            f_owed <= 1'b1;
        else if (start)                                                f_owed <= 1'b0;
        else if (done && restart)                                      f_owed <= 1'b1;
    always @(posedge clk) if (f_past && rst_n) begin
        if (start) assert (f_first && f_owed);
        if ($past(rst_n && f_first && f_owed && !start)) assert (start);
        assert (f_owed == (owed | start_q));
        assert (!(f_first && f_running));
    end
    // What the PS reads in CTRL: a start that is still owed, a call that has finished since CTRL was read last, and
    // whether the IP waits in its first state.
    reg f_finished;
    always @(posedge clk)
        if (!rst_n)       f_finished <= 1'b0;
        else if (done)    f_finished <= 1'b1;
        else if (rd_ctrl) f_finished <= 1'b0;
    always @(posedge clk) if (f_past && rst_n) begin
        assert (done_q == f_finished);
        if ($past(rst_n && rd_ctrl))
            assert (s_axi_rdata[3:0] == {$past(f_finished), $past(f_first && !f_owed), $past(f_finished), $past(f_owed)});
    end
    // One arbitrary register byte and one arbitrary counter: what was written last is what the IP sees, or the PS reads.
    (* anyconst *) reg [1:0] f_word;
    (* anyconst *) reg [1:0] f_byte;
    (* anyconst *) reg [4:0] f_count;
    reg [7:0]  f_reg;
    reg [31:0] f_counter;
    initial f_counter = 32'd0;
    always @(posedge clk) begin
        if (!rst_n) f_reg <= 8'd0;
        else if (wr && s_axi_awaddr[7:2] == {4'd1, f_word} && s_axi_wstrb[f_byte]) f_reg <= s_axi_wdata[8*f_byte +: 8];
        if (count_we && count_addr == f_count) f_counter <= count_data;
    end
    always @(posedge clk) if (f_past) begin
        assert (counters[f_count] == f_counter);
        if (rst_n) assert (words[32*f_word + 8*f_byte +: 8] == f_reg);
        if (rst_n && $past(rst_n && rd && s_axi_araddr[7:2] == {1'b1, f_count})) assert (s_axi_rdata == $past(f_counter));
    end
    // a call in one-shot mode, and two calls one after the other without a second write
    reg [1:0] f_calls;
    reg       f_wrote_twice, f_wrote, f_read_ctrl;
    always @(posedge clk) if (rd) f_read_ctrl <= rd_ctrl;
    always @(posedge clk)
        if (!rst_n) begin
            f_calls <= 2'd0;
            f_wrote <= 1'b0;
            f_wrote_twice <= 1'b0;
        end else begin
            if (done && f_calls != 2'd3) f_calls <= f_calls + 2'd1;
            if (wr_ctrl) begin f_wrote <= 1'b1; f_wrote_twice <= f_wrote; end
        end
    always @(posedge clk) if (f_past && rst_n) begin
        cover (f_calls == 2'd1 && idle && !start && !restart);
        cover (f_calls == 2'd2 && f_wrote && !f_wrote_twice);
        cover (s_axi_rvalid && f_read_ctrl && s_axi_rdata == 32'h0000008A);     // restart, ready, done; not idle
    end
`endif
endmodule
