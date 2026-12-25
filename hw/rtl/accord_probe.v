// Probe of the relation-path shell: what the PS can read about queues, frame latency and the payload buffer.
//
// The probe only observes. It has no output into the data path; the PS reads it over AXI4-Lite. It records
// the quantities the paper reports for its queues and tails (Fig. 1: depth and maximum occupancy of every
// queue; latency of a frame against T_max), so that a board run can state them for this design.
// The time of a frame is taken into a register when the frame retires and recorded one cycle later, so that
// the statistics put no logic behind the timer's counters.
//
// Registers (byte offsets, 32 bits each, read-only unless noted):
//   0x00  ID            0x41435244 ("ACRD"). A write to this address clears the statistics below.
//   0x04  VERSION       [7:0] register-map version, [15:8] log2 of the histogram bin width in cycles,
//                       [23:16] number of histogram bins
//   0x08  RETIRED       frames that have left the gate since reset (not cleared)
//   0x0C  IN_SYSTEM     [15:0] frames in the system now, [16] expired now, [17] timer overflow
//   0x10  MAX_IN_SYSTEM most frames in the system at once
//   0x14  EXPIRED       times `expired` rose
//   0x18  LAST_AGE      cycles the last retired frame spent in the system
//   0x1C  MAX_AGE       the largest such value
//   0x20  PAYLOAD_WR    words written through the write port of the payload buffer
//   0x24  PAYLOAD_RD    words read through its read port
//   0x28  OCC_BASE      [15:0] words in the Base FIFO now, [31:16] most words at once
//   0x2C  OCC_EVIDENCE  the same for the evidence queue
//   0x30  OCC_WITNESS   the same for the witness queue
//   0x34  OCC_OUT       the same for the output queue
//   0x38  OCC_FRAME     the same for the tap in front of the producer IP
//   0x3C  PASSED_OVER   frames the tap had no room for since reset (not cleared): the producer never saw them
//   0x40 + 4 k          HIST[k], k = 0 .. 31: frames whose time in the system was in
//                       [k, k + 1) * 2**HIST_SHIFT cycles; the last bin also takes everything above
`timescale 1ns / 1ps
module accord_probe #(
    parameter integer OW         = 12,      // width of the occupancy inputs
    parameter integer HIST_SHIFT = 12       // a histogram bin is 2**HIST_SHIFT cycles wide
) (
    input  wire          clk,
    input  wire          rst_n,
    // observed
    input  wire [OW-1:0] occ_base,
    input  wire [OW-1:0] occ_evidence,
    input  wire [OW-1:0] occ_witness,
    input  wire [OW-1:0] occ_out,
    input  wire [OW-1:0] occ_frame,
    input  wire [31:0]   passed_over,
    input  wire [31:0]   frames,
    input  wire [31:0]   retired,
    input  wire [31:0]   elapsed,
    input  wire          expired,
    input  wire          overflow,
    input  wire          retire_strobe,
    input  wire          payload_write,
    input  wire          payload_read,
    // AXI4-Lite slave
    input  wire [7:0]    s_axi_awaddr,
    input  wire          s_axi_awvalid,
    output wire          s_axi_awready,
    input  wire [31:0]   s_axi_wdata,
    input  wire [3:0]    s_axi_wstrb,
    input  wire          s_axi_wvalid,
    output wire          s_axi_wready,
    output wire [1:0]    s_axi_bresp,
    output reg           s_axi_bvalid,
    input  wire          s_axi_bready,
    input  wire [7:0]    s_axi_araddr,
    input  wire          s_axi_arvalid,
    output wire          s_axi_arready,
    output reg  [31:0]   s_axi_rdata,
    output wire [1:0]    s_axi_rresp,
    output reg           s_axi_rvalid,
    input  wire          s_axi_rready
);
    localparam [31:0] ID      = 32'h41435244;
    localparam [7:0]  VERSION = 8'd2;
    localparam integer BINS   = 32;
    localparam [7:0]  BINS8   = 8'd32;
    wire [7:0] shift8 = HIST_SHIFT[7:0];

    // ---------------------------------------------------------------------------------------- AXI4-Lite
    // One write and one read at a time. A write is taken when its address and its data are both there.
    wire wr = s_axi_awvalid & s_axi_wvalid & ~s_axi_bvalid;
    wire rd = s_axi_arvalid & ~s_axi_rvalid;
    assign s_axi_awready = wr;
    assign s_axi_wready  = wr;
    assign s_axi_arready = rd;
    assign s_axi_bresp   = 2'b00;
    assign s_axi_rresp   = 2'b00;
    wire clear = wr & (s_axi_awaddr[7:2] == 6'd0);

    // ---------------------------------------------------------------------------------------- statistics
    reg [15:0] max_frames;
    reg [31:0] expired_events, last_age, max_age, payload_wr, payload_rd;
    reg [15:0] max_base, max_evidence, max_witness, max_out, max_frame;
    reg [31:0] hist [0:BINS-1];        // a small memory without reset: a bin counts only once it is in `used`
    reg [BINS-1:0] used;               // bins written since the last clear; any other bin reads as zero
    reg        expired_q;
    reg        left;                   // a frame retired in the cycle before ...
    reg [31:0] age;                    // ... after this many cycles in the system

    wire [15:0] now_base     = {{(16-OW){1'b0}}, occ_base};
    wire [15:0] now_evidence = {{(16-OW){1'b0}}, occ_evidence};
    wire [15:0] now_witness  = {{(16-OW){1'b0}}, occ_witness};
    wire [15:0] now_out      = {{(16-OW){1'b0}}, occ_out};
    wire [15:0] now_frame    = {{(16-OW){1'b0}}, occ_frame};
    wire [31:0] bin_wide     = age >> HIST_SHIFT;
    wire [4:0]  bin          = (bin_wide > 32'd31) ? 5'd31 : bin_wide[4:0];
    wire [31:0] hist_bin     = used[bin] ? hist[bin] : 32'd0;

    always @(posedge clk) begin
        left <= rst_n & ~clear & retire_strobe;
        age  <= elapsed;
    end

    always @(posedge clk)
        if (rst_n && !clear && left) hist[bin] <= hist_bin + 32'd1;

    always @(posedge clk) begin
        if (!rst_n || clear) begin
            max_frames     <= 16'd0;
            expired_events <= 32'd0;
            last_age       <= 32'd0;
            max_age        <= 32'd0;
            payload_wr     <= 32'd0;
            payload_rd     <= 32'd0;
            max_base       <= 16'd0;
            max_evidence   <= 16'd0;
            max_witness    <= 16'd0;
            max_out        <= 16'd0;
            max_frame      <= 16'd0;
            used           <= {BINS{1'b0}};
        end else begin
            if (frames[15:0] > max_frames) max_frames <= frames[15:0];
            if (expired & ~expired_q)      expired_events <= expired_events + 32'd1;
            if (left) begin
                last_age  <= age;
                if (age > max_age) max_age <= age;
                used[bin] <= 1'b1;
            end
            if (payload_write) payload_wr <= payload_wr + 32'd1;
            if (payload_read)  payload_rd <= payload_rd + 32'd1;
            if (now_base     > max_base)     max_base     <= now_base;
            if (now_evidence > max_evidence) max_evidence <= now_evidence;
            if (now_witness  > max_witness)  max_witness  <= now_witness;
            if (now_out      > max_out)      max_out      <= now_out;
            if (now_frame    > max_frame)    max_frame    <= now_frame;
        end
    end
    always @(posedge clk) expired_q <= rst_n & expired;

    // ---------------------------------------------------------------------------------------- read
    reg  [31:0] value;
    wire [5:0]  word = s_axi_araddr[7:2];
    wire [5:0]  hidx = word - 6'd16;
    wire [31:0] hist_word = used[hidx[4:0]] ? hist[hidx[4:0]] : 32'd0;
    always @(*) begin
        value = 32'd0;
        if (word < 6'd16) begin
            case (word[3:0])
                4'h0: value = ID;
                4'h1: value = {8'd0, BINS8, shift8, VERSION};
                4'h2: value = retired;
                4'h3: value = {14'd0, overflow, expired, frames[15:0]};
                4'h4: value = {16'd0, max_frames};
                4'h5: value = expired_events;
                4'h6: value = last_age;
                4'h7: value = max_age;
                4'h8: value = payload_wr;
                4'h9: value = payload_rd;
                4'hA: value = {max_base, now_base};
                4'hB: value = {max_evidence, now_evidence};
                4'hC: value = {max_witness, now_witness};
                4'hD: value = {max_out, now_out};
                4'hE: value = {max_frame, now_frame};
                default: value = passed_over;
            endcase
        end else if (word < 6'd48) begin
            value = hist_word;
        end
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
    // Proved by hw/formal/probe.sby: the two response channels keep their response until it is taken, and a
    // response follows every request and only a request.
    reg f_past;
    initial f_past = 1'b0;
    always @(posedge clk) f_past <= 1'b1;
    always @(*) if (!f_past) assume (!rst_n);

    always @(posedge clk) if (f_past && $past(rst_n) && rst_n) begin
        if ($past(s_axi_bvalid && !s_axi_bready)) assert (s_axi_bvalid);
        if ($past(s_axi_rvalid && !s_axi_rready)) assert (s_axi_rvalid && $stable(s_axi_rdata));
        if ($rose(s_axi_bvalid)) assert ($past(wr));
        if ($rose(s_axi_rvalid)) assert ($past(rd));
        if ($past(wr)) assert (s_axi_bvalid);
        if ($past(rd)) assert (s_axi_rvalid);
    end
    // The maxima follow their inputs. One arbitrary histogram bin is followed: with the frame that is just being
    // recorded, it has counted the retirements whose time in the system falls into it, and no others.
    (* anyconst *) reg [4:0] f_bin;
    reg [31:0] f_count;
    wire       f_hit = retire_strobe & ((f_bin == 5'd31) ? (elapsed >> HIST_SHIFT) >= 32'd31
                                                         : (elapsed >> HIST_SHIFT) == {27'd0, f_bin});
    always @(posedge clk)
        if (!rst_n || clear) f_count <= 32'd0;
        else if (f_hit)      f_count <= f_count + 32'd1;
    reg f_cleared;
    always @(posedge clk)
        if (!rst_n)                        f_cleared <= 1'b0;
        else if (clear && f_count != 32'd0) f_cleared <= 1'b1;
    always @(posedge clk) if (f_past && rst_n) begin
        assert (max_age >= last_age);
        assert ((used[f_bin] ? hist[f_bin] : 32'd0) + {31'd0, left & (bin == f_bin)} == f_count);
        if ($past(rst_n && !clear)) begin
            assert (max_base >= $past(now_base) && max_evidence >= $past(now_evidence));
            assert (max_witness >= $past(now_witness) && max_out >= $past(now_out) && max_frame >= $past(now_frame));
            assert (max_frames >= $past(frames[15:0]));
        end
        cover (s_axi_rvalid && s_axi_rdata == ID);
        cover (f_count == 32'd2 && f_bin == 5'd1);
        cover (f_cleared && f_count == 32'd1);            // a bin that was cleared counts again, from zero
    end
`endif
endmodule
