// Simulation top of hw/path for hostile producers: the shell and the checker IP as in hw/rtl/accord_path.v, and in place
// of the producer IP the pins it would hold: the evidence and witness streams and the write port of the payload
// buffer. The bench drives them with whatever it likes; the trusted side is the RTL of the design.
`timescale 1ns / 1ps
module gate_tb #(
    parameter integer AW_BASE = 6, AW_FRAME = 11, AW_EVIDENCE = 11, AW_WITNESS = 8, AW_OUT = 6, AW_PAYLOAD = 9,
    parameter integer T_MAX = 80000, T_GUARD = 2032, ENTER_WORDS = 11, FRAME_WORDS = 523, FRAME_DROP = 0, OUT_WORDS = 12, TIMER_DEPTH = 8, HIST_SHIFT = 12
) (
    input  wire        clk, rst_n, fault_in,
    input  wire [31:0] s_base_tdata,     input  wire s_base_tlast, s_base_tvalid,         output wire s_base_tready,
    input  wire [31:0] s_evidence_tdata, input  wire s_evidence_tlast, s_evidence_tvalid, output wire s_evidence_tready,
    input  wire [31:0] s_witness_tdata,  input  wire s_witness_tlast, s_witness_tvalid,   output wire s_witness_tready,
    input  wire [31:0] pa_addr, pa_din,  input  wire pa_en,
    output wire [31:0] m_out_tdata,      output wire m_out_tlast, m_out_tvalid,           input  wire m_out_tready,
    input  wire [9:0]  s_axi_awaddr,  input  wire s_axi_awvalid, output wire s_axi_awready,
    input  wire [31:0] s_axi_wdata,   input  wire s_axi_wvalid,  output wire s_axi_wready,
    output wire [1:0]  s_axi_bresp,   output wire s_axi_bvalid,  input  wire s_axi_bready,
    input  wire [9:0]  s_axi_araddr,  input  wire s_axi_arvalid, output wire s_axi_arready,
    output wire [31:0] s_axi_rdata,   output wire [1:0] s_axi_rresp, output wire s_axi_rvalid, input wire s_axi_rready,
    output wire        ev_base, ev_frame, ev_evidence_in, ev_witness_in, ev_evidence, ev_witness, ev_write, ev_read, ev_out, ev_expired,
    output wire [31:0] ev_addr, ev_retired,
    input  wire        poke_en, input wire [15:0] poke_addr, input wire [31:0] poke_bits
);
    wire [7:0]  ctl_awaddr, ctl_araddr;
    wire [31:0] ctl_wdata, sb_tdata, se_tdata, sw_tdata, co_tdata, pb_addr, pb_dout, retired;
    wire [3:0]  ctl_wstrb;
    wire        ctl_bready, ctl_rready, expired, pb_en;
    wire        sb_tlast, sb_tvalid, sb_tready, se_tlast, se_tvalid, se_tready, sw_tlast, sw_tvalid, sw_tready, co_tlast, co_tvalid, co_tready;
    wire [2:0]  ctl_awvalid, ctl_awready, ctl_wvalid, ctl_wready, ctl_bvalid, ctl_arvalid, ctl_arready, ctl_rvalid;
    wire [95:0] ctl_rdata;
    wire [5:0]  ctl_bresp, ctl_rresp;
    wire [31:0] unused, unused_word;
    wire [2:0]  unused_frame;
    accord_axil_decoder control (
        .clk(clk), .rst_n(rst_n), .s_awaddr(s_axi_awaddr), .s_awvalid(s_axi_awvalid), .s_awready(s_axi_awready), .s_wdata(s_axi_wdata),
        .s_wstrb(4'hF), .s_wvalid(s_axi_wvalid), .s_wready(s_axi_wready), .s_bresp(s_axi_bresp), .s_bvalid(s_axi_bvalid), .s_bready(s_axi_bready),
        .s_araddr(s_axi_araddr), .s_arvalid(s_axi_arvalid), .s_arready(s_axi_arready), .s_rdata(s_axi_rdata), .s_rresp(s_axi_rresp),
        .s_rvalid(s_axi_rvalid), .s_rready(s_axi_rready),
        .m_awaddr(ctl_awaddr), .m_awvalid(ctl_awvalid), .m_awready(ctl_awready), .m_wdata(ctl_wdata), .m_wstrb(ctl_wstrb),
        .m_wvalid(ctl_wvalid), .m_bvalid(ctl_bvalid), .m_bready(ctl_bready), .m_araddr(ctl_araddr), .m_arvalid(ctl_arvalid),
        .m_arready(ctl_arready), .m_rdata(ctl_rdata), .m_rvalid(ctl_rvalid), .m_rready(ctl_rready));
    assign ctl_awready[1] = ctl_awvalid[1];              // there is no producer IP: its registers take and read nothing
    assign ctl_arready[1] = ctl_arvalid[1];
    reg none_b = 1'b0, none_r = 1'b0;
    always @(posedge clk) begin
        none_b <= rst_n & (ctl_awvalid[1] | (none_b & ~ctl_bready));
        none_r <= rst_n & (ctl_arvalid[1] | (none_r & ~ctl_rready));
    end
    assign ctl_bvalid[1] = none_b;
    assign ctl_rvalid[1] = none_r;
    assign ctl_rdata[63:32] = 32'd0;
    accord_pl_shell #(
        .AW_BASE(AW_BASE), .AW_FRAME(AW_FRAME), .AW_EVIDENCE(AW_EVIDENCE), .AW_WITNESS(AW_WITNESS), .AW_OUT(AW_OUT), .AW_PAYLOAD(AW_PAYLOAD),
        .T_MAX(T_MAX), .T_GUARD(T_GUARD), .ENTER_WORDS(ENTER_WORDS), .FRAME_WORDS(FRAME_WORDS), .FRAME_DROP(FRAME_DROP), .OUT_WORDS(OUT_WORDS),
        .TIMER_DEPTH(TIMER_DEPTH), .HIST_SHIFT(HIST_SHIFT)
    ) shell (
        .clk(clk), .rst_n(rst_n),
        .enter_tvalid(s_base_tvalid), .enter_tready(s_base_tready),
        .s_base_tdata(s_base_tdata), .s_base_tlast(s_base_tlast), .s_base_tvalid(s_base_tvalid), .s_base_tready(s_base_tready),
        .s_frame_tdata(32'd0), .s_frame_tlast(1'b0), .s_frame_tvalid(1'b0), .s_frame_tready(unused_frame[0]),
        .m_frame_tdata(unused_word), .m_frame_tlast(unused_frame[1]), .m_frame_tvalid(unused_frame[2]), .m_frame_tready(1'b0),
        .m_out_tdata(m_out_tdata), .m_out_tlast(m_out_tlast), .m_out_tvalid(m_out_tvalid), .m_out_tready(m_out_tready),
        .s_evidence_tdata(s_evidence_tdata), .s_evidence_tlast(s_evidence_tlast), .s_evidence_tvalid(s_evidence_tvalid), .s_evidence_tready(s_evidence_tready),
        .s_witness_tdata(s_witness_tdata), .s_witness_tlast(s_witness_tlast), .s_witness_tvalid(s_witness_tvalid), .s_witness_tready(s_witness_tready),
        .pa_addr(pa_addr), .pa_en(pa_en), .pa_we({4{pa_en}}), .pa_din(pa_din), .pa_dout(unused), .retired(retired),
        .m_base_tdata(sb_tdata), .m_base_tlast(sb_tlast), .m_base_tvalid(sb_tvalid), .m_base_tready(sb_tready),
        .m_evidence_tdata(se_tdata), .m_evidence_tlast(se_tlast), .m_evidence_tvalid(se_tvalid), .m_evidence_tready(se_tready),
        .m_witness_tdata(sw_tdata), .m_witness_tlast(sw_tlast), .m_witness_tvalid(sw_tvalid), .m_witness_tready(sw_tready),
        .s_out_tdata(co_tdata), .s_out_tlast(co_tlast), .s_out_tvalid(co_tvalid), .s_out_tready(co_tready),
        .pb_addr(pb_addr), .pb_en(pb_en), .pb_dout(pb_dout), .expired(expired),
        .s_axi_awaddr(ctl_awaddr), .s_axi_awvalid(ctl_awvalid[0]), .s_axi_awready(ctl_awready[0]), .s_axi_wdata(ctl_wdata),
        .s_axi_wstrb(ctl_wstrb), .s_axi_wvalid(ctl_wvalid[0]), .s_axi_wready(ctl_wready[0]), .s_axi_bresp(ctl_bresp[1:0]),
        .s_axi_bvalid(ctl_bvalid[0]), .s_axi_bready(ctl_bready), .s_axi_araddr(ctl_araddr), .s_axi_arvalid(ctl_arvalid[0]),
        .s_axi_arready(ctl_arready[0]), .s_axi_rdata(ctl_rdata[31:0]), .s_axi_rresp(ctl_rresp[1:0]), .s_axi_rvalid(ctl_rvalid[0]),
        .s_axi_rready(ctl_rready));
    accord_checker_ip #(.AW_PAYLOAD(AW_PAYLOAD)) checker_ip (
        .ap_clk(clk), .ap_rst_n(rst_n),
        .s_base_tdata(sb_tdata), .s_base_tlast(sb_tlast), .s_base_tvalid(sb_tvalid), .s_base_tready(sb_tready),
        .s_evidence_tdata(se_tdata), .s_evidence_tlast(se_tlast), .s_evidence_tvalid(se_tvalid), .s_evidence_tready(se_tready),
        .s_witness_tdata(sw_tdata), .s_witness_tlast(sw_tlast), .s_witness_tvalid(sw_tvalid), .s_witness_tready(sw_tready),
        .m_out_tdata(co_tdata), .m_out_tlast(co_tlast), .m_out_tvalid(co_tvalid), .m_out_tready(co_tready),
        .payload_Addr_A(pb_addr), .payload_EN_A(pb_en), .payload_Dout_A(pb_dout), .deadline_expired(expired), .fault_in(fault_in),
        .s_axi_control_awaddr(ctl_awaddr), .s_axi_control_awvalid(ctl_awvalid[2]), .s_axi_control_awready(ctl_awready[2]),
        .s_axi_control_wdata(ctl_wdata), .s_axi_control_wstrb(ctl_wstrb), .s_axi_control_wvalid(ctl_wvalid[2]),
        .s_axi_control_wready(ctl_wready[2]), .s_axi_control_bresp(ctl_bresp[5:4]), .s_axi_control_bvalid(ctl_bvalid[2]),
        .s_axi_control_bready(ctl_bready), .s_axi_control_araddr(ctl_araddr), .s_axi_control_arvalid(ctl_arvalid[2]),
        .s_axi_control_arready(ctl_arready[2]), .s_axi_control_rdata(ctl_rdata[95:64]), .s_axi_control_rresp(ctl_rresp[5:4]),
        .s_axi_control_rvalid(ctl_rvalid[2]), .s_axi_control_rready(ctl_rready));
    assign ev_base        = s_base_tvalid & s_base_tready;
    assign ev_frame       = 1'b0;
    assign ev_evidence_in = s_evidence_tvalid & s_evidence_tready;
    assign ev_witness_in  = s_witness_tvalid & s_witness_tready;
    assign ev_evidence    = se_tvalid & se_tready;
    assign ev_witness     = sw_tvalid & sw_tready;
    assign ev_write       = pa_en;
    assign ev_read        = pb_en;
    assign ev_addr        = pb_en ? pb_addr >> 2 : pa_addr >> 2;
    assign ev_out         = co_tvalid & co_tready;
    assign ev_expired     = expired;
    assign ev_retired     = retired;
    always @(posedge clk) if (poke_en) shell.payload_buffer.mem[poke_addr[AW_PAYLOAD-1:0]] <= shell.payload_buffer.mem[poke_addr[AW_PAYLOAD-1:0]] ^ poke_bits;
endmodule
