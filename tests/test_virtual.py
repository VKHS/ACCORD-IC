"""The virtual board (accord.virtual): the driver's PYNQ calls answered by the software PL, and the bring-up
script run on it. The probe's register map (accord.shell) is checked against the RTL of the probe."""
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from accord import shell, stream as st
from accord.demo import hls_stress_contract, hls_test_contract
from accord.pl import PL
from accord.virtual import REGMAP, VirtualBoard, synthetic_frames

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("make", [hls_test_contract, hls_stress_contract])
def test_the_driver_on_the_virtual_board_gives_what_the_model_gives(make):
    c = make()
    board = VirtualBoard(c)
    drv = board.driver(epoch=2)
    drv.start(scheduler="level", slack=8)
    zB, H = synthetic_frames(c, 20, seed=3)
    got = drv.infer(zB[:12], H[:12]) + drv.infer(zB[12:], H[12:])
    pl = PL(c, "level", 8)
    for k, r in enumerate(got):
        want = st.unpack_out(c.a, pl.frame(st.pack_base(c.a, k, 2, zB[k]), st.pack_frame(c.a, k, 2, zB[k], H[k])))
        assert (r["frame"], r["epoch"], r["flags"], list(r["z"])) == (k, 2, want["flags"], list(want["z"]))
    assert drv.counters()["checker"]["frames"] == 20 and board.widest <= c.a.NONREUSE
    assert board.transfers[:3] == [("out", 12 * st.sizes(c.a, c.ncls)["out"]), ("base", 12 * st.sizes(c.a, c.ncls)["base"]),
                                   ("frame", 12 * st.sizes(c.a, c.ncls)["frame"])]
    assert drv.probe() is None                              # no clock, hence no probe


def test_a_virtual_board_whose_producer_is_dead_retires_base_logits():
    c = hls_test_contract()
    drv = VirtualBoard(c, producer_dead=True).driver()
    drv.start()
    zB, H = synthetic_frames(c, 6, seed=9, exits=False)
    got = drv.infer(zB, H)
    assert all(not r["commit"] and not r["deadline_ok"] and list(r["z"]) == list(z) for r, z in zip(got, zB))


def test_synthetic_frames_are_seeded_and_have_the_contract_shapes():
    c = hls_test_contract()
    a, b = synthetic_frames(c, 5, seed=4), synthetic_frames(c, 5, seed=4)
    assert np.array_equal(a[0], b[0]) and np.array_equal(a[1], b[1])
    assert a[0].shape == (5, c.ncls) and a[1].shape == (5, c.a.N, c.a.D) and abs(a[1]).max() <= 60


