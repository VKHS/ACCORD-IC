"""C simulation of the HLS kernels against the Python reference.

The kernels in hls/ are plain C++17. Here they are compiled with g++ for two design points
(the anchor dimensions, and a second contract with other dimensions, sigma = 0, s_msg = 0 and a
20-bit shadow state), run on golden vectors written by scripts/make_golden.py, and attacked by
the testbench. The mutation tests then check that the suite can fail: each mutant is a small
edit of a kernel (a rounding rule, a skipped check, an off-by-one) and must be caught.

The same testbench also runs with every narrowed signal checked against the word length derived for it
(-DACCORD_RANGE_CHECK), and with stored words and datapaths passed through ap_int<W> as in synthesis
(-DACCORD_AP_INT; needs ap_int.h from ACCORD_AP_INCLUDE, GNNACC_AP_INCLUDE or $XILINX_HLS/include).

Skipped when g++ is not installed. ACCORD_FULL_MUTATION=1 runs every mutant instead of a sample.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HLS = ROOT / "hls"
GEN = ROOT / "contract" / "gen_contract.py"
GOLDEN = ROOT / "scripts" / "make_golden.py"
KINDS = ("test", "stress")
KERNEL_SOURCES = ("accord_checker.cpp", "accord_gate.cpp", "accord_frame.cpp", "accord_producer_top.cpp",
                  "accord_checker_top.cpp")

pytestmark = pytest.mark.skipif(shutil.which("g++") is None, reason="g++ not installed")


def sh(cmd, **kw):
    return subprocess.run([str(c) for c in cmd], capture_output=True, text=True, **kw)


def compile_tb(hls_dir: Path, include_dir: Path, exe: Path, opt: str = "-O2", extra=()):
    srcs = [hls_dir / "src" / s for s in KERNEL_SOURCES] + [hls_dir / "tb" / "tb_accord.cpp"]
    return sh(["g++", "-std=c++17", opt, "-Wall", "-Wextra", "-Wno-unknown-pragmas", "-Wno-unused-label", *extra,
               f"-I{hls_dir / 'include'}", f"-I{hls_dir / 'sim'}", f"-I{include_dir}", *srcs, "-o", exe])


def ap_include() -> Path | None:
    for cand in (os.environ.get("ACCORD_AP_INCLUDE"), os.environ.get("GNNACC_AP_INCLUDE"),
                 os.path.join(os.environ["XILINX_HLS"], "include") if os.environ.get("XILINX_HLS") else None):
        if cand and (Path(cand) / "ap_int.h").is_file():
            return Path(cand)
    return None


AP = ap_include()
AP_FLAGS = ("-DACCORD_AP_INT", "-Wno-unused-parameter", "-Wno-deprecated-declarations", f"-I{AP}")
needs_ap = pytest.mark.skipif(AP is None, reason="ap_int.h needed (ACCORD_AP_INCLUDE, GNNACC_AP_INCLUDE or XILINX_HLS)")


def narrowed_header(src: Path, dst: Path, name: str, bits: int) -> Path:
    """A copy of the generated header in which one derived width is replaced by ``bits``."""
    text = src.read_text()
    new, n = re.subn(rf"constexpr int {name} = \d+;", f"constexpr int {name} = {bits};", text)
    assert n == 1, name
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(new)
    return dst.parent


@pytest.fixture(scope="module")
def csim(tmp_path_factory):
    build = tmp_path_factory.mktemp("csim")
    for kind in KINDS:
        inc = build / f"include_{kind}"
        r = sh([sys.executable, GEN, f"--{kind}-contract", "--out", inc / "accord_contract.h"])
        assert r.returncode == 0, r.stderr
        r = sh([sys.executable, GOLDEN, "--contract", kind, "--out", build / f"golden_{kind}.txt", "--scale", "0.5",
                "--stats", build / f"stats_{kind}.json"])
        assert r.returncode == 0, r.stderr
        r = compile_tb(HLS, inc, build / f"tb_{kind}")
        assert r.returncode == 0, r.stderr
        assert r.stderr == "", f"compiler warnings:\n{r.stderr}"
    return build


def run_tb(build: Path, kind: str):
    return sh([build / f"tb_{kind}", build / f"golden_{kind}.txt"])


@pytest.mark.parametrize("kind", KINDS)
def test_kernels_match_the_python_reference_bit_for_bit(csim, kind):
    r = run_tb(csim, kind)
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr
    assert r.stdout.rstrip().endswith("PASS")
    m = re.search(r"golden checks: (\d+), mismatches: (\d+)", r.stdout)
    assert m and int(m.group(2)) == 0
    assert int(m.group(1)) > 50_000          # the comparison really ran over the vectors
    a = re.search(r"attack checks: (\d+), failures: (\d+)", r.stdout)
    assert a and int(a.group(2)) == 0 and int(a.group(1)) > 100
    t = re.search(r"top-level checks: (\d+), failures: (\d+)", r.stdout)
    assert t and int(t.group(2)) == 0 and int(t.group(1)) > 100


@pytest.mark.parametrize("kind", KINDS)
def test_golden_suite_covers_every_outcome(csim, kind):
    st = json.loads((csim / f"stats_{kind}.json").read_text())
    for key, floor in dict(exits=5, commits=30, noncommits=10, rescues=4, refusals=10, range_fail=2,
                           deadline_fail=2, checker_fault=2, replay_fail=4, ties=4, forged=4, trunk=4).items():
        assert st[key] >= floor, (key, st[key])
    reasons = set(st["rejected_reasons"])
    assert reasons >= {"frame", "epoch", "dest", "digest", "request", "rescue_flag", "cardinality", "masks",
                       "closure", "tie_flag", "rescue_predicate"}
    assert st["max_cycles"] > 80_000                # a frame that overruns T_MAX is in the suite


# ---------------------------------------------------------------------------- word lengths
@pytest.mark.parametrize("kind", KINDS)
def test_every_narrowed_signal_fits_its_derived_width(csim, tmp_path, kind):
    exe = tmp_path / "tb_range"
    r = compile_tb(HLS, csim / f"include_{kind}", exe, opt="-O1", extra=("-DACCORD_RANGE_CHECK",))
    assert r.returncode == 0 and r.stderr == "", r.stderr
    res = sh([exe, csim / f"golden_{kind}.txt"])
    assert res.returncode == 0 and res.stdout.rstrip().endswith("PASS"), res.stdout[-2000:] + res.stderr
    assert "ACCORD_W" not in res.stderr
    assert re.search(r"golden checks: \d+, mismatches: 0", res.stdout)


@pytest.mark.parametrize("name,bits", [("W_SCORE_ACC", 14), ("W_TRUNK_ACC", 9), ("W_MSG_SCALED", 10)])
def test_the_range_check_stops_on_a_width_that_is_too_small(csim, tmp_path, name, bits):
    inc = narrowed_header(csim / "include_test" / "accord_contract.h", tmp_path / "inc" / "accord_contract.h", name, bits)
    exe = tmp_path / "tb_range"
    r = compile_tb(HLS, inc, exe, opt="-O1", extra=("-DACCORD_RANGE_CHECK",))
    assert r.returncode == 0, r.stderr
    res = sh([exe, csim / "golden_test.txt"])
    assert res.returncode != 0 and "does not fit" in res.stderr and f"{bits} bits" in res.stderr


@needs_ap
@pytest.mark.parametrize("kind", KINDS)
def test_kernels_match_the_reference_with_ap_int_storage_and_datapaths(csim, tmp_path, kind):
    """Stored words are ap_int<10> / ap_int<8> / ap_int<SHADOW_BITS> and every accumulator passes through
    ap_int<W_*>, as in synthesis: the results are still those of the 64-bit reference."""
    exe = tmp_path / "tb_ap"
    r = compile_tb(HLS, csim / f"include_{kind}", exe, opt="-O1", extra=AP_FLAGS)
    assert r.returncode == 0, r.stderr[-3000:]
    res = sh([exe, csim / f"golden_{kind}.txt"])
    assert res.returncode == 0 and res.stdout.rstrip().endswith("PASS"), res.stdout[-2000:] + res.stderr
    assert re.search(r"golden checks: \d+, mismatches: 0", res.stdout)
    assert re.search(r"top-level checks: \d+, failures: 0", res.stdout)


@needs_ap
def test_an_ap_int_width_that_is_too_small_changes_the_results(csim, tmp_path):
    inc = narrowed_header(csim / "include_test" / "accord_contract.h", tmp_path / "inc" / "accord_contract.h", "W_SCORE_ACC", 14)
    exe = tmp_path / "tb_ap"
    r = compile_tb(HLS, inc, exe, opt="-O1", extra=AP_FLAGS)
    assert r.returncode == 0, r.stderr[-3000:]
    res = sh([exe, csim / "golden_test.txt"])
    assert res.returncode == 1 and res.stdout.rstrip().endswith("FAIL")


def test_vectors_for_another_contract_are_refused(csim):
    r = sh([csim / "tb_test", csim / "golden_stress.txt"])
    assert r.returncode == 2 and "kernels were built for" in r.stderr


# ------------------------------------------------------------------- two IPs, physically separate
PRODUCER_IP = ("src/accord_producer_top.cpp",)
CHECKER_IP = ("src/accord_checker_top.cpp", "src/accord_checker.cpp", "src/accord_gate.cpp")
_INC = re.compile(r'#include\s+"([^"]+)"')


def include_closure(files) -> set:
    """Every project header the given sources pull in, directly or through other headers."""
    seen, todo = set(), [HLS / f for f in files]
    while todo:
        for h in _INC.findall(todo.pop().read_text()):
            if h not in seen and (HLS / "include" / h).is_file():
                seen.add(h)
                todo.append(HLS / "include" / h)
    return seen


def test_producer_and_checker_ips_share_no_certification_or_grant_code():
    """Paper Sec. 3: producer and checker are distinct HLS IPs generated from the same manifest, so grant
    authority and recomputation are physically separate. The producer IP is built without the checker, the
    gate, the grant token and the message kernels; the checker IP without the producer's certification."""
    producer, checker = include_closure(PRODUCER_IP), include_closure(CHECKER_IP)
    assert not producer & {"accord_checker.h", "accord_gate.h", "accord_token.h", "accord_graph.h", "accord_frame.h"}
    assert not checker & {"accord_certify.h", "accord_frame.h"}
    assert "accord_certify.h" in producer and {"accord_checker.h", "accord_gate.h", "accord_token.h"} <= checker
    # the HLS script builds each IP from exactly these sources, and no source belongs to both
    tcl = (HLS / "scripts" / "run_hls.tcl").read_text()
    m = re.search(r"producer \[list ([^\]]+)\].*?checker\s+\[list ([^\]]+)\]", tcl, re.S)
    assert m and tuple(m.group(1).split()) == PRODUCER_IP and tuple(m.group(2).split()) == CHECKER_IP
    assert not set(PRODUCER_IP) & set(CHECKER_IP)
    # what both sides include is the generated contract and plain formats, nothing that decides a grant
    shared = (producer & checker) - {"accord_contract.h"}
    assert shared == {"accord_arith.h", "accord_types.h", "accord_witness.h", "accord_stream.h", "accord_top.h",
                      "accord_policy.h", "accord_rescue.h", "accord_hls.h", "accord_tables.h"}
    assert "accord_trunk.h" in producer                     # the checker has no trunk: it gets the evidence, and judges


