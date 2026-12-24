"""What the documents say is what the ledgers hold.

Every run of the hardware leaves a record in ``ledger/``; the documents quote these records. The tests look for the
quoted sentences and numbers, so a record that changes without its documents fails here, and so does the reverse. The
front page is also compared with the paper's values (``ledger/paper_reported.json``).
"""
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LEDGER = {f.stem: json.loads(f.read_text(encoding="utf-8")) for f in (ROOT / "ledger").glob("*.json")}
PATH = LEDGER["rtl_path"]["contracts"]
SYNTH, PAPER = LEDGER["rtl_synth"], LEDGER["paper_reported"]


def text(name: str) -> str:
    """A document with its line breaks and markup out of the way."""
    return re.sub(r"\s+", " ", (ROOT / name).read_text(encoding="utf-8").replace("**", ""))


def quotes(name: str, *phrases: str) -> None:
    doc = text(name)
    missing = [p for p in phrases if p not in doc]
    assert not missing, f"{name} does not say: {missing}"


def k(x: float, digits: int = 1) -> str:
    return f"{x / 1000:.{digits}f}k"


def whole_path() -> dict:
    """The cells of the shell and of both IPs."""
    parts = [SYNTH["total"], *SYNTH["path"]["blocks"].values()]
    return {key: sum(b.get(key, 0) for b in parts) for key in ("lut", "ff", "bram36", "dsp")}


# ------------------------------------------------------------------------------------------- the whole path as RTL
def test_the_front_page_quotes_the_runs_of_the_whole_path():
    smoke, load, hostile = PATH["test"]["smoke"], PATH["load"]["load"], PATH["test"]["hostile"]
    f = smoke["relation_frames"]
    quotes("README.md",
           f"PASS smoke {smoke['frames'] + smoke['then_in_bursts']} frames through the PS driver, every word equal; "
           f"{f['min']:,} to {f['max']:,} cycles, {smoke['exit_frames'][0]} for an exit",
           f"{load['back_to_back']['mean']:,.0f} for the relation path, generated RTL, same load",
           f"with a producer that lies in {len(hostile['attacks']) - 1} ways",
           f"the longest reaction is {PATH['test']['deadline']['longest_reaction']} cycles, less than half of the guard band",
           f"{sum(len(c) for c in PATH.values())} scenario runs on three contracts reproduce their record")
    # the table of the demo run carries the ages of the recorded frames
    demo = (ROOT / "README.md").read_text(encoding="utf-8")
    rows = re.findall(r"^ +(\d+)  (commit|exit) +([\d,]+) +([\d.]+) us   yes$", demo, re.M)
    assert len(rows) >= 7
    for frame, outcome, cycles, us in rows:
        age = smoke["ages"][int(frame)]
        assert int(cycles.replace(",", "")) == age and abs(float(us) - age / 200) < 0.06
        assert (outcome == "exit") == (age in smoke["exit_frames"])


def test_the_front_page_quotes_the_paper():
    h, own = PAPER["headline"], PAPER["table4_ownership"]["optimized"]
    lut = {name: row[0] for name, row in own.items() if name != "total"}
    gate = lut["gate_checker_gct_replay"] + lut["gate_messages_shadow_commit"]
    quotes("README.md", f"{h['top1_opt_pct']} % Top-1 at {h['p99_opt_ms']} ms p99 latency", f"| {h['q6_closure_pct']} % | – |",
           f"equal accuracy within ±{h['matched_q10_equivalence_margin_pp']} pp, {h['edp_reduction_vs_matched_q10_pct']} % lower energy–delay product",
           f"{gate + lut['speculative_trunk_qk_ca_arcs']:.1f}k with Vitis HLS, {gate:.1f}k of them trusted",
           f"holds {h['gate_lut_share_pct']} % of the optimized build's LUTs")


