// The back of the base engine: the lattice goes out as it is made, and the classifier works on the sums of its tokens.
//
//   m_frame   for the producer IP: header, the lattice, four entries per word, then a copy of the logits. Nothing holds this
//             stream back: whoever listens takes the words or loses them (accord_frame_tap.v), so the speculative
//             layer cannot reach the base path through it.
//   m_base    for the checker IP: header and logits, once per frame.
//
// The sum of a channel over the tokens is final with the last token. From then on the classifier uses it: one channel after
// the other, HPE classes at once. When the last channel has come it is done a few cycles later.
`timescale 1ns / 1ps
module accord_sbe_head #(
    parameter integer N    = 16,            // tokens
    parameter integer D    = 128,           // entries of a token, a multiple of 4
    parameter integer NCLS = 10,            // classes
    parameter integer HPE  = 10,            // classes at once; divides NCLS
    parameter integer BW   = 6,             // bits of a weight
    parameter integer PM   = 1,             // sum of a channel -> byte: (sum * PM + PB) >> PS
    parameter integer PS   = 16,
    parameter [46:0]  PB   = 47'd0,
    parameter integer ZM   = 1,             // sum of a class -> logit
    parameter integer ZS   = 16,
    parameter [46:0]  ZB   = 47'd0,
    parameter integer QAW  = 5,             // the queue of the base stream; 2**QAW >= NCLS + 1
    parameter         WEIGHTS = "head.mem"
) (
    input  wire        clk,
    input  wire        rst_n,
    input  wire [31:0] head,                // the header of the oldest frame in the engine
    input  wire        head_valid,
    output wire        head_ready,
    input  wire [7:0]  s_data,              // the lattice, entry by entry
    input  wire        s_valid,
    output wire        s_ready,
    output reg  [31:0] m_frame_tdata,
    output reg         m_frame_tlast,
    output reg         m_frame_tvalid,
    output wire [31:0] m_base_tdata,
    output wire        m_base_tlast,
    output wire        m_base_tvalid,
    input  wire        m_base_tready
);
    localparam integer NH = NCLS / HPE;                         // steps of the classifier per channel
    localparam integer DW = $clog2(D);
    localparam integer IW = $clog2(N);
    localparam integer SW = 8 + IW;                             // a sum over the tokens
    localparam integer HW = NH > 1 ? $clog2(NH) : 1;
    localparam integer AW = 8 + BW + DW;                        // a sum of the classifier
    localparam integer WAW = $clog2(D * NH);
    localparam integer LAST_W = D * NH - 1;
    localparam integer CW = $clog2(NCLS + 1);

    // ---------------------------------------------------------------------------------------- the lattice comes in
    reg             begun;                                      // the header of this frame is out
    reg  [IW-1:0]   token;
    reg  [DW-1:0]   entry;
    reg             all_in;                                     // the lattice is complete, the logits are not yet out
    wire            take = s_valid & s_ready;
    wire            entry_last = &entry, token_last = token == N[IW-1:0] - 1'b1;
    wire            sent;                                       // the logits of the frame are out
    assign s_ready    = begun & ~all_in;
    assign head_ready = ~begun & head_valid & ~all_in & s_valid;
    reg  [31:0]     name;                                       // the header of the frame in work
    reg  [23:0]     low;
    reg  signed [SW-1:0] sum [0:D-1];
    reg  signed [SW-1:0] was;
    reg  [7:0]      now;
    reg  [DW-1:0]   at;
    reg             put, fresh, final_;
    always @(posedge clk) begin
        if (!rst_n) begin
            begun  <= 1'b0;
            token  <= {IW{1'b0}};
            entry  <= {DW{1'b0}};
            all_in <= 1'b0;
            put    <= 1'b0;
        end else begin
            if (head_ready) begun <= 1'b1;
            if (take) begin
                entry <= entry + 1'b1;
                if (entry_last) token <= token_last ? {IW{1'b0}} : token + 1'b1;
                if (entry_last & token_last) begin
                    all_in <= 1'b1;
                    begun  <= 1'b0;
                end
            end
            if (sent) all_in <= 1'b0;
            put <= take;
        end
        if (head_ready) name <= head;
        if (take) low <= {s_data, low[23:8]};
        was    <= sum[entry];
        now    <= s_data;
        at     <= entry;
        fresh  <= token == {IW{1'b0}};
        final_ <= token_last;
        if (put) sum[at] <= (fresh ? {SW{1'b0}} : was) + {{(SW-8){now[7]}}, now};
    end

    // ---------------------------------------------------------------------------------------- the classifier
    reg  [DW:0]     got;                                        // channels whose sum is final
    reg  [DW:0]     d;                                          // the channel in work
    reg  [HW-1:0]   h;
    reg  [WAW-1:0]  wa;
    wire            step   = d != got;
    wire            h_last = h == NH[HW-1:0] - 1'b1;
    localparam integer LAT = 6;                                 // from the sum to the product
    reg  [LAT:0]    v, clear, over;
    reg  [HW-1:0]   h_p [0:LAT];
    reg  signed [SW-1:0] picked;
    wire signed [7:0]    q;
    wire            q_unused;
    accord_sbe_requant #(.ACC(SW), .MB(26), .BB(47), .SHIFT(PS), .BO(8), .LO(-128), .UP(127)) pool (
        .clk(clk), .rst_n(rst_n), .valid(v[0]), .sum(picked), .mult(PM[25:0]), .bias(PB), .out(q), .out_valid(q_unused));
    reg  [HPE*BW-1:0] rom [0:D*NH-1];
    initial $readmemh(WEIGHTS, rom);
    reg  [WAW-1:0]    wa_p [0:3];
    reg  [HPE*BW-1:0] w_q;
    integer i;
    always @(posedge clk) begin
        if (!rst_n) begin
            got <= {(DW+1){1'b0}};
            d   <= {(DW+1){1'b0}};
            h   <= {HW{1'b0}};
            wa  <= {WAW{1'b0}};
            v   <= {(LAT+1){1'b0}};
        end else begin
            if (put & final_)  got <= got + 1'b1;               // the sum is written in this cycle, and read in a later one
            else if (sent)     got <= {(DW+1){1'b0}};
            if (sent)          d <= {(DW+1){1'b0}};
            else if (step) begin
                h  <= h_last ? {HW{1'b0}} : h + 1'b1;
                wa <= wa == LAST_W[WAW-1:0] ? {WAW{1'b0}} : wa + 1'b1;
                if (h_last) d <= d + 1'b1;
            end
            v <= {v[LAT-1:0], step};
        end
        picked  <= sum[d[DW-1:0]];
        clear   <= {clear[LAT-1:0], d == {(DW+1){1'b0}}};
        over    <= {over[LAT-1:0], h_last & (&d[DW-1:0])};
        h_p[0]  <= h;
        wa_p[0] <= wa;
        for (i = 1; i <= LAT; i = i + 1) h_p[i] <= h_p[i-1];
        for (i = 1; i <= 3; i = i + 1)   wa_p[i] <= wa_p[i-1];
        w_q <= rom[wa_p[3]];
    end
    // v[0]: picked   v[4]: q and w_q   v[5]: product   v[6]: the sum takes it
    wire [HPE*AW-1:0] row;
    reg  [HW-1:0]     r_h;                                      // the row that goes out
    genvar p;
    generate
        for (p = 0; p < HPE; p = p + 1) begin : cls
            reg  signed [BW-1:0]   w0;
            reg  signed [7:0]      q0;
            reg  signed [BW+7:0]   m;
            reg  signed [AW-1:0]   acc [0:NH-1];
            wire signed [AW-1:0]   prior = clear[LAT] ? {AW{1'b0}} : acc[h_p[LAT]];
            always @(posedge clk) begin
                w0 <= w_q[p*BW +: BW];
                q0 <= q;
                m  <= w0 * q0;
                if (v[LAT]) acc[h_p[LAT]] <= prior + {{(AW-BW-8){m[BW+7]}}, m};
            end
            assign row[p*AW +: AW] = acc[r_h];
        end
    endgenerate

    // ---------------------------------------------------------------------------------------- the logits go out
    localparam [1:0] REST = 2'd0, HEAD = 2'd1, LOGITS = 2'd2, WAITING = 2'd3;
    reg  [1:0]         state;
    reg  [CW-1:0]      c;                                       // logits begun
    reg  [CW-1:0]      p_at;
    reg  [HPE*AW-1:0]  hold;
    reg                pushing;
    wire signed [31:0] z;
    wire               z_valid;
    reg  [CW-1:0]      z_n;                                     // logits out
    wire               z_last = z_n == NCLS[CW-1:0] - 1'b1;
    wire               q_ready;
    wire [QAW+1:0]     level;
    accord_sbe_requant #(.ACC(AW), .MB(17), .BB(47), .SHIFT(ZS), .BO(32), .LO(-32'sh7fffffff), .UP(32'sh7fffffff)) scale (
        .clk(clk), .rst_n(rst_n), .valid(pushing), .sum(hold[AW-1:0]), .mult(ZM[16:0]), .bias(ZB), .out(z), .out_valid(z_valid));
    wire               heading = state == HEAD & level == {(QAW+2){1'b0}};      // the packet before has left the queue
    accord_axis_fifo #(.AW(QAW), .DW(32)) queue (
        .clk(clk), .rst_n(rst_n), .s_axis_tdata(heading ? name : z), .s_axis_tlast(z_valid & z_last), .s_axis_tvalid(heading | z_valid),
        .s_axis_tready(q_ready), .m_axis_tdata(m_base_tdata), .m_axis_tlast(m_base_tlast), .m_axis_tvalid(m_base_tvalid),
        .m_axis_tready(m_base_tready), .occupancy(level));
    assign sent = z_valid & z_last;
    wire   more = c != NCLS[CW-1:0];
    always @(posedge clk) begin
        if (!rst_n) begin
            state   <= REST;
            pushing <= 1'b0;
            z_n     <= {CW{1'b0}};
        end else begin
            pushing <= 1'b0;
            case (state)
                REST:    if (v[LAT] & over[LAT]) state <= HEAD;
                HEAD:    if (heading) state <= LOGITS;
                LOGITS: begin
                    pushing <= more;
                    if (!more) state <= WAITING;
                end
                default: if (sent) state <= REST;
            endcase
            if (z_valid) z_n <= z_last ? {CW{1'b0}} : z_n + 1'b1;
        end
        if (state == HEAD) begin
            c    <= {CW{1'b0}};
            p_at <= {CW{1'b0}};
            r_h  <= {HW{1'b0}};
        end else if (state == LOGITS & more) begin
            c    <= c + 1'b1;
            p_at <= p_at == HPE[CW-1:0] - 1'b1 ? {CW{1'b0}} : p_at + 1'b1;
            if (p_at == HPE[CW-1:0] - 1'b1) r_h <= r_h + 1'b1;
        end
        if (p_at == {CW{1'b0}}) hold <= row;
        else                    hold <= hold >> AW;
    end

    // ---------------------------------------------------------------------------------------- the producer's copy
    always @(posedge clk) begin
        if (!rst_n) m_frame_tvalid <= 1'b0;
        else        m_frame_tvalid <= head_ready | (take & (entry[1:0] == 2'd3)) | z_valid;
        m_frame_tdata <= head_ready ? head : z_valid ? z : {s_data, low};
        m_frame_tlast <= z_valid & z_last;
    end
`ifdef VERILATOR
    always @(posedge clk) if (rst_n && (heading || z_valid) && !q_ready) begin
        $display("%m: a word of the base packet finds no place");
        $stop;
    end
`else
    wire unused_ready = q_ready;
`endif
endmodule