@pytest.mark.parametrize("name,files,call", [
    ("producer", PRODUCER_IP, "u32 r = 0; int o = 0; i64 s = -1; accord_producer(a, a, a, mem, &r, &o, &s, pc);"),
    ("checker", CHECKER_IP, "bool e = false; u32 b = 1; accord_checker(a, a, a, a, mem, &e, &e, &b, cc);"),
])
def test_each_ip_links_from_its_own_sources_alone(csim, tmp_path, name, files, call):
    """Each IP is a complete program by itself: no symbol of the other side is needed to link it."""
    main = tmp_path / "main.cpp"
    main.write_text('#include "accord_top.h"\nusing namespace accord;\n'
                    "int main(int argc, char**) {\n  static axis_stream a; static u32 pc[PC_COUNT], cc[CC_COUNT], mem[PAYLOAD_WORDS];\n"
                    "  (void)argc; (void)pc; (void)cc; (void)mem;\n"
                    f"  if (argc > 9) {{ {call} }}\n  return 0;\n}}\n")
    r = sh(["g++", "-std=c++17", "-O1", "-Wall", "-Wextra", "-Wno-unknown-pragmas", "-Wno-unused-label", f"-I{HLS / 'include'}",
            f"-I{HLS / 'sim'}", f"-I{csim / 'include_test'}", *[HLS / f for f in files], main, "-o", tmp_path / name])
    assert r.returncode == 0, r.stderr[-3000:]
    assert sh([tmp_path / name]).returncode == 0