def test_bringup_runs_on_the_virtual_board(tmp_path):
    out = tmp_path / "report.json"
    r = subprocess.run([sys.executable, str(ROOT / "hw" / "ps" / "bringup.py"), "--virtual", "--test-contract", "--synthetic", "40",
                        "--batch", "16", "--out", str(out)], capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0, r.stdout + r.stderr
    rep = json.loads(out.read_text())
    assert rep["frames"] == 40 and rep["differences"] == 0 and rep["board"].startswith("virtual") and rep["probe"] is None
    assert rep["commits"] + rep["exits"] <= 40 and rep["commits"] > 0
    for bad in (["--virtual", "--bit", "x.bit", "--test-contract", "--synthetic", "4"], ["--virtual", "--synthetic", "4"],
                ["--virtual", "--test-contract"], ["--bit", "x.bit", "--test-contract", "--synthetic", "4"]):
        r = subprocess.run([sys.executable, str(ROOT / "hw" / "ps" / "bringup.py"), *bad], capture_output=True, text=True, cwd=ROOT)
        assert r.returncode == 2, bad


def test_the_register_layout_of_the_virtual_board_holds_every_counter():
    for which, n in (("producer", st.PC_COUNT), ("checker", st.CC_COUNT)):
        arr = REGMAP[which]["arrays"]["COUNTERS"]
        assert arr["depth"] == n and arr["base"] + 4 * n <= arr["high"] + 1 + 4 * 32


# ------------------------------------------------------------------ the probe's register map against its RTL
def test_the_probe_register_map_is_the_one_the_rtl_decodes():
    src = (ROOT / "hw" / "rtl" / "accord_probe.v").read_text()
    assert f"localparam [31:0] ID      = 32'h{shell.PROBE_ID:08X};" in src and bytes.fromhex(f"{shell.PROBE_ID:08X}") == b"ACRD"
    assert f"localparam [7:0]  VERSION = 8'd{shell.PROBE_VERSION};" in src and f"BINS   = {shell.PROBE_BINS};" in src
    rtl = {int(m.group(1), 16): m.group(2) for m in re.finditer(r"4'h([0-9A-F]): value = ([^;]+);", src)}
    want = {"id": "ID", "retired": "retired", "max_in_system": "{16'd0, max_frames}", "expired_events": "expired_events",
            "last_age": "last_age", "max_age": "max_age", "payload_written": "payload_wr", "payload_read": "payload_rd",
            "occ_base": "{max_base, now_base}", "occ_evidence": "{max_evidence, now_evidence}",
            "occ_witness": "{max_witness, now_witness}", "occ_out": "{max_out, now_out}",
            "in_system": "{14'd0, overflow, expired, frames[15:0]}", "version": "{8'd0, BINS8, shift8, VERSION}"}
    assert {name: rtl[off // 4] for name, off in shell.PROBE.items()} == want
    assert shell.PROBE_HIST == 0x40 and "word < 6'd48" in src and "hidx = word - 6'd16" in src
    # the header comment of the RTL lists the same offsets
    for name, off in shell.PROBE.items():
        assert re.search(rf"//\s+0x{off:02X}\s+\S", src), name


def test_read_probe_decodes_the_words_and_refuses_a_foreign_block():
    words = {off: 0 for off in list(shell.PROBE.values()) + [shell.PROBE_HIST + 4 * k for k in range(32)]}
    words.update({0x00: shell.PROBE_ID, 0x04: 1 | 12 << 8 | 32 << 16, 0x08: 7, 0x0C: 3 | 1 << 16, 0x1C: 79793, 0x2C: 771 << 16 | 5,
                  0x40 + 4 * 19: 2})
    p = shell.read_probe(words.__getitem__)
    assert (p["version"], p["bin_cycles"], p["bins"], p["retired"], p["in_system"], p["expired"], p["overflow"]) == (1, 4096, 32, 7, 3, True, False)
    assert p["max_age"] == 79793 and (p["occ_evidence"], p["max_occ_evidence"]) == (5, 771) and p["histogram"][19] == 2
    with pytest.raises(RuntimeError, match="no probe"):
        shell.read_probe(lambda off: 0)


def test_the_guard_band_covers_what_the_generated_checker_needed():
    """The formula counts loop iterations; what it has to cover was observed on the generated RTL (hw/path)."""
    path = json.loads((ROOT / "ledger" / "rtl_path.json").read_text())["contracts"]
    for name, c in (("test", hls_test_contract()), ("stress", hls_stress_contract())):
        d, o = path[name]["deadline"], path[name]["overload"]
        assert shell.guard(c) == d["guard"] and 0 < d["latest_commit_after_expired"] < d["longest_reaction"] < shell.guard(c), name
        assert o["largest_age"] <= o["t_max"] == c.t_max and o["late_frames"], name
    # in the model the last look at the timer is the one in the Commit, and only the output packet follows it
    c = hls_test_contract()
    led = json.loads((ROOT / "ledger" / "rtl_cosim.json").read_text())["scenarios"]["guard"]
    assert led["guard_bound"] == led["t_guard"] == shell.guard(c) and led["tail_cycles"] == st.sizes(c.a, c.ncls)["out"]