def test_the_documents_quote_the_cells_of_the_whole_path():
    t = whole_path()
    quotes("README.md", f"{t['lut']:,} LUT, {t['ff']:,} FF, {t['bram36']} RAMB36, {t['dsp']} DSP", f"{k(t['lut'])} with the open HLS tool (Yosys estimate)")
    quotes("docs/VERIFICATION.md", f"{t['lut']:,} LUTs, {t['ff']:,} flip-flops, {t['bram36']} RAMB36 and {t['dsp']} DSP blocks")
    share = 100 * t["lut"] / SYNTH["path"]["device"]["lut"]
    assert round(share) == 40
    quotes("docs/OPEN_HLS.md", "about 40 % of the LUTs of the ZU3EG", f"{100 * t['dsp'] / SYNTH['path']['device']['dsp']:.0f} % of its DSP blocks")


def test_the_open_flow_document_quotes_its_runs():
    r, s = PATH["test"], PATH["load"]["load"]
    st = r["smoke"]["stages"]
    f, p, o, d, h = r["smoke"]["relation_frames"], r["pipeline"], r["overload"], r["deadline"], r["hostile"]
    b, a = s["back_to_back"], s["at_the_papers_interval"]["in_system"]
    spare = 100 * (1 - b["mean"] / s["paper"]["interval"])
    quotes("docs/OPEN_HLS.md",
           f"{f['min']:,} to {f['max']:,} cycles for a frame with relation work ({r['smoke']['requested_destinations']} requested destinations over the run), "
           f"{r['smoke']['exit_frames'][0]} for a frame that exits",
           f"every {p['interval']['median']:,.0f} cycles (median) at {p['destinations_per_frame']} requested destinations",
           f"the last after {o['largest_age']:,} of {o['t_max']:,} cycles",
           f"at most {d['longest_reaction']} cycles; the guard band is {d['guard']:,}",
           f"{len(h['attacks']) - 1} kinds of attack over {h['frames']} frames",
           f"{h['outcomes']['base logits']} frames retire their base logits, {h['outcomes']['commit']} commit",
           f"{b['mean']:,.0f} on average, back to back ({b['interval']['min']:,} to {b['interval']['max']:,})",
           f"{a['median']:,.0f} (median), {a['max']:,} at most",
           f"with {spare:.0f} % to spare",
           f"the last late frame leaves {o['t_max'] - o['largest_age']:,} cycles before",
           f"{s['requested_per_frame']} requested destinations per admitted frame, {s['degree_2_share']:.0f} % of them at degree 2, {s['closed_at']['q6']} % closed at q6")
    doc = text("docs/OPEN_HLS.md")
    for stage, key in (("frame packet", "frame packet"), ("integer trunk", "trunk"), ("payload rows", "payload rows"), ("evidence packet", "evidence")):
        row = next(ln for ln in (ROOT / "docs/OPEN_HLS.md").read_text().splitlines() if ln.startswith(f"| {stage} |"))
        assert row.rstrip(" |").endswith(f"{st[key]['median']:,.0f}"), row
    assert f"{st['after the end record']['min']:,} to {st['after the end record']['max']:,}" in doc
    assert f"{st['per record']['min']} to 620" in doc


def test_the_other_documents_quote_the_runs_of_the_path():
    d, load = PATH["test"]["deadline"], PATH["load"]["load"]
    mean = f"{load['back_to_back']['mean']:,.0f} cycles"
    quotes("docs/VERIFICATION.md", f"{d['deadlines_tried']:,} times", f"the guard band is {d['guard']:,}",
           f"{len(PATH['test'])} scenarios on the test contract, {len(PATH['stress'])} on the second and {len(PATH['load'])} at the paper's load")
    quotes("docs/ASSUMPTIONS.md", f"The guard band of the deadline ({d['guard']:,} cycles at the anchor)", f"{d['longest_reaction']} cycles, over {d['deadlines_tried']:,} deadlines")
    quotes("docs/CONFORMANCE.md", f"a frame every {mean} at the paper's load", f"every one of {d['deadlines_tried']:,} deadlines")
    ages = PATH["test"]["overload"]["ages"]
    assert ages[4] - ages[3] == ages[5] - ages[4]
    quotes("docs/LANDSCAPE.md", mean, f"leaves {ages[4] - ages[3]} cycles after the one before it")
    quotes("docs/HARDWARE.md", f"{d['guard']:,} cycles for the anchor")