def test_the_checker_ip_reads_the_payload_buffer_in_the_replay_loop_only():
    """Paper Fig. 1: the payload buffer has a guarded read port, and payload is read only after a grant. In the
    checker IP the port is named in one statement, the read of a member of a Graph Commit Table entry; the port
    is read-only by type, and the producer IP only writes."""
    text = (HLS / "src" / "accord_checker_top.cpp").read_text()
    body = text[text.index("void accord_checker("):]
    code = [ln.split("//")[0].strip() for ln in body.splitlines() if not ln.strip().startswith(("//", "#pragma"))]
    hits = [ln for ln in code if re.search(r"\bpayload\b", ln)]
    assert len(hits) == 2 and "const u32 payload[PAYLOAD_WORDS]" in hits[0] and hits[1] == "sound.put_bit(bit, read_payload_row(payload, id, epoch, j, rows));"
    replay = body[body.index("if (due >= 0) {"):body.index("gate.relate(due, g, rows, all);")]
    assert replay.count("read_payload_row(payload, id, epoch, j, rows)") == 1
    assert "const GctEntry g = gct.entry(due);" in replay and "const int j = g.members[m];" in replay and "if (!fetched.has_bit(bit)) {" in replay and "fetched.put_bit(bit, true);" in replay
    # a destination is due only once its grant has been taken into the table
    assert body.count("due = g.dest;") == 1
    granted = body[body.index("if (reason == R_ACCEPTED && gct.allocate(g)) {"):]
    assert granted.index("due = g.dest;") < granted.index("}\n")
    producer = (HLS / "src" / "accord_producer_top.cpp").read_text()
    assert "read_payload_row" not in producer and producer.count("store_payload(payload, id, epoch, i, sums);") == 1
    # the rows are written before a record names them
    assert producer.index("store_payload(payload, id, epoch, i, sums);") < producer.index("producer_certify(id, epoch, zB, rank, sc, order, limit, m_witness, cnt);")


