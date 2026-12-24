// One convolution stage of the Stable Base Engine: a 3 x 3 window over the map of the stage before, a folded
// matrix-vector unit, and the map from sums to activations.
//
//   window    four lines of the input map in a memory of words of SIMD activations. A line is taken as soon as the
//             oldest of the four is no longer needed, and an output position begins as soon as its last input position is
//             there, so all stages work on a frame at the same time.
//   products  PE output channels at once, G weights each per cycle. With SPARSE a weight stands for four neighbouring
//             input channels and says in two bits which of them it takes (SIMD = 4 G); without, G = SIMD.
//   sums      9 CI / SIMD cycles for PE channels, CO / PE such folds for a position.
//   output    y = clamp((sum * M + B) >> SHIFT, LO, UP), R channels per cycle, channel by channel.
//
// Nothing stops the pipeline once a fold has begun: a fold begins only when the output queue has a place for all its
// results. The stage before is held back by s_ready alone, the stage behind holds this one back through the queue.
//
// Cycles per frame: (HI / STRIDE)**2 * (9 CI / SIMD) * (CO / PE).
`timescale 1ns / 1ps
`ifdef YOSYS
`define LUT_ROM "logic"
`else
`define LUT_ROM "distributed"
`endif
module accord_sbe_stage #(
    parameter integer HI     = 32,          // side of the input map, a multiple of 4, at most 32
    parameter integer CI     = 24,          // input channels
    parameter integer CO     = 48,          // output channels
    parameter integer STRIDE = 2,           // 1 or 2
    parameter integer BA     = 6,           // bits of an input activation
    parameter integer SA     = 0,           // 1: it is signed
    parameter integer BW     = 5,           // bits of a weight, signed
    parameter integer SPARSE = 1,           // 1: one weight for four input channels
    parameter integer G      = 2,           // weights per output channel and cycle
    parameter integer PE     = 16,          // output channels at once
    parameter integer BO     = 5,           // bits of an output activation
    parameter integer LO     = 0,           // its range
    parameter integer UP     = 31,
    parameter integer PIN    = 2,           // activations per beat of the input
    parameter integer R      = 1,           // activations per beat of the output
    parameter integer QAW    = 5,           // the output queue has 2**QAW beats
    parameter integer ACC    = 18,          // bits of a sum
    parameter integer MB     = 26,          // bits of M, unsigned
    parameter integer BB     = 47,          // bits of B, signed
    parameter integer SHIFT  = 30,
    parameter integer BRAM_LINES   = 1,     // where the memories go: 1 block RAM, 0 LUTs
    parameter integer BRAM_WEIGHTS = 1,
    parameter integer DSP          = 1,     // where the products go: 1 DSP blocks, 0 LUTs
    parameter         WEIGHTS = "weights.mem",
    parameter         REQUANT = "requant.mem"
) (
    input  wire                clk,
    input  wire                rst_n,
    input  wire [PIN*BA-1:0]   s_data,
    input  wire                s_valid,
    output wire                s_ready,
    output wire [R*BO-1:0]     m_data,
    output wire                m_valid,
    input  wire                m_ready
);
    localparam integer SIMD  = SPARSE != 0 ? 4 * G : G;
    localparam integer CF    = CI / SIMD;                       // words of a position
    localparam integer SF    = 9 * CF;                          // cycles of a fold
    localparam integer NF    = CO / PE;                         // folds of a position
    localparam integer HO    = HI / STRIDE;
    localparam integer BEATS = PE / R;                          // beats of a fold at the output
    localparam integer NB    = SIMD / PIN;                      // beats of a word at the input
    localparam integer FOLDS = (R << QAW) / PE;                 // folds the output queue holds
    localparam integer XW    = $clog2(HI);
    localparam integer CW    = CF > 1 ? $clog2(CF) : 1;
    localparam integer CA    = CF > 1 ? $clog2(CF) : 0;         // address bits for the words of a position
    localparam integer LAW   = 2 + XW + CA;                     // address of a word in the four lines
    localparam integer WAW   = $clog2(SF * NF);
    localparam integer IB    = SPARSE != 0 ? 2 : 0;
    localparam integer LW    = BW + IB;                         // a weight with its position
    localparam integer NW    = NF > 1 ? $clog2(NF) : 1;
    localparam integer FW    = $clog2(FOLDS + 1);
    localparam integer KW    = NB > 1 ? $clog2(NB) : 1;

    // ---------------------------------------------------------------------------------------- the four lines
    // Rows are counted modulo 16 over all frames; HI is a multiple of 4, so a row lies in line (row mod 4) in every frame.
    reg  [3:0]          w_row, old;                             // the row that comes in, and the oldest one still needed
    reg  [XW-1:0]       w_x;
    reg  [CW-1:0]       w_cf;
    reg  [KW-1:0]       w_k;
    reg                 open;                                   // there is a line for row w_row
    wire                take = s_valid & s_ready;
    wire                word_end = w_k == NB[KW-1:0] - 1'b1;
    wire                pos_end  = word_end & (w_cf == CF[CW-1:0] - 1'b1);
    wire                row_end  = pos_end & (&w_x);
    wire [3:0]          held = w_row - old;
    wire [SIMD*BA-1:0]  w_word;
    wire [LAW-1:0]      w_addr;
    assign s_ready = open;
    generate
        if (NB > 1) begin : gather
            reg [(NB-1)*PIN*BA-1:0] part;
            always @(posedge clk) if (take) part <= w_word[SIMD*BA-1:PIN*BA];
            assign w_word = {s_data, part};
        end else begin : direct
            assign w_word = s_data;
        end
        if (CF > 1) begin : many
            assign w_addr = {w_row[1:0], w_x, w_cf[CA-1:0]};
        end else begin : one
            assign w_addr = {w_row[1:0], w_x};
        end
    endgenerate
    always @(posedge clk) begin
        if (!rst_n) begin
            w_row <= 4'd0;
            w_x   <= {XW{1'b0}};
            w_cf  <= {CW{1'b0}};
            w_k   <= {KW{1'b0}};
            open  <= 1'b0;
        end else if (!open) begin
            open <= held < 4'd4;
        end else if (take) begin
            w_k <= word_end ? {KW{1'b0}} : w_k + 1'b1;
            if (word_end) w_cf <= pos_end ? {CW{1'b0}} : w_cf + 1'b1;
            if (pos_end)  w_x  <= w_x + 1'b1;
            if (row_end) begin
                w_row <= w_row + 4'd1;
                open  <= 1'b0;
            end
        end
    end

    // ---------------------------------------------------------------------------------------- which position comes next
    // y and x are the output position. In state PREP its window is worked out, in WAIT it is there or not, in GIVE its folds go
    // into a short queue, one per cycle, as long as the output queue has room for their results.
    localparam [1:0] PREP = 2'd0, WAIT = 2'd1, GIVE = 2'd2;
    localparam integer YW = $clog2(HO + 1);
    reg  [1:0]      state;
    reg  [YW-1:0]   y, x;
    reg  [NW-1:0]   nf;
    reg  [3:0]      base;                                       // the first row of this frame
    reg  [3:0]      need_row;                                   // the last input position of the window
    reg  [XW-1:0]   need_x;
    reg  [1:0]      line0;                                      // the line of the window's first row
    reg  [2:0]      rows_in, cols_in;                           // which rows and columns of the window lie in the map
    reg  [XW-1:0]   mid_x;                                      // its middle column
    reg  [2:0]      let_go;                                     // rows no later position needs
    reg  [FW-1:0]   folds_out;                                  // folds begun whose results are not all taken
    wire [XW-1:0]   xs;                                         // the input position in the middle of the window
    wire [3:0]      ys;
    /* verilator lint_off UNUSEDSIGNAL */
    wire [7:0]      x8 = {{(8-YW){1'b0}}, x}, y8 = {{(8-YW){1'b0}}, y};      // wide enough for every map
    /* verilator lint_on UNUSEDSIGNAL */
    generate
        if (STRIDE == 2) begin : two
            assign xs = {x8[XW-2:0], 1'b0};
            assign ys = {y8[2:0], 1'b0};
        end else begin : each
            assign xs = x8[XW-1:0];
            assign ys = y8[3:0];
        end
    endgenerate
    wire            y_last = y == HO[YW-1:0] - 1'b1, x_last = x == HO[YW-1:0] - 1'b1;
    wire            y_foot = STRIDE == 1 & y_last, x_foot = STRIDE == 1 & x_last;      // the window hangs over the edge
    wire [3:0]      lead  = w_row - need_row;                   // rows the writer is ahead, signed
    wire            there = lead == 4'd0 ? w_x > need_x : ~lead[3];
    wire            f_full, f_valid, f_take;
    wire            give  = state == GIVE & ~f_full & folds_out != FOLDS[FW-1:0];
    wire            nf_last = nf == NF[NW-1:0] - 1'b1;
    wire            fold_gone;
    always @(posedge clk) begin
        if (!rst_n) begin
            state <= PREP;
            y     <= {YW{1'b0}};
            x     <= {YW{1'b0}};
            nf    <= {NW{1'b0}};
            base  <= 4'd0;
        end else case (state)
            PREP: state <= WAIT;
            WAIT: if (there) state <= GIVE;
            default: if (give) begin
                nf <= nf_last ? {NW{1'b0}} : nf + 1'b1;
                if (nf_last) begin
                    state <= PREP;
                    x <= x_last ? {YW{1'b0}} : x + 1'b1;
                    if (x_last) y <= y_last ? {YW{1'b0}} : y + 1'b1;
                    if (x_last & y_last) base <= base + HI[3:0];
                end
            end
        endcase
        if (state == PREP) begin
            need_row <= base + ys + {3'd0, ~y_foot};
            need_x   <= xs + {{(XW-1){1'b0}}, ~x_foot};
            line0    <= base[1:0] + ys[1:0] - 2'd1;
            rows_in  <= {~y_foot, 1'b1, y != {YW{1'b0}}};
            cols_in  <= {~x_foot, 1'b1, x != {YW{1'b0}}};
            mid_x    <= xs;
            // from the top row of this window to the top row of the next one, or to the next frame
            let_go   <= !x_last ? 3'd0 : y_last ? (STRIDE == 2 ? 3'd3 : 3'd2) : (y == {YW{1'b0}} ? STRIDE[2:0] - 3'd1 : STRIDE[2:0]);
        end
        if (!rst_n) folds_out <= {FW{1'b0}};
        else        folds_out <= folds_out + {{(FW-1){1'b0}}, give} - {{(FW-1){1'b0}}, fold_gone};
    end

    // the queue of folds: two places
    localparam integer TW = 2 + 3 + 3 + XW + 3 + 1;
    wire [TW-1:0] t_in = {line0, rows_in, cols_in, mid_x, nf_last ? let_go : 3'd0, nf == {NW{1'b0}}};
    reg  [TW-1:0] t0, t1;
    reg  [1:0]    t_n;
    assign f_full  = t_n == 2'd2;
    assign f_valid = t_n != 2'd0;
    always @(posedge clk) begin
        if (!rst_n) t_n <= 2'd0;
        else        t_n <= t_n + {1'b0, give} - {1'b0, f_take};
        if (f_take | t_n == 2'd0)                            t0 <= t_n == 2'd2 ? t1 : t_in;
        if (give & (t_n == 2'd2 | (t_n == 2'd1 & ~f_take)))  t1 <= t_in;
    end
    wire [1:0]    t_line;
    wire [2:0]    t_rows, t_cols, t_go;
    wire [XW-1:0] t_x;
    wire          t_first;
    assign {t_line, t_rows, t_cols, t_x, t_go, t_first} = t0;

    // ---------------------------------------------------------------------------------------- the steps of a fold
    reg  [1:0]     ky, kx;
    reg  [CW-1:0]  cf;
    reg  [WAW-1:0] wa;                                          // where the weights of the next step lie
    wire           cf_last = cf == CF[CW-1:0] - 1'b1;
    wire           s_first = ky == 2'd0 & kx == 2'd0 & cf == {CW{1'b0}};
    wire           s_last  = ky == 2'd2 & kx == 2'd2 & cf_last;
    wire [WAW-1:0] wa_now  = s_first & t_first ? {WAW{1'b0}} : wa;
    assign f_take = f_valid & s_last;
    reg  [LAW-1:0] r_addr;
    reg  [WAW-1:0] w_at;
    wire [1:0]     r_line = t_line + ky;
    wire [XW-1:0]  r_x    = t_x + {{(XW-2){1'b0}}, kx} - {{(XW-1){1'b0}}, 1'b1};
    wire [LAW-1:0] r_next;
    generate
        if (CF > 1) begin : rmany
            assign r_next = {r_line, r_x, cf[CA-1:0]};
        end else begin : rone
            assign r_next = {r_line, r_x};
        end
    endgenerate
    localparam integer TREE = $clog2(G);
    localparam integer TLAT = (TREE + 1) / 2;                   // registers of the adder tree: after every second level
    localparam integer LAT  = 7 + TLAT;                         // from the address register to a finished sum
    reg  [LAT-1:0] v_p, first_p, last_p;                        // a step, the first and the last of its fold, stage by stage
    reg  [2:0]     pad_p;
    always @(posedge clk) begin
        if (!rst_n) begin
            ky  <= 2'd0;
            kx  <= 2'd0;
            cf  <= {CW{1'b0}};
            old <= 4'd0;
            v_p <= {LAT{1'b0}};
        end else begin
            if (f_valid) begin
                cf <= cf_last ? {CW{1'b0}} : cf + 1'b1;
                if (cf_last) begin
                    kx <= kx == 2'd2 ? 2'd0 : kx + 2'd1;
                    if (kx == 2'd2) ky <= ky == 2'd2 ? 2'd0 : ky + 2'd1;
                end
                if (s_last) old <= old + {1'b0, t_go};
            end
            v_p <= {v_p[LAT-2:0], f_valid};
        end
        if (f_valid) wa <= wa_now + 1'b1;
        r_addr  <= r_next;
        w_at    <= wa_now;
        first_p <= {first_p[LAT-2:0], s_first};
        last_p  <= {last_p[LAT-2:0], s_last};
        pad_p   <= {pad_p[1:0], ~(t_rows[ky] & t_cols[kx])};
    end

    // ---------------------------------------------------------------------------------------- the memories, two cycles each
    reg  [SIMD*BA-1:0]  l_q0, l_q;
    reg  [PE*G*LW-1:0]  m_q0, m_q;
    generate
        if (BRAM_LINES != 0) begin : lb
            (* ram_style = "block" *) reg [SIMD*BA-1:0] lines [0:(1<<LAW)-1];
            always @(posedge clk) begin
                if (take & word_end) lines[w_addr] <= w_word;
                l_q0 <= lines[r_addr];
            end
        end else begin : ld
            (* ram_style = "distributed" *) reg [SIMD*BA-1:0] lines [0:(1<<LAW)-1];
            always @(posedge clk) begin
                if (take & word_end) lines[w_addr] <= w_word;
                l_q0 <= lines[r_addr];
            end
        end
        if (BRAM_WEIGHTS != 0) begin : wb
            (* rom_style = "block" *) reg [PE*G*LW-1:0] rom [0:SF*NF-1];
            initial $readmemh(WEIGHTS, rom);
            always @(posedge clk) m_q0 <= rom[w_at];
        end else begin : wd
            (* rom_style = `LUT_ROM *) reg [PE*G*LW-1:0] rom [0:SF*NF-1];
            initial $readmemh(WEIGHTS, rom);
            always @(posedge clk) m_q0 <= rom[w_at];
        end
    endgenerate
    reg  [SIMD*BA-1:0]  act;                                    // zero outside the map
    reg  [PE*G*LW-1:0]  wgt;
    always @(posedge clk) begin
        l_q <= l_q0;
        m_q <= m_q0;
        act <= pad_p[2] ? {(SIMD*BA){1'b0}} : l_q;
        wgt <= m_q;
    end

    // ---------------------------------------------------------------------------------------- products and sums
    localparam integer PW = BW + BA + (SA != 0 ? 0 : 1);        // a product
    wire [PE*ACC-1:0] sums;
    genvar p, g;
    generate
        for (p = 0; p < PE; p = p + 1) begin : pe
            wire [G*PW-1:0] prod;
            for (g = 0; g < G; g = g + 1) begin : lane
                wire [LW-1:0] w = wgt[(p*G+g)*LW +: LW];
                reg  signed [BW-1:0] wq;
                reg  [BA-1:0]        aq;
                reg  signed [PW-1:0] pq;
                wire signed [(SA != 0 ? BA : BA + 1)-1:0] as;
                if (SPARSE != 0) begin : pick
                    wire [4*BA-1:0] four = act[4*g*BA +: 4*BA];
                    always @(posedge clk) aq <= four[w[BW +: 2]*BA +: BA];
                end else begin : own
                    always @(posedge clk) aq <= act[g*BA +: BA];
                end
                if (SA != 0) begin : sgn
                    assign as = aq;
                end else begin : uns
                    assign as = {1'b0, aq};
                end
                if (DSP != 0) begin : block
                    always @(posedge clk) pq <= wq * as;
                end else begin : logic_
                    (* use_dsp = "no" *) wire signed [PW-1:0] in_luts = wq * as;
                    always @(posedge clk) pq <= in_luts;
                end
                always @(posedge clk) wq <= w[BW-1:0];
                assign prod[g*PW +: PW] = pq;
            end
            wire signed [PW+TREE-1:0] total;
            accord_sbe_sum #(.N(G), .W(PW)) tree (.clk(clk), .x(prod), .y(total));
            reg signed [ACC-1:0] acc;
            always @(posedge clk) if (v_p[LAT-2]) acc <= (first_p[LAT-2] ? {ACC{1'b0}} : acc) + {{(ACC-PW-TREE){total[PW+TREE-1]}}, total};
            assign sums[p*ACC +: ACC] = acc;
        end
    endgenerate
    wire fold_done = v_p[LAT-1] & last_p[LAT-1];

    // ---------------------------------------------------------------------------------------- sums to activations
    localparam integer EW = BEATS > 1 ? $clog2(BEATS) : 1;
    localparam integer QW = CO / R > 1 ? $clog2(CO / R) : 1;
    localparam integer LAST_BEAT = CO / R - 1;
    reg  [PE*ACC-1:0]      hold;
    reg                    busy;
    reg  [EW-1:0]          left;
    reg  [QW-1:0]          ch;                                  // the beat of the position
    (* rom_style = `LUT_ROM *) reg [R*(MB+BB)-1:0] table_ [0:CO/R-1];
    initial $readmemh(REQUANT, table_);
    reg  [R*(MB+BB)-1:0]   t_q;
    reg  [R*ACC-1:0]       v_q;
    reg                    q_v;
    always @(posedge clk) begin
        if (!rst_n) begin
            busy <= 1'b0;
            ch   <= {QW{1'b0}};
            q_v  <= 1'b0;
            left <= {EW{1'b0}};
        end else begin
            if (fold_done) begin
                busy <= 1'b1;
                left <= {EW{1'b0}};
            end else if (busy) begin
                left <= left + 1'b1;
                if (left == BEATS[EW-1:0] - 1'b1) busy <= 1'b0;
            end
            if (busy) ch <= ch == LAST_BEAT[QW-1:0] ? {QW{1'b0}} : ch + 1'b1;
            q_v <= busy;
        end
        if (fold_done)  hold <= sums;
        else if (busy)  hold <= hold >> (R * ACC);
        t_q <= table_[ch];
        v_q <= hold[R*ACC-1:0];
    end
    wire [R*BO-1:0] y_out;
    wire [R-1:0]    y_v;
    genvar r;
    generate
        for (r = 0; r < R; r = r + 1) begin : rq
            accord_sbe_requant #(.ACC(ACC), .MB(MB), .BB(BB), .SHIFT(SHIFT), .BO(BO), .LO(LO), .UP(UP)) map (
                .clk(clk), .rst_n(rst_n), .valid(q_v), .sum(v_q[r*ACC +: ACC]), .mult(t_q[r*(MB+BB)+BB +: MB]), .bias(t_q[r*(MB+BB) +: BB]),
                .out(y_out[r*BO +: BO]), .out_valid(y_v[r]));
        end
    endgenerate

    // ---------------------------------------------------------------------------------------- the output queue
    wire             q_ready, unused_last;
    wire [QAW+1:0]   unused_level;
    accord_axis_fifo #(.AW(QAW), .DW(R * BO)) queue (
        .clk(clk), .rst_n(rst_n), .s_axis_tdata(y_out), .s_axis_tlast(1'b0), .s_axis_tvalid(&y_v), .s_axis_tready(q_ready),
        .m_axis_tdata(m_data), .m_axis_tlast(unused_last), .m_axis_tvalid(m_valid), .m_axis_tready(m_ready), .occupancy(unused_level));
    reg  [EW-1:0]    gone;                                      // beats of the oldest fold that have been taken
    wire             beat_gone = m_valid & m_ready;
    assign fold_gone = beat_gone & (gone == BEATS[EW-1:0] - 1'b1);
    always @(posedge clk) begin
        if (!rst_n)         gone <= {EW{1'b0}};
        else if (beat_gone) gone <= fold_gone ? {EW{1'b0}} : gone + 1'b1;
    end
`ifdef VERILATOR
    always @(posedge clk) if (rst_n) begin
        if (&y_v && !q_ready) begin
            $display("%m: a result finds no place in the output queue");
            $stop;
        end
        if (fold_done && busy && left != BEATS[EW-1:0] - 1'b1) begin
            $display("%m: a fold ends before the results of the one before are out");
            $stop;
        end
    end
`else
    wire unused_ready = q_ready;
`endif
endmodule
`undef LUT_ROM