# ------------------------------------------------------------------------------------------- the overlay of the PYNQ-Z2
def test_the_document_of_the_overlay_quotes_its_runs():
    z = LEDGER["zynq_overlay"]["scenarios"]
    sm, me, st, cp = z["smoke"], z["memory"], z["stalled"], z["copy"]
    med = [f"{me[k]['for_the_ps']['median']:,.0f}" for k in ("quick", "ordinary", "slow")]
    quotes("docs/PYNQ_Z2.md",
           f"spends {sm['in_system']['median']:,.0f} cycles in the path (median) and takes {sm['for_the_ps']['median']:,.0f} from the driver's call",
           f"{med[0]}, {med[1]} and {med[2]} cycles per frame (median)",
           f"the base packets are in after {st['base_packets_sent_after']} cycles",
           f"{cp['copies']} copies of {cp['words']:,} words at random addresses and lengths", f"4,096 words in {cp['cycles_for_4096_words']:,} cycles")
    more = sm["for_the_ps"]["median"] - sm["in_system"]["median"]
    assert 250 < more < 350 and round(100 * more / sm["in_system"]["median"]) == 1       # about 300 cycles, one per cent
    quotes("README.md", f"{len(z)} scenario runs reproduce their record; every word as in the reference at any speed of the memory")
    quotes("docs/VERIFICATION.md", f"{len(z)} scenarios reproduce `ledger/zynq_overlay.json` number for number", f"no byte misplaced in {cp['copies']} copies")


# ------------------------------------------------------------------------------------------- the shell
def test_the_documents_quote_the_recorded_numbers_of_the_shell():
    import test_cosim
    import test_formal
    from test_overlay_flow import TIMER_MUTANTS
    cosim, formal = LEDGER["rtl_cosim"]["scenarios"], LEDGER["rtl_formal"]
    proof, cone, cos = len(test_formal.PROOF_MUTANTS), len(test_formal.CONE_MUTANTS), len(test_cosim.COSIM_MUTANTS)
    defects = proof + cone + cos
    proofs = [p for p in formal["proofs"] if p["kind"] == "prove"]
    covers = sum(p["covers"] for p in formal["proofs"] if p["kind"] == "cover")
    instances = sum(len(p["instances"]) for p in proofs)
    per_block = {p["block"]: p["assertions"] for p in proofs}
    cones, timers, t = len(formal["cones"]), len(TIMER_MUTANTS), SYNTH["total"]
    quotes("README.md",
           f"{defects} of {defects} caught: {proof} by a proof, {cone} by the cone check, {cos} by the co-simulation",
           f"{len(cosim)} scenario runs reproduce their record; outputs, counters",
           f"all {instances} instances proved by k-induction at the anchor parameters, {covers} covers reached; {cones} of {cones} cone checks pass",
           f"the shell {t['lut']} LUT, {t['ff']} FF, {t['bram36']} RAMB36, {t['bram18']} RAMB18",
           f"{timers} of {timers} mutated timers caught")
    quotes("docs/VERIFICATION.md",
           f"{defects} of {defects} caught: {proof} fail a proof, {cone} the cone check, {cos} the co-simulation",
           f"{len(cosim)} scenario runs",
           f"all {instances} instances proved at the anchor parameters ({sum(per_block.values())} assertions in {len(per_block)} blocks), {covers} of {covers} covers",
           f"all {timers} mutated timers",
           f"{t['lut']} LUTs, {t['ff']} flip-flops, {t['bram36']} RAMB36 and {t['bram18']} RAMB18")
    quotes("docs/LANDSCAPE.md", f"{t['lut']} LUTs")
    s, g = cosim, cosim["guard"]
    quotes("docs/SIMULATION.md",
           f"{s['deadline']['ages'][1]:,} cycles after it entered",
           f"the evidence queue reaches {s['backpressure']['probe']['max_occ_evidence']} of",
           f"{s['guard_no_guard']['retired_after_t_max'][1]} cycles after `T_max`",
           f"{-g['retired_after_t_max'][1]:,} cycles before `T_max`",
           f"({g['t_guard']:,} cycles for the anchor)",
           f"{s['smoke']['rows_replayed']}",
           f"{min(s['silent_producer']['ages']):,} to {max(s['silent_producer']['ages']):,} cycles",
           f"the slowest after {max(s['paced']['ages']):,} cycles")