def test_only_the_checker_translation_unit_can_form_a_grant_tag():
    text = (HLS / "src" / "accord_checker.cpp").read_text()
    assert "kSecret" in text and "tag_of" in text
    for f in list((HLS / "include").glob("*.h")) + [HLS / "src" / "accord_gate.cpp", HLS / "src" / "accord_frame.cpp"]:
        assert "kSecret" not in f.read_text(), f.name


# ------------------------------------------------------------------------------- mutants
# (name, file, old text, new text, contracts on which the mutant must die)
M = "test", "stress"
MUTANTS = [
    ("rne tie-to-even flipped", "include/accord_arith.h", "(rem == half && (q & 1) == 1)", "(rem == half && (q & 1) == 0)", M),
    ("rne_div tie flipped", "include/accord_arith.h", "(twice == n && (q & 1) == 1)", "(twice == n && (q & 1) == 0)", M),
    ("crc feedback term lost", "include/accord_arith.h", "(crc << 8) ^ (x << 12) ^ (x << 5) ^ x", "(crc << 8) ^ (x << 12) ^ (x << 5)", M),
    # the checker
    ("checker skips tie flag", "src/accord_checker.cpp", "if (f.tie_needed != w.tie_claim) return R_TIE_FLAG;", "", M),
    ("checker skips closure", "src/accord_checker.cpp", "if (!f.closed) return R_CLOSURE;", "", M),
    ("checker skips rescue predicate", "src/accord_checker.cpp", "if (rescue && !budget_.admit(w.dest)) return R_RESCUE_PREDICATE;", "", M),
    ("checker skips digest", "src/accord_checker.cpp", "if (!sealed) return R_DIGEST;", "(void)sealed;", M),
    ("checker allows a second verdict per destination", "src/accord_checker.cpp", "|| decided_.has(w.dest)", "", M),
    ("checker bounds products of negative keys by the wrong ends", "src/accord_checker.cpp", "dl += static_cast<i32>((kn ? qh : ql) * (qn ? kh : kl));",
     "dl += static_cast<i32>(ql * (qn ? kh : kl));", M),
    ("checker looks at one member of two", "src/accord_checker.cpp", "((above_a | tie_a) & (above_b | tie_b))", "(above_a | tie_a)", M),
    ("checker takes one member for the other", "src/accord_checker.cpp", "is_b = last & member & (turn == nmem - 1)", "is_b = last & member & (turn == 0)", M),
    ("checker bounds the upper half of the pool with the planes of the lower one", "src/accord_checker.cpp", "(slot < 8 ? low : high)", "low", M),
    ("checker ignores the evidence epoch", "src/accord_checker.cpp", "|| epoch != epoch_ || frame != frame_", "", M),
    ("checker accepts the wrong tie order", "src/accord_checker.cpp", " < t);", " != t);", M),
    ("checker does not charge a rescue", "include/accord_rescue.h", "        total += OMEGA[dest];\n", "", M),
    ("digest leaves the last planes out", "include/accord_witness.h", "n < WIT_WORDS - 1; ++n) {\n        ACCORD_PIPELINE\n        crc", "n < WIT_WORDS - 2; ++n) {\n        ACCORD_PIPELINE\n        crc", M),
    # the gate
    ("gate deadline off by one", "src/accord_gate.cpp", "cycles <= T_MAX", "cycles < T_MAX", M),
    ("gate skips the payload CRC", "src/accord_gate.cpp", "if (ev.row_crc[j] != static_cast<i32>(payload_crc(ev.P[j]))) return 3;", "", M),
    ("gate skips payload ownership", "src/accord_gate.cpp", "if (ev.row_id[j] != j) return 2;", "", M),
    ("gate skips the payload epoch", "src/accord_gate.cpp", "if (ev.row_epoch[j] != epoch) return 1;", "", M),
    ("gate skips the payload frame ID", "src/accord_gate.cpp", "if (ev.row_frame[j] != frame) return 4;", "", M),
    ("GCT accepts any tag", "src/accord_gate.cpp", "&& checker_verify_token(g)", "", M),
    ("gate skips RangeOK", "src/accord_gate.cpp", "out.adm_ok && out.replay_ok && out.range_ok &&", "out.adm_ok && out.replay_ok &&", M),
    ("gate skips Adm_C", "src/accord_gate.cpp", "const bool ok = out.adm_ok && out.replay_ok", "const bool ok = out.replay_ok", M),
    ("gate ignores a checker fault", "src/accord_gate.cpp", "&& out.deadline_ok && out.checker_ok", "&& out.deadline_ok", M),
    ("the correction is visible without a commit", "include/accord_gate.h", "zB + (c_commit != 0 ? dz : static_cast<i64>(0))", "zB + dz + 0 * c_commit", M),
    # certification
    ("gap scheduler breaks ties to the last slot", "include/accord_certify.h", "const bool best = d > far;", "const bool best = worth & (d >= far);", M),
    ("a distance of zero gains nothing", "include/accord_certify.h", "const bool worth = (over >= 0) & (depth < DB);", "const bool worth = (over > 0) & (depth < DB);", M),
    ("a new query plane leaves the other bounds as they are", "include/accord_certify.h", "WQ += 1; whole_pool = true; }", "WQ += 1; }", M),
    ("certifier bounds products of negative keys by the wrong ends", "include/accord_certify.h", "pl += static_cast<i32>((kn ? qh : ql) * (qn ? kh : kl));",
     "pl += static_cast<i32>(ql * (qn ? kh : kl));", M),
    ("equal candidates rank by slot instead of the tie order", "include/accord_certify.h", "const u64 low = static_cast<u64>((LOW ^ tie) & LOW);",
     "const u64 low = static_cast<u64>((LOW ^ s) & LOW) + 0 * static_cast<u64>(tie);", ("stress",)),
    ("q6 proposal ignored", "include/accord_certify.h", "if (W == 0) {", "if (false) {", M),
    ("the second best is forgotten when a new best comes", "include/accord_certify.h", "second = top ? first : (next ? w : second);", "second = next ? w : second;", M),
    ("the second best takes the slot of nobody when a new best comes", "include/accord_certify.h", "at_second = top ? at_first : (next ? s : at_second);",
     "at_second = next ? s : at_second;", M),
    ("omission bound loses one unit", "include/accord_rescue.h", "<< S_OUT) + 2", "<< S_OUT) + 1", M),
    ("head distance looks at three channels of four", "include/accord_rescue.h", "four += d < 0 ? -d : d;", "four += l == 3 ? 0 : (d < 0 ? -d : d);", M),
    ("a rescue ignores what the whole graph can add to a rival", "include/accord_rescue.h", "- omega_bound(l, ALL);", "- 0 * omega_bound(l, ALL);", M),
    # messages and the correction
    ("a message reaches two words of four of the shadow sum", "include/accord_graph.h", "pool[g + k] = two(", "pool[g + k % 2] = two(", M),
    ("the head leaves half of the channels out", "include/accord_graph.h", "if constexpr (HEAD_WORDS == 2) p += head_products(", "if constexpr (HEAD_WORDS == 2) p += 0 * head_products(", M),
    ("shadow saturation dropped", "include/accord_graph.h", "two(sat(sa, SHADOW_BITS), sat(sb, SHADOW_BITS))", "two(sa, sb)", ("stress",)),
    ("shadow state keeps the frame before", "include/accord_graph.h", "const bool fresh = empty;", "const bool fresh = false;", M),
    ("both neighbours get the basis of the first", "include/accord_graph.h", "(m == 0 ? basis0 : basis1) + r", "basis0 + r + 0 * basis1", M),
    ("ReLU removed", "include/accord_graph.h", "two(even > 0 ? even : 0, odd > 0 ? odd : 0)", "two(even, odd)", M),
    ("RangeOK looks at one side", "include/accord_graph.h", "((v <= OUT_RANGE) & (v >= -OUT_RANGE))", "(v <= OUT_RANGE)", M),
    ("the lower of two paired products keeps its borrow", "include/accord_tables.h", "sum_a = static_cast<i32>((s - low) >> 18);", "sum_a = static_cast<i32>(s >> 18);", M),
    # the trunk
    ("two payload bytes change places", "include/accord_trunk.h",
     "to_lane(rounded(first(x), SP, PAY_BITS), 0) | to_lane(rounded(second(x), SP, PAY_BITS), 1)",
     "to_lane(rounded(first(x), SP, PAY_BITS), 1) | to_lane(rounded(second(x), SP, PAY_BITS), 0)", M),
    ("the trunk uses half of the lattice words", "include/accord_trunk.h", ": a) + a0 + a1, W_TRUNK_ACC);", ": a) + a0 + 0 * a1, W_TRUNK_ACC);", M),
    ("trunk rounds by truncation", "include/accord_trunk.h", "const i32 v = down + (up ? 1 : 0),", "const i32 v = down,", M),
    ("trunk rounds a half up", "include/accord_trunk.h", "((rest == half) & ((down & 1) != 0))", "(rest == half)", M),
    ("a trunk word outside its format wraps", "include/accord_trunk.h", "(above == 0) | (above == -1) ? v :", "true ? v :", ("test",)),
    # the policy
    ("exit test is strict", "include/accord_policy.h", "r.margin() >= THETA_EXIT", "r.margin() > THETA_EXIT", M),
    ("rival ties go to the last class", "include/accord_policy.h", "(z > zb)", "(z >= zb)", M),
    ("winner ties go to the last class", "include/accord_policy.h", "(z > za)", "(z >= za)", M),
    # the functional frame
    ("checker cycles mis-counted", "src/accord_frame.cpp", "cycles += COST_CHECKER;", "cycles += COST_CHECKER + 1;", M),
    ("replay cycles dropped", "src/accord_frame.cpp", "cycles += static_cast<i64>(COST_REPLAY) * v.grant.nmem;", "", M),
    # the two IP top levels (stream to stream)
    ("checker IP takes records of another frame", "src/accord_checker_top.cpp",
     "const bool mine = wn == WIT_WORDS && head_is(wbuf[0], id, epoch);", "const bool mine = wn == WIT_WORDS;", M),
    ("checker IP takes evidence of another frame", "src/accord_checker_top.cpp",
     "const bool mine = evidence.whole() && head_is(evidence.head, id, epoch);", "const bool mine = evidence.whole();", M),
    ("packets of the same frame ID in another epoch pass", "include/accord_stream.h",
     "& 0x0FFFFFFFu) == 0; }", "& static_cast<u32>(ID_MASK)) == 0; }", M),
    ("checker IP ignores the non-reuse window", "src/accord_checker_top.cpp",
     "if (head_id(recent[n]) == static_cast<int>(id)) id_ok = false;", "{}", M),
    ("checker IP never looks at the deadline timer", "src/accord_checker_top.cpp", "*deadline_expired", "false", M),
    ("checker IP ignores the fault input", "src/accord_checker_top.cpp", "*fault_in", "false", M),
    ("checker IP accepts evidence outside the q10 format", "src/accord_checker_top.cpp", "have = mine && evidence.ok;", "have = mine;", M),
    ("checker IP holds half of an evidence word against the format", "src/accord_checker_top.cpp",
     "in_format(sext(w & 0xFFFFu, 16), BR) & in_format(sext(w >> 16, 16), BR)", "in_format(sext(w >> 16, 16), BR)", M),
    ("checker IP takes a record whose seal is broken", "src/accord_checker_top.cpp", "record_digest(wbuf) == w.digest", "true", M),
    ("checker IP checks a record before its evidence", "src/accord_checker_top.cpp", "if (!wfull || (mine && !have)) {", "if (!wfull) {", M),
    ("checker IP takes a flood without limit", "src/accord_checker_top.cpp",
     "(ended || taken >= MAX_RECORDS))) {", "(ended || taken >= MAX_RECORDS + 100))) {", M),
    ("checker IP closes every output packet", "src/accord_checker_top.cpp", "const bool close = out_count >= burst_now;",
     "const bool close = true;", M),
    ("producer IP sends records for an exiting frame", "src/accord_producer_top.cpp", "if (!leaves && !skipped) producer_certify(", "if (!skipped) producer_certify(", M),
    # the payload buffer and the frame window
    ("replay reads a row of the wrong source", "include/accord_stream.h",
     "    const int at = payload_at(id, j);\n    const u32 tag", "    const int at = payload_at(id, (j + 1) % N);\n    const u32 tag", M),
    ("replay reads the slot of another frame", "include/accord_stream.h",
     "    const int at = payload_at(id, j);\n    const u32 tag", "    const int at = payload_at(id + 1, j);\n    const u32 tag", M),
    ("replay takes a row with any CRC", "include/accord_stream.h", "static_cast<u32>(crc) | (static_cast<u32>(j) << 16) : tag;", "(x & 0xFFFFu) | (static_cast<u32>(j) << 16) : tag;", M),
    ("replay takes a row of any owner", "include/accord_stream.h", "static_cast<u32>(crc) | (static_cast<u32>(j) << 16) : tag;", "static_cast<u32>(crc) | (x & 0xFFFF0000u) : tag;", M),
    ("replay takes a row of any epoch and frame", "include/accord_stream.h", "static_cast<u32>(crc) | (static_cast<u32>(j) << 16) : tag;", "static_cast<u32>(crc) | (static_cast<u32>(j) << 16) : (x | (tag & 0u));", M),
    ("replay reads a granted row once per grant", "src/accord_checker_top.cpp", "if (!fetched.has_bit(bit)) {", "if (true) {", M),
    ("replay forgets that a row was wrong", "src/accord_checker_top.cpp", "all = all && sound.has_bit(bit);", "all = sound.has_bit(bit);", M),
    ("replay reads every row of the slot", "src/accord_checker_top.cpp",
     "                    bool all = true;\n",
     "                    bool all = true;\n                    for (int j = 0; j < N; ++j) { read_payload_row(payload, id, epoch, j, rows); cnt[CC_ROWS] += 1; }\n", M),
    ("producer IP ignores the frame window", "src/accord_producer_top.cpp",
     "if (ahead >= NONREUSE) return;", "", M),
    ("producer IP writes the rows into the next slot", "src/accord_producer_top.cpp",
     "store_payload(payload, id, epoch, i, sums);", "store_payload(payload, id + 1, epoch, i, sums);", M),
    ("the frame window is one frame too wide", "src/accord_producer_top.cpp",
     "if (ahead >= NONREUSE) return;", "if (ahead > NONREUSE) return;", M),
    # frames that left the gate before the producer came to them, and frames it never sees
    ("producer IP works for a frame that has left", "src/accord_producer_top.cpp", "if (!leaves && !skipped) producer_certify(", "if (!leaves) producer_certify(", M),
    ("producer IP sends the evidence of a frame that has left", "src/accord_producer_top.cpp", "        if (left) continue;\n", "", M),
    ("producer IP skips a frame that is still in the gate", "src/accord_producer_top.cpp",
     "bool left = ahead < 0;", "bool left = ahead <= 0;", M),
    ("producer IP counts the frames itself", "src/accord_producer_top.cpp", "        number = axis_word(s_frame.read());\n",
     "        static u32 own = 0;\n        s_frame.read();\n        number = own++;\n", M),
    ("an exit is counted as skipped", "src/accord_producer_top.cpp", "const bool skipped = !leaves && left;", "const bool skipped = left;", M),
]
# Equivalent in practice, so not listed: the level scheduler's "minimum depth" filter. Over 25 711 level
# steps (random and tie-heavy destinations) the ambiguous candidates were never at different depths.
# Evidence of a frame that has left arrives while the next one is served only when time passes; C simulation has none, so what
# the checker IP does with it then is tested on the generated RTL (hw/path/run.py: the counters of ``overload`` and ``stream``).
# These change every occurrence. C simulation shows a pin with one level per frame, so a single look less is no
# difference here (hw/path moves the pins while the generated RTL runs); and the tie order is compared for both members
# of a claim, of which the second alone decides when the first ranks above it.
EVERYWHERE = {"checker IP never looks at the deadline timer", "checker IP ignores the fault input", "checker accepts the wrong tie order"}
SAMPLE = {"rne tie-to-even flipped", "checker skips tie flag", "checker accepts the wrong tie order",
          "checker ignores the evidence epoch", "gate deadline off by one", "gate skips the payload CRC",
          "GCT accepts any tag", "omission bound loses one unit", "shadow saturation dropped",
          "exit test is strict", "rival ties go to the last class", "q6 proposal ignored",
          "gate skips the payload frame ID", "the correction is visible without a commit", "checker IP takes records of another frame",
          "packets of the same frame ID in another epoch pass", "checker IP ignores the non-reuse window",
          "checker IP never looks at the deadline timer", "checker IP accepts evidence outside the q10 format",
          "replay reads a row of the wrong source", "replay takes a row of any epoch and frame",
          "replay reads every row of the slot", "producer IP ignores the frame window",
          "producer IP skips a frame that is still in the gate", "producer IP counts the frames itself"}


