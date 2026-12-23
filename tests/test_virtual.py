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


def test_the_guard_band_covers_the_tail_the_cosimulation_observed():
    c = hls_test_contract()
    led = json.loads((ROOT / "ledger" / "rtl_cosim.json").read_text())["scenarios"]["guard"]
    assert shell.guard(c) == led["guard_bound"] == 220 and led["tail_cycles"] <= 220
    size = st.sizes(c.a, c.ncls)
    # the bound is for a frame that replays every row; the observed frame replayed fewer
    assert led["tail_cycles"] == led["rows_replayed"] * (size["payload_row"] + 1 + c.cost_replay) + c.cost_commit + size["out"]


# ------------------------------------------------------------------ the documents against the records of the shell
def test_the_documents_quote_the_recorded_numbers_of_the_shell():
    import test_cosim
    import test_formal
    led = {k: json.loads((ROOT / "ledger" / f"rtl_{k}.json").read_text()) for k in ("cosim", "formal", "synth")}
    readme, verif = (ROOT / "README.md").read_text(), (ROOT / "docs" / "VERIFICATION.md").read_text()
    sim, land = (ROOT / "docs" / "SIMULATION.md").read_text(), (ROOT / "docs" / "LANDSCAPE.md").read_text()
    proof, cone, cos = len(test_formal.PROOF_MUTANTS), len(test_formal.CONE_MUTANTS), len(test_cosim.COSIM_MUTANTS)
    total = proof + cone + cos
    assert f"{total} of {total} caught: {proof} by a proof, {cone} by the cone check, {cos} by the co-simulation" in readme
    assert f"{total} of {total} caught: {proof} fail a proof, {cone} the cone check, {cos} the co-simulation" in verif
    runs = len(led["cosim"]["scenarios"])
    assert f"{runs} scenario runs" in readme and f"{runs} scenario runs" in verif
    proofs = [p for p in led["formal"]["proofs"] if p["kind"] == "prove"]
    covers = sum(p["covers"] for p in led["formal"]["proofs"] if p["kind"] == "cover")
    instances = sum(len(p["instances"]) for p in proofs)
    assertions = sum({p["block"]: p["assertions"] for p in proofs}.values())
    assert f"all {instances} instances proved at the anchor parameters ({assertions} assertions in 4 blocks), {covers} of {covers} covers" in verif
    assert f"all {instances} instances proved" in readme
    assert f"{covers} covers reached; {len(led['formal']['cones'])} of {len(led['formal']['cones'])} cone checks pass" in readme
    t = led["synth"]["total"]
    cells = f"{t['lut']:,} LUT"
    assert cells in readme and f"{t['lut']:,} LUTs, {t['ff']} flip-flops, {t['bram36']} RAMB36 and {t['bram18']} RAMB18" in verif and f"{t['lut']:,}" in land
    s = led["cosim"]["scenarios"]
    assert f"{s['deadline']['ages'][1]:,} cycles after it entered" in sim and f"{s['backpressure']['probe']['max_occ_evidence']} of" in sim
    assert f"{s['guard_no_guard']['retired_after_t_max'][1]} cycles after `T_max`" in sim and f"{-s['guard']['retired_after_t_max'][1]} cycles before `T_max`" in sim
    assert f"{s['guard']['t_guard']} cycles for the anchor" in sim and f"{s['smoke']['rows_replayed']}" in sim
    assert f"{min(s['silent_producer']['ages']):,} to {max(s['silent_producer']['ages']):,} cycles" in sim
    from test_overlay_flow import TIMER_MUTANTS
    assert f"{len(TIMER_MUTANTS)} of {len(TIMER_MUTANTS)} mutated timers caught" in readme and f"all {len(TIMER_MUTANTS)} mutated timers" in verif