# ------------------------------------------------------------------------------------------- the campaigns
def test_the_documents_quote_the_campaigns_of_the_kernels():
    full = LEDGER["model_campaign"]["full"]
    honest = [r for r in full.values() if r["campaign"] == "honest"]
    faults = [r for r in full.values() if r["campaign"] != "honest"]
    frames, ranks = sum(r["frames"] for r in honest), sum(r["rank_decisions"] for r in honest)
    injected = sum(a["frames"] for r in faults for a in r["attacks"])
    assert not any(a["escaped"] for r in faults for a in r["attacks"])
    quotes("README.md", f"{frames / 1e6:.1f} million honest frames", f"0 among {ranks / 1e6:.0f} million", f"0 of {injected / 1e6:.2f} million injected faults")
    quotes("docs/VERIFICATION.md", f"{frames / 1e6:.1f} million honest frames ({ranks / 1e6:.1f} million rank decisions)", f"{injected / 1e6:.2f} million injected faults")


# ------------------------------------------------------------------------------------------- commands
def commands(doc: str) -> list[str]:
    """The commands of a document: inline code, and the lines of its shell blocks without their comments."""
    lines = re.findall(r"`([^`\n]+)`", doc) + [ln.split(" #")[0] for block in re.findall(r"```bash\n(.*?)```", doc, re.S) for ln in block.splitlines()]
    return [part.strip() for ln in lines for part in re.split(r"&&|;", ln)]


@pytest.mark.parametrize("name", ["README.md", "CONTRIBUTING.md", "docs/VERIFICATION.md", "docs/SIMULATION.md", "docs/OPEN_HLS.md", "docs/HARDWARE.md",
                                  "docs/LANDSCAPE.md", "docs/PYNQ_Z2.md", "hw/README.md", "examples/README.md", "gnnacc/README.md"])
def test_every_make_target_and_script_a_document_names_exists(name):
    doc = (ROOT / name).read_text(encoding="utf-8")
    for cmd in commands(doc):
        words = cmd.split()
        while words and re.match(r"^[A-Z_]+=", words[0]):                 # variables in front of a command
            words = words[1:]
        if words[:1] == ["make"]:
            folder, words = (ROOT / words[2], words[3:]) if words[1:2] == ["-C"] else (ROOT, words[1:])
            targets = set(re.findall(r"^([\w-]+(?: [\w-]+)*):", (folder / "Makefile").read_text(), re.M))
            targets = {t for group in targets for t in group.split()}
            asked = [w for w in words if re.fullmatch(r"[a-z][\w-]*", w)]
            assert asked and set(asked) <= targets, f"{name}: `{cmd}`"
        for script in re.findall(r"(?:^|\s)((?:[\w-]+/)+[\w-]+\.(?:py|sh|tcl))\b", cmd):
            assert (ROOT / script).is_file() or (ROOT / name).parent.joinpath(script).is_file(), f"{name}: `{cmd}` ({script})"