def _selected():
    full = os.environ.get("ACCORD_FULL_MUTATION") == "1"
    return [m for m in MUTANTS if full or m[0] in SAMPLE]


@pytest.mark.parametrize("name,rel,old,new,kinds", _selected(), ids=[m[0] for m in _selected()])
def test_mutant_is_caught(csim, tmp_path, name, rel, old, new, kinds):
    work = tmp_path / "hls"
    shutil.copytree(HLS, work)
    f = work / rel
    src = f.read_text()
    assert src.count(old) >= 1, f"mutation site not found: {old!r}"
    f.write_text(src.replace(old, new, -1 if name in EVERYWHERE else 1))
    for kind in kinds:
        exe = tmp_path / f"tb_{kind}"
        r = compile_tb(work, csim / f"include_{kind}", exe, opt="-O1")
        assert r.returncode == 0, r.stderr
        res = sh([exe, csim / f"golden_{kind}.txt"])
        # caught: the testbench reports FAIL, or stops because a packet it waits for never arrives
        assert res.returncode != 0 and not res.stdout.rstrip().endswith("PASS"), \
            f"mutant {name!r} survived on the {kind} contract"


def test_mutation_sites_exist_in_the_sources():
    for name, rel, old, _, _ in MUTANTS:
        assert old in (HLS / rel).read_text(), name


