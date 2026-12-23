"""Register-map parsing and the AXI4-Lite call sequence (against a fake MMIO)."""
import json

import pytest

from accord import regmap

HEADER = """\
// ==============================================================
// Vitis HLS - High-Level Synthesis from C, C++ and OpenCL
// ==============================================================
// control
// 0x00 : Control signals
//        bit 0  - ap_start (Read/Write/COH)
// 0x10 : Data signal of cmd
//        bit 31~0 - cmd[31:0] (Read/Write)
// 0x14 : reserved
// 0x18 : Data signal of frame
//        bit 31~0 - frame[31:0] (Read/Write)
// 0x1c : Data signal of frame
//        bit 31~0 - frame[63:32] (Read/Write)
// (SC = Self Clear, COR = Clear on Read, TOW = Toggle on Write, COH = Clear on Handshake)

#define XACCORD_CHECKER_TOP_CONTROL_ADDR_AP_CTRL   0x00
#define XACCORD_CHECKER_TOP_CONTROL_ADDR_GIE       0x04
#define XACCORD_CHECKER_TOP_CONTROL_ADDR_IER       0x08
#define XACCORD_CHECKER_TOP_CONTROL_ADDR_ISR       0x0c
#define XACCORD_CHECKER_TOP_CONTROL_ADDR_CMD_DATA  0x10
#define XACCORD_CHECKER_TOP_CONTROL_BITS_CMD_DATA  32
#define XACCORD_CHECKER_TOP_CONTROL_ADDR_FRAME_DATA 0x18
#define XACCORD_CHECKER_TOP_CONTROL_BITS_FRAME_DATA 64
#define XACCORD_CHECKER_TOP_CONTROL_ADDR_ZB_BASE   0x40
#define XACCORD_CHECKER_TOP_CONTROL_ADDR_ZB_HIGH   0x7f
#define XACCORD_CHECKER_TOP_CONTROL_WIDTH_ZB       64
#define XACCORD_CHECKER_TOP_CONTROL_DEPTH_ZB       8
#define XACCORD_CHECKER_TOP_CONTROL_ADDR_EV_DATA   0x80
#define XACCORD_CHECKER_TOP_CONTROL_BITS_EV_DATA   64
"""


class FakeMMIO:
    """Memory-mapped registers; ap_start makes the 'IP' finish at once."""

    def __init__(self, done_after=0):
        self.mem, self.reads, self.done_after = {}, 0, done_after

    def write(self, off, v):
        assert 0 <= v < 1 << 32
        self.mem[off] = v
        if off == 0 and v & regmap.AP_START:
            self.reads = 0

    def read(self, off):
        if off == 0:
            self.reads += 1
            return regmap.AP_DONE if self.reads > self.done_after else 0
        return self.mem.get(off, 0)


def test_parse():
    m = regmap.parse_hw_header(HEADER)
    assert m["control"] == dict(ap_ctrl=0, gie=4, ier=8, isr=12)
    assert m["scalars"]["CMD"] == dict(addr=0x10, bits=32)
    assert m["scalars"]["FRAME"] == dict(addr=0x18, bits=64)
    assert m["scalars"]["EV"] == dict(addr=0x80, bits=64)
    assert m["arrays"]["ZB"] == dict(base=0x40, high=0x7F, width=64, depth=8)
    json.dumps(m)                                           # serialisable as is


def test_parse_rejects_other_headers():
    with pytest.raises(ValueError):
        regmap.parse_hw_header("#define FOO 1\n")


def test_call_writes_wide_and_negative_values_and_arrays():
    mm = FakeMMIO(done_after=3)
    r = regmap.RegMap(mm, regmap.parse_hw_header(HEADER))
    r.call({"cmd": 1, "frame": (1 << 40) + 5, "ev": 0x1_2345_6789}, {"zB": [-1, 2, -(1 << 40)]})
    assert mm.mem[0x10] == 1
    assert mm.mem[0x18] == 5 and mm.mem[0x1C] == 1 << 8                       # 64-bit value split in two words
    assert mm.mem[0x80] == 0x2345_6789 and mm.mem[0x84] == 1
    assert mm.mem[0x40] == 0xFFFF_FFFF and mm.mem[0x44] == 0xFFFF_FFFF         # -1 as a 64-bit word
    assert mm.mem[0x48] == 2 and mm.mem[0x4C] == 0
    assert mm.mem[0x50] == 0 and mm.mem[0x54] == 0xFFFF_FF00                   # -(2**40)
    assert mm.mem[0] == regmap.AP_START and mm.reads == 4                      # polled until done
    assert r.read("frame") == (1 << 40) + 5


def test_unknown_names_and_overflowing_arrays_are_errors():
    r = regmap.RegMap(FakeMMIO(), regmap.parse_hw_header(HEADER))
    with pytest.raises(KeyError):
        r.write("nope", 1)
    with pytest.raises(ValueError):
        r.write_array("zb", range(9))


def test_timeout():
    r = regmap.RegMap(FakeMMIO(done_after=10**9), regmap.parse_hw_header(HEADER))
    with pytest.raises(TimeoutError):
        r.wait_done(timeout_s=0.01)


def test_the_command_prints_the_map_of_a_header_or_of_the_open_flow(tmp_path, capsys):
    from accord.virtual import REGMAP
    f = tmp_path / "xaccord_checker_top_hw.h"
    f.write_text(HEADER)
    assert regmap.main([str(f)]) == 0
    assert json.loads(capsys.readouterr().out) == json.loads(json.dumps(regmap.parse_hw_header(HEADER)))
    assert regmap.main(["--open-hls", "producer"]) == 0
    assert json.loads(capsys.readouterr().out) == json.loads(json.dumps(REGMAP["producer"]))
    assert regmap.main(["--open-hls", "ps"]) == 2 and regmap.main([]) == 2
