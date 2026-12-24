// The block memories of a Zynq-7000 for simulating the synthesised overlay (hw/pynq_z2/netlist.py): what RAMB36E1 and RAMB18E1 do
// in the modes the overlay uses. Yosys has models of every other cell in the netlist, but not of these two.
//
// Covered: true dual port with 36 or 18 bits, simple dual port with 72 bits (36 for the small one), read before write, byte
// enables, no output register, no reset. Anything else ends the simulation at its start instead of giving wrong results.
`timescale 1ns / 1ps

module ramb_core #(
    parameter integer ROWS  = 512,                          // rows of 64 data and 8 parity bits (32 and 4 for the small one)
    parameter integer HALF  = 32,                           // data bits per port in the widest true dual port mode
    parameter integer SDP   = 0,
    parameter integer RA    = 36, parameter integer WA = 36, parameter integer RB = 36, parameter integer WB = 36,
    parameter [ROWS*2*HALF-1:0]   DATA   = 0,
    parameter [ROWS*2*HALF/8-1:0] PARITY = 0
) (
    input  wire clka, input wire ena, input wire [15:0] aa, input wire [3:0] wea, input wire [HALF-1:0] dia, input wire [HALF/8-1:0] pia,
    output reg  [HALF-1:0] doa, output reg [HALF/8-1:0] poa,
    input  wire clkb, input wire enb, input wire [15:0] ab, input wire [7:0] web, input wire [HALF-1:0] dib, input wire [HALF/8-1:0] pib,
    output reg  [HALF-1:0] dob, output reg [HALF/8-1:0] pob
);
    // one address per half row; the bit addresses of the ports begin with the bit inside a word
    localparam integer LOW = $clog2(HALF);                  // 5 for the large one, 4 for the small one
    localparam integer N = 2 * ROWS, B = HALF / 8, AB = $clog2(N);
    reg [HALF-1:0] d [0:N-1];
    reg [B-1:0]    p [0:N-1];
    integer i, ka, kb;
    initial for (i = 0; i < N; i = i + 1) begin
        d[i] = DATA[i*HALF +: HALF];
        p[i] = PARITY[i*B +: B];
    end
    wire [AB-1:0] ra = aa[LOW +: AB], rb = ab[LOW +: AB];
    generate if (SDP) begin : sdp                           // a reads both halves of a row, b writes them
        always @(posedge clka) if (ena) begin
            {dob, doa} <= {d[{ra[AB-1:1], 1'b1}], d[{ra[AB-1:1], 1'b0}]};
            {pob, poa} <= {p[{ra[AB-1:1], 1'b1}], p[{ra[AB-1:1], 1'b0}]};
        end
        always @(posedge clkb) if (enb && WB != 0) for (kb = 0; kb < B; kb = kb + 1) begin
            if (web[kb])     begin d[{rb[AB-1:1], 1'b0}][8*kb +: 8] <= dia[8*kb +: 8]; p[{rb[AB-1:1], 1'b0}][kb] <= pia[kb]; end
            if (web[B + kb]) begin d[{rb[AB-1:1], 1'b1}][8*kb +: 8] <= dib[8*kb +: 8]; p[{rb[AB-1:1], 1'b1}][kb] <= pib[kb]; end
        end
    end else begin : tdp
        // a port of half the width reaches one half of a word, chosen by the address bit below
        wire ha = aa[LOW - 1], hb = ab[LOW - 1];
        always @(posedge clka) if (ena) begin
            if (RA == HALF * 9 / 8)       begin doa <= d[ra]; poa <= p[ra]; end
            else if (RA == HALF * 9 / 16) begin doa <= d[ra] >> (ha ? HALF / 2 : 0); poa <= p[ra] >> (ha ? B / 2 : 0); end
            if (WA == HALF * 9 / 8)
                for (ka = 0; ka < B; ka = ka + 1) if (wea[ka]) begin d[ra][8*ka +: 8] <= dia[8*ka +: 8]; p[ra][ka] <= pia[ka]; end
            if (WA == HALF * 9 / 16)
                for (ka = 0; ka < B / 2; ka = ka + 1) if (wea[ka]) begin
                    d[ra][8*(ka + (ha ? B/2 : 0)) +: 8] <= dia[8*ka +: 8]; p[ra][ka + (ha ? B/2 : 0)] <= pia[ka];
                end
        end
        always @(posedge clkb) if (enb) begin
            if (RB == HALF * 9 / 8)       begin dob <= d[rb]; pob <= p[rb]; end
            else if (RB == HALF * 9 / 16) begin dob <= d[rb] >> (hb ? HALF / 2 : 0); pob <= p[rb] >> (hb ? B / 2 : 0); end
            if (WB == HALF * 9 / 8)
                for (kb = 0; kb < B; kb = kb + 1) if (web[kb]) begin d[rb][8*kb +: 8] <= dib[8*kb +: 8]; p[rb][kb] <= pib[kb]; end
            if (WB == HALF * 9 / 16)
                for (kb = 0; kb < B / 2; kb = kb + 1) if (web[kb]) begin
                    d[rb][8*(kb + (hb ? B/2 : 0)) +: 8] <= dib[8*kb +: 8]; p[rb][kb + (hb ? B/2 : 0)] <= pib[kb];
                end
        end
    end endgenerate
endmodule

module RAMB36E1 #(
    parameter RAM_MODE = "TDP", parameter integer READ_WIDTH_A = 0, parameter integer READ_WIDTH_B = 0,
    parameter integer WRITE_WIDTH_A = 0, parameter integer WRITE_WIDTH_B = 0, parameter integer DOA_REG = 0, parameter integer DOB_REG = 0,
    parameter WRITE_MODE_A = "WRITE_FIRST", parameter WRITE_MODE_B = "WRITE_FIRST", parameter RAM_EXTENSION_A = "NONE", parameter RAM_EXTENSION_B = "NONE",
    parameter [35:0] SRVAL_A = 0, SRVAL_B = 0, INIT_A = 0, INIT_B = 0,
    parameter [255:0] INIT_00 = 0, INIT_01 = 0, INIT_02 = 0, INIT_03 = 0, INIT_04 = 0, INIT_05 = 0, INIT_06 = 0, INIT_07 = 0, INIT_08 = 0, INIT_09 = 0, INIT_0A = 0, INIT_0B = 0,
    parameter [255:0] INIT_0C = 0, INIT_0D = 0, INIT_0E = 0, INIT_0F = 0, INIT_10 = 0, INIT_11 = 0, INIT_12 = 0, INIT_13 = 0, INIT_14 = 0, INIT_15 = 0, INIT_16 = 0, INIT_17 = 0,
    parameter [255:0] INIT_18 = 0, INIT_19 = 0, INIT_1A = 0, INIT_1B = 0, INIT_1C = 0, INIT_1D = 0, INIT_1E = 0, INIT_1F = 0, INIT_20 = 0, INIT_21 = 0, INIT_22 = 0, INIT_23 = 0,
    parameter [255:0] INIT_24 = 0, INIT_25 = 0, INIT_26 = 0, INIT_27 = 0, INIT_28 = 0, INIT_29 = 0, INIT_2A = 0, INIT_2B = 0, INIT_2C = 0, INIT_2D = 0, INIT_2E = 0, INIT_2F = 0,
    parameter [255:0] INIT_30 = 0, INIT_31 = 0, INIT_32 = 0, INIT_33 = 0, INIT_34 = 0, INIT_35 = 0, INIT_36 = 0, INIT_37 = 0, INIT_38 = 0, INIT_39 = 0, INIT_3A = 0, INIT_3B = 0,
    parameter [255:0] INIT_3C = 0, INIT_3D = 0, INIT_3E = 0, INIT_3F = 0, INIT_40 = 0, INIT_41 = 0, INIT_42 = 0, INIT_43 = 0, INIT_44 = 0, INIT_45 = 0, INIT_46 = 0, INIT_47 = 0,
    parameter [255:0] INIT_48 = 0, INIT_49 = 0, INIT_4A = 0, INIT_4B = 0, INIT_4C = 0, INIT_4D = 0, INIT_4E = 0, INIT_4F = 0, INIT_50 = 0, INIT_51 = 0, INIT_52 = 0, INIT_53 = 0,
    parameter [255:0] INIT_54 = 0, INIT_55 = 0, INIT_56 = 0, INIT_57 = 0, INIT_58 = 0, INIT_59 = 0, INIT_5A = 0, INIT_5B = 0, INIT_5C = 0, INIT_5D = 0, INIT_5E = 0, INIT_5F = 0,
    parameter [255:0] INIT_60 = 0, INIT_61 = 0, INIT_62 = 0, INIT_63 = 0, INIT_64 = 0, INIT_65 = 0, INIT_66 = 0, INIT_67 = 0, INIT_68 = 0, INIT_69 = 0, INIT_6A = 0, INIT_6B = 0,
    parameter [255:0] INIT_6C = 0, INIT_6D = 0, INIT_6E = 0, INIT_6F = 0, INIT_70 = 0, INIT_71 = 0, INIT_72 = 0, INIT_73 = 0, INIT_74 = 0, INIT_75 = 0, INIT_76 = 0, INIT_77 = 0,
    parameter [255:0] INIT_78 = 0, INIT_79 = 0, INIT_7A = 0, INIT_7B = 0, INIT_7C = 0, INIT_7D = 0, INIT_7E = 0, INIT_7F = 0, INITP_00 = 0, INITP_01 = 0, INITP_02 = 0, INITP_03 = 0,
    parameter [255:0] INITP_04 = 0, INITP_05 = 0, INITP_06 = 0, INITP_07 = 0, INITP_08 = 0, INITP_09 = 0, INITP_0A = 0, INITP_0B = 0, INITP_0C = 0, INITP_0D = 0, INITP_0E = 0, INITP_0F = 0
) (
    input wire ENARDEN, CLKARDCLK, RSTRAMARSTRAM, RSTREGARSTREG, REGCEAREGCE, ENBWREN, CLKBWRCLK, RSTRAMB, RSTREGB, REGCEB,
    input wire [15:0] ADDRARDADDR, ADDRBWRADDR, input wire [31:0] DIADI, DIBDI, input wire [3:0] DIPADIP, DIPBDIP,
    input wire [3:0] WEA, input wire [7:0] WEBWE,
    output wire [31:0] DOADO, DOBDO, output wire [3:0] DOPADOP, DOPBDOP
);
    // synthesis translate_off
    initial begin
        if (DOA_REG != 0 || DOB_REG != 0) $fatal(1, "%m: output registers are not modelled");
        if (WRITE_WIDTH_A != 0 && WRITE_MODE_A != "READ_FIRST") $fatal(1, "%m: write mode of port A is not modelled");
        if (WRITE_WIDTH_B != 0 && WRITE_MODE_B != "READ_FIRST") $fatal(1, "%m: write mode of port B is not modelled");
        if (RAM_MODE == "SDP" ? !(READ_WIDTH_A == 72 && READ_WIDTH_B == 0 && WRITE_WIDTH_A == 0 && (WRITE_WIDTH_B == 0 || WRITE_WIDTH_B == 72))
                              : !((READ_WIDTH_A == 0 || READ_WIDTH_A == 36 || READ_WIDTH_A == 18) && (READ_WIDTH_B == 0 || READ_WIDTH_B == 36 || READ_WIDTH_B == 18) && (WRITE_WIDTH_A == 0 || WRITE_WIDTH_A == 36 || WRITE_WIDTH_A == 18) && (WRITE_WIDTH_B == 0 || WRITE_WIDTH_B == 36 || WRITE_WIDTH_B == 18)))
            $fatal(1, "%m: port widths are not modelled");
    end
    always @(posedge CLKARDCLK) if (RSTRAMARSTRAM || RSTRAMB) $fatal(1, "%m: resets are not modelled");
    // synthesis translate_on
    ramb_core #(.ROWS(512), .HALF(32), .SDP(RAM_MODE == "SDP"),
        .RA(READ_WIDTH_A), .WA(WRITE_WIDTH_A), .RB(READ_WIDTH_B), .WB(WRITE_WIDTH_B),
        .DATA({INIT_7F, INIT_7E, INIT_7D, INIT_7C, INIT_7B, INIT_7A, INIT_79, INIT_78, INIT_77, INIT_76, INIT_75, INIT_74,
            INIT_73, INIT_72, INIT_71, INIT_70, INIT_6F, INIT_6E, INIT_6D, INIT_6C, INIT_6B, INIT_6A, INIT_69, INIT_68, INIT_67,
            INIT_66, INIT_65, INIT_64, INIT_63, INIT_62, INIT_61, INIT_60, INIT_5F, INIT_5E, INIT_5D, INIT_5C, INIT_5B, INIT_5A,
            INIT_59, INIT_58, INIT_57, INIT_56, INIT_55, INIT_54, INIT_53, INIT_52, INIT_51, INIT_50, INIT_4F, INIT_4E, INIT_4D,
            INIT_4C, INIT_4B, INIT_4A, INIT_49, INIT_48, INIT_47, INIT_46, INIT_45, INIT_44, INIT_43, INIT_42, INIT_41, INIT_40,
            INIT_3F, INIT_3E, INIT_3D, INIT_3C, INIT_3B, INIT_3A, INIT_39, INIT_38, INIT_37, INIT_36, INIT_35, INIT_34, INIT_33,
            INIT_32, INIT_31, INIT_30, INIT_2F, INIT_2E, INIT_2D, INIT_2C, INIT_2B, INIT_2A, INIT_29, INIT_28, INIT_27, INIT_26,
            INIT_25, INIT_24, INIT_23, INIT_22, INIT_21, INIT_20, INIT_1F, INIT_1E, INIT_1D, INIT_1C, INIT_1B, INIT_1A, INIT_19,
            INIT_18, INIT_17, INIT_16, INIT_15, INIT_14, INIT_13, INIT_12, INIT_11, INIT_10, INIT_0F, INIT_0E, INIT_0D, INIT_0C,
            INIT_0B, INIT_0A, INIT_09, INIT_08, INIT_07, INIT_06, INIT_05, INIT_04, INIT_03, INIT_02, INIT_01, INIT_00}),
        .PARITY({INITP_0F, INITP_0E, INITP_0D, INITP_0C, INITP_0B, INITP_0A, INITP_09, INITP_08, INITP_07, INITP_06, INITP_05,
            INITP_04, INITP_03, INITP_02, INITP_01, INITP_00})) core (
        .clka(CLKARDCLK), .ena(ENARDEN), .aa(ADDRARDADDR), .wea(WEA), .dia(DIADI), .pia(DIPADIP), .doa(DOADO), .poa(DOPADOP),
        .clkb(CLKBWRCLK), .enb(ENBWREN), .ab(ADDRBWRADDR), .web(WEBWE), .dib(DIBDI), .pib(DIPBDIP), .dob(DOBDO), .pob(DOPBDOP));
endmodule

module RAMB18E1 #(
    parameter RAM_MODE = "TDP", parameter integer READ_WIDTH_A = 0, parameter integer READ_WIDTH_B = 0,
    parameter integer WRITE_WIDTH_A = 0, parameter integer WRITE_WIDTH_B = 0, parameter integer DOA_REG = 0, parameter integer DOB_REG = 0,
    parameter WRITE_MODE_A = "WRITE_FIRST", parameter WRITE_MODE_B = "WRITE_FIRST", parameter RAM_EXTENSION_A = "NONE", parameter RAM_EXTENSION_B = "NONE",
    parameter [17:0] SRVAL_A = 0, SRVAL_B = 0, INIT_A = 0, INIT_B = 0,
    parameter [255:0] INIT_00 = 0, INIT_01 = 0, INIT_02 = 0, INIT_03 = 0, INIT_04 = 0, INIT_05 = 0, INIT_06 = 0, INIT_07 = 0, INIT_08 = 0, INIT_09 = 0, INIT_0A = 0, INIT_0B = 0,
    parameter [255:0] INIT_0C = 0, INIT_0D = 0, INIT_0E = 0, INIT_0F = 0, INIT_10 = 0, INIT_11 = 0, INIT_12 = 0, INIT_13 = 0, INIT_14 = 0, INIT_15 = 0, INIT_16 = 0, INIT_17 = 0,
    parameter [255:0] INIT_18 = 0, INIT_19 = 0, INIT_1A = 0, INIT_1B = 0, INIT_1C = 0, INIT_1D = 0, INIT_1E = 0, INIT_1F = 0, INIT_20 = 0, INIT_21 = 0, INIT_22 = 0, INIT_23 = 0,
    parameter [255:0] INIT_24 = 0, INIT_25 = 0, INIT_26 = 0, INIT_27 = 0, INIT_28 = 0, INIT_29 = 0, INIT_2A = 0, INIT_2B = 0, INIT_2C = 0, INIT_2D = 0, INIT_2E = 0, INIT_2F = 0,
    parameter [255:0] INIT_30 = 0, INIT_31 = 0, INIT_32 = 0, INIT_33 = 0, INIT_34 = 0, INIT_35 = 0, INIT_36 = 0, INIT_37 = 0, INIT_38 = 0, INIT_39 = 0, INIT_3A = 0, INIT_3B = 0,
    parameter [255:0] INIT_3C = 0, INIT_3D = 0, INIT_3E = 0, INIT_3F = 0, INITP_00 = 0, INITP_01 = 0, INITP_02 = 0, INITP_03 = 0, INITP_04 = 0, INITP_05 = 0, INITP_06 = 0, INITP_07 = 0
) (
    input wire ENARDEN, CLKARDCLK, RSTRAMARSTRAM, RSTREGARSTREG, REGCEAREGCE, ENBWREN, CLKBWRCLK, RSTRAMB, RSTREGB, REGCEB,
    input wire [13:0] ADDRARDADDR, ADDRBWRADDR, input wire [15:0] DIADI, DIBDI, input wire [1:0] DIPADIP, DIPBDIP,
    input wire [1:0] WEA, input wire [3:0] WEBWE,
    output wire [15:0] DOADO, DOBDO, output wire [1:0] DOPADOP, DOPBDOP
);
    // synthesis translate_off
    initial begin
        if (DOA_REG != 0 || DOB_REG != 0) $fatal(1, "%m: output registers are not modelled");
        if (WRITE_WIDTH_A != 0 && WRITE_MODE_A != "READ_FIRST") $fatal(1, "%m: write mode of port A is not modelled");
        if (WRITE_WIDTH_B != 0 && WRITE_MODE_B != "READ_FIRST") $fatal(1, "%m: write mode of port B is not modelled");
        if (RAM_MODE == "SDP" ? !(READ_WIDTH_A == 36 && READ_WIDTH_B == 0 && WRITE_WIDTH_A == 0 && (WRITE_WIDTH_B == 0 || WRITE_WIDTH_B == 36))
                              : !((READ_WIDTH_A == 0 || READ_WIDTH_A == 18 || READ_WIDTH_A == 9) && (READ_WIDTH_B == 0 || READ_WIDTH_B == 18 || READ_WIDTH_B == 9) && (WRITE_WIDTH_A == 0 || WRITE_WIDTH_A == 18 || WRITE_WIDTH_A == 9) && (WRITE_WIDTH_B == 0 || WRITE_WIDTH_B == 18 || WRITE_WIDTH_B == 9)))
            $fatal(1, "%m: port widths are not modelled");
    end
    always @(posedge CLKARDCLK) if (RSTRAMARSTRAM || RSTRAMB) $fatal(1, "%m: resets are not modelled");
    // synthesis translate_on
    ramb_core #(.ROWS(512), .HALF(16), .SDP(RAM_MODE == "SDP"),
        .RA(READ_WIDTH_A), .WA(WRITE_WIDTH_A), .RB(READ_WIDTH_B), .WB(WRITE_WIDTH_B),
        .DATA({INIT_3F, INIT_3E, INIT_3D, INIT_3C, INIT_3B, INIT_3A, INIT_39, INIT_38, INIT_37, INIT_36, INIT_35, INIT_34,
            INIT_33, INIT_32, INIT_31, INIT_30, INIT_2F, INIT_2E, INIT_2D, INIT_2C, INIT_2B, INIT_2A, INIT_29, INIT_28, INIT_27,
            INIT_26, INIT_25, INIT_24, INIT_23, INIT_22, INIT_21, INIT_20, INIT_1F, INIT_1E, INIT_1D, INIT_1C, INIT_1B, INIT_1A,
            INIT_19, INIT_18, INIT_17, INIT_16, INIT_15, INIT_14, INIT_13, INIT_12, INIT_11, INIT_10, INIT_0F, INIT_0E, INIT_0D,
            INIT_0C, INIT_0B, INIT_0A, INIT_09, INIT_08, INIT_07, INIT_06, INIT_05, INIT_04, INIT_03, INIT_02, INIT_01,
            INIT_00}),
        .PARITY({INITP_07, INITP_06, INITP_05, INITP_04, INITP_03, INITP_02, INITP_01, INITP_00})) core (
        .clka(CLKARDCLK), .ena(ENARDEN), .aa({2'd0, ADDRARDADDR}), .wea({2'd0, WEA}), .dia(DIADI), .pia(DIPADIP), .doa(DOADO), .poa(DOPADOP),
        .clkb(CLKBWRCLK), .enb(ENBWREN), .ab({2'd0, ADDRBWRADDR}), .web({4'd0, WEBWE}), .dib(DIBDI), .pib(DIPBDIP), .dob(DOBDO), .pob(DOPBDOP));
endmodule