# ----------------------------------------------------------------------------- generator
def test_generated_header_is_reproducible_and_checked(tmp_path):
    out = tmp_path / "accord_contract.h"
    assert sh([sys.executable, GEN, "--test-contract", "--out", out]).returncode == 0
    assert sh([sys.executable, GEN, "--test-contract", "--out", out, "--check"]).returncode == 0
    out.write_text(out.read_text() + "// edited\n")
    assert sh([sys.executable, GEN, "--test-contract", "--out", out, "--check"]).returncode == 1


def test_generator_refuses_an_inconsistent_manifest(tmp_path):
    sys.path.insert(0, str(ROOT))
    from accord.demo import hls_test_contract
    d = hls_test_contract().to_dict()
    bad = json.loads(json.dumps(d))
    bad["tie_source"][1], bad["tie_coord"][1] = bad["tie_source"][0], bad["tie_coord"][0]    # not a strict order
    p = tmp_path / "bad.json"
    p.write_text(json.dumps(bad))
    r = sh([sys.executable, GEN, "--manifest", p, "--out", tmp_path / "x.h"])
    assert r.returncode != 0 and "tie_source" in r.stderr
    bad = json.loads(json.dumps(d))
    bad["lut"][0][0][0][0][0] = 3                            # degree outside {0, 1, 2}
    p.write_text(json.dumps(bad))
    r = sh([sys.executable, GEN, "--manifest", p, "--out", tmp_path / "x.h"])
    assert r.returncode != 0 and "lut" in r.stderr


