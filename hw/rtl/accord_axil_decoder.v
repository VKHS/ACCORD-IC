// One AXI4-Lite port for the three register blocks of the relation path, by address bits [9:8]:
//   0x000  the probe of the shell      0x100  the producer IP      0x200  the checker IP      0x300  nothing there
//
// The three slaves take one request at a time and answer in the next cycle. The decoder passes a request on only
// while no answer is waiting, so answers never meet and need no memory of who was asked. A request to the empty
// quarter is answered here: with zero, and DECERR.
`timescale 1ns / 1ps
module accord_axil_decoder (
    input  wire         clk,
    input  wire         rst_n,
    input  wire [9:0]   s_awaddr,
    input  wire         s_awvalid,
    output wire         s_awready,
    input  wire [31:0]  s_wdata,
    input  wire [3:0]   s_wstrb,
    input  wire         s_wvalid,
    output wire         s_wready,
    output wire [1:0]   s_bresp,
    output wire         s_bvalid,
    input  wire         s_bready,
    input  wire [9:0]   s_araddr,
    input  wire         s_arvalid,
    output wire         s_arready,
    output wire [31:0]  s_rdata,
    output wire [1:0]   s_rresp,
    output wire         s_rvalid,
    input  wire         s_rready,
    // the slaves: bit k and word k belong to block k
    output wire [7:0]   m_awaddr,
    output wire [2:0]   m_awvalid,
    input  wire [2:0]   m_awready,
    output wire [31:0]  m_wdata,
    output wire [3:0]   m_wstrb,
    output wire [2:0]   m_wvalid,
    input  wire [2:0]   m_bvalid,
    output wire         m_bready,
    output wire [7:0]   m_araddr,
    output wire [2:0]   m_arvalid,
    input  wire [2:0]   m_arready,
    input  wire [95:0]  m_rdata,
    input  wire [2:0]   m_rvalid,
    output wire         m_rready
);
    reg  none_b, none_r;                                  // an answer of this block itself is waiting
    wire write_open = ~(|m_bvalid | none_b) & s_awvalid & s_wvalid;
    wire read_open  = ~(|m_rvalid | none_r) & s_arvalid;
    wire [3:0] wsel = 4'd1 << s_awaddr[9:8], rsel = 4'd1 << s_araddr[9:8];
    assign m_awaddr  = s_awaddr[7:0];
    assign m_wdata   = s_wdata;
    assign m_wstrb   = s_wstrb;
    assign m_araddr  = s_araddr[7:0];
    assign m_awvalid = wsel[2:0] & {3{write_open}};
    assign m_wvalid  = m_awvalid;
    assign m_arvalid = rsel[2:0] & {3{read_open}};
    assign s_awready = |(m_awvalid & m_awready) | (write_open & wsel[3]);
    assign s_wready  = s_awready;
    assign s_arready = |(m_arvalid & m_arready) | (read_open & rsel[3]);
    assign s_bvalid  = |m_bvalid | none_b;
    assign s_bresp   = none_b ? 2'b11 : 2'b00;
    assign s_rvalid  = |m_rvalid | none_r;
    assign s_rresp   = none_r ? 2'b11 : 2'b00;
    assign s_rdata   = ({32{m_rvalid[0]}} & m_rdata[31:0]) | ({32{m_rvalid[1]}} & m_rdata[63:32])
                       | ({32{m_rvalid[2]}} & m_rdata[95:64]);
    assign m_bready  = s_bready;
    assign m_rready  = s_rready;
    always @(posedge clk) begin
        if (!rst_n) begin
            none_b <= 1'b0;
            none_r <= 1'b0;
        end else begin
            none_b <= (write_open & wsel[3]) | (none_b & ~s_bready);
            none_r <= (read_open & rsel[3]) | (none_r & ~s_rready);
        end
    end

`ifdef FORMAL
    // The slaves as the shell's probe and the register blocks of the IPs behave: a request is taken when it is there
    // and no answer waits, the answer is valid in the next cycle and stays until it is taken.
    reg f_past = 1'b0;
    always @(posedge clk) f_past <= 1'b1;
    initial assume (!rst_n);
    reg [2:0] f_b, f_r;
    (* anyseq *) wire [95:0] f_data;
    reg [95:0] f_rdata;
    genvar k;
    generate for (k = 0; k < 3; k = k + 1) begin : slave
        always @(posedge clk)
            if (!rst_n) begin
                f_b[k] <= 1'b0;
                f_r[k] <= 1'b0;
            end else begin
                f_b[k] <= (m_awvalid[k] & m_wvalid[k] & ~f_b[k]) | (f_b[k] & ~m_bready);
                f_r[k] <= (m_arvalid[k] & ~f_r[k]) | (f_r[k] & ~m_rready);
                if (m_arvalid[k] & ~f_r[k]) f_rdata[32*k +: 32] <= f_data[32*k +: 32];
            end
    end endgenerate
    always @(*) begin
        assume (m_awready == (m_awvalid & m_wvalid & ~f_b));
        assume (m_arready == (m_arvalid & ~f_r));
        assume (m_bvalid == f_b && m_rvalid == f_r && m_rdata == f_rdata);
    end
    always @(posedge clk) if (f_past && $past(rst_n) && rst_n) begin
        if ($past(s_awvalid && !s_awready)) assume (s_awvalid && $stable(s_awaddr));
        if ($past(s_wvalid && !s_wready))   assume (s_wvalid && $stable(s_wdata) && $stable(s_wstrb));
        if ($past(s_arvalid && !s_arready)) assume (s_arvalid && $stable(s_araddr));
    end
    // which block was asked last, and with what it answers
    reg [1:0] f_wto, f_rto;
    always @(posedge clk) begin
        if (s_awvalid && s_awready) f_wto <= s_awaddr[9:8];
        if (s_arvalid && s_arready) f_rto <= s_araddr[9:8];
    end
    always @(posedge clk) if (f_past && rst_n) begin
        // at most one answer at a time, and it is the one of the block that was asked
        assert ((f_b & (f_b - 3'd1)) == 3'd0 && !(none_b && |f_b));
        assert ((f_r & (f_r - 3'd1)) == 3'd0 && !(none_r && |f_r));
        if (s_bvalid) assert (f_wto == 2'd3 ? none_b : f_b[f_wto]);
        if (s_rvalid) assert (f_rto == 2'd3 ? none_r : f_r[f_rto]);
        if (s_rvalid) assert (s_rdata == (f_rto == 2'd3 ? 32'd0 : f_rdata[32*f_rto +: 32]));
        if (s_rvalid) assert ((s_rresp == 2'b11) == (f_rto == 2'd3));
        // no request reaches a block that was not addressed
        assert (!(m_awvalid & ~wsel[2:0]) && !(m_arvalid & ~rsel[2:0]));
        if ($past(rst_n)) begin
            if ($past(s_awvalid && s_awready)) assert (s_bvalid);
            if ($past(s_arvalid && s_arready)) assert (s_rvalid);
            if ($past(s_bvalid && !s_bready))  assert (s_bvalid && $stable(s_bresp));
            if ($past(s_rvalid && !s_rready))  assert (s_rvalid && $stable(s_rdata) && $stable(s_rresp));
        end
        cover (s_rvalid && f_rto == 2'd2 && s_rdata != 32'd0);
        cover (s_bvalid && f_wto == 2'd1);
        cover (s_rvalid && s_rresp == 2'b11);
    end
`endif
endmodule