# ------------------------------------------------------------------- a deployed contract (manifest)
def test_a_manifest_gives_the_same_vectors_and_the_make_target_runs(tmp_path):
    sys.path.insert(0, str(ROOT))
    from accord.demo import hls_test_contract
    manifest = tmp_path / "contract.json"
    manifest.write_text(hls_test_contract().to_json())
    a, b = tmp_path / "builtin.txt", tmp_path / "manifest.txt"
    assert sh([sys.executable, GOLDEN, "--contract", "test", "--out", a, "--scale", "0.2"]).returncode == 0
    assert sh([sys.executable, GOLDEN, "--contract", manifest, "--out", b, "--scale", "0.2"]).returncode == 0
    assert a.read_bytes() == b.read_bytes()                  # the manifest round trip loses nothing
    r = sh([sys.executable, GOLDEN, "--contract", tmp_path / "missing.json", "--out", tmp_path / "c.txt"])
    assert r.returncode != 0 and "manifest" in r.stderr
    if shutil.which("make"):                                  # header from the manifest, vectors, build, run
        r = sh(["make", "--no-print-directory", "-C", HLS, "csim-manifest", f"MANIFEST={manifest}",
                f"BUILD={tmp_path / 'build'}", "SCALE=0.2"])
        assert r.returncode == 0, r.stdout[-2000:] + r.stderr
        assert re.search(r"golden checks: \d+, mismatches: 0", r.stdout) and r.stdout.rstrip().endswith("PASS")
        r = sh(["make", "--no-print-directory", "-C", HLS, "csim-manifest"])
        assert r.returncode == 2 and "usage" in r.stderr


@pytest.mark.skipif(shutil.which("make") is None, reason="needs make")
def test_a_design_point_of_ones_own_simulates(tmp_path):
    """Neither the kernels nor the suites are tied to the built-in contracts: another number of tokens, other word
    lengths and a small exit threshold. What such a contract cannot show is named and does not fail; two manifests
    built one after the other do not meet; more tokens than the kernels have flags for do not compile."""
    sys.path.insert(0, str(ROOT))
    from accord.config import Anchor
    from accord.contract import Contract
    small = Contract.random(5, a=Anchor(N=6, D=32, DC=8, DS=4, DM=8, BR=10, BP=6), ncls=4, sigma=0, theta_exit=5000, s_msg=6, s_out=8, classes=(1, 1, 1))
    near = Contract.random(5, ncls=10, sigma=4, theta_exit=40, s_msg=8, s_out=8, classes=(3, 2, 2))

    def simulate(name, c):
        (tmp_path / f"{name}.json").write_text(c.to_json())
        return sh(["make", "--no-print-directory", "-C", HLS, "csim-manifest", f"MANIFEST={tmp_path / name}.json", f"BUILD={tmp_path / 'build'}", "SCALE=0.2"])
    for name, c in (("small", small), ("near", near), ("small", small)):
        r = simulate(name, c)
        assert r.returncode == 0 and r.stdout.rstrip().endswith("PASS"), name + r.stdout[-2000:] + r.stderr[-2000:]
        assert f"contract {c.digest()}" in r.stdout and re.search(r"golden checks: \d+, mismatches: 0", r.stdout), name
    assert "not reached with this contract" in simulate("small", small).stdout
    many = Contract.random(5, a=Anchor(N=160, D=32, DC=8, DS=4, DM=8), ncls=4, theta_exit=1_000_000)
    r = simulate("many", many)
    assert r.returncode != 0 and "two words of 64 bits" in r.stderr
