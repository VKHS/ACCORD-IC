"""The open HLS flow (hls/bambu) and the Verilog it left in hw/gen (test contract) and models/digits/rtl (the network for digits).

* the generated Verilog belongs to the sources: the manifest names every source file of the two IPs, and none has
  changed since (comments aside); every file is the one the manifest describes;
* the two IPs fit the design: ports, address widths and module names;
* no access of an IP goes to a bus it does not have, and every non-blocking stream read is corrected;
* with the tool installed ($BAMBU or on the path), a new run gives the same files, and the defect that the build
  corrects still shows in the smallest case.
"""
import hashlib
import importlib.util
import json
import itertools
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from accord import shell, stream as st
from accord.demo import Digits, hls_test_contract

ROOT = Path(__file__).resolve().parents[1]


def _flow():
    """hls/bambu/build.py under a name of its own: hw/sbe has a build.py too."""
    spec = importlib.util.spec_from_file_location("accord_open_hls", ROOT / "hls" / "bambu" / "build.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


flow = _flow()
CONTRACT = {"test": hls_test_contract, "digits": lambda: Digits().contract}
kept = pytest.mark.parametrize("kind", sorted(flow.KEPT))
needs_tool = pytest.mark.skipif(flow.find_tool() is None, reason="needs Bambu (docs/OPEN_HLS.md; set BAMBU)")


def manifest(kind: str) -> dict:
    return json.loads((flow.KEPT[kind] / "manifest.json").read_text(encoding="utf-8"))


def ports(kind: str, module: str) -> dict:
    """Ports of the top module of a generated IP: name -> (direction, width)."""
    text = (flow.KEPT[kind] / f"{module}.v").read_text()
    body = text[text.index(f"module {module}("):]
    body = body[:body.index("endmodule")]
    return {m.group(3): (m.group(1), int(m.group(2)) + 1 if m.group(2) else 1)
            for m in re.finditer(r"^  (input|output) (?:\[(\d+):0\] )?(\w+);", body, re.M)}


@kept
def test_the_verilog_belongs_to_the_sources(kind):
    m, folder = manifest(kind), flow.KEPT[kind]
    assert m["sources"] == flow.source_digests(), f"hls/ has changed since {folder} was generated: run hls/bambu/build.py --contract {kind} --write"
    assert m["contract"] == CONTRACT[kind]().digest() and m["options"] == flow.OPTIONS
    assert m["tool"].endswith(flow.RELEASE) and len(m["revision"]) == 40
    assert {f.name for f in folder.iterdir()} - {"manifest.json"} == set(m["files"])
    for f, digest in m["files"].items():
        assert hashlib.sha256((folder / f).read_bytes()).hexdigest() == digest, f


def test_a_comment_is_no_new_hardware_and_an_edit_is():
    text = (ROOT / "hls" / "include" / "accord_trunk.h").read_text()
    assert flow.code_digest(text + "// a remark\n") == flow.code_digest(text) != flow.code_digest(text.replace("TRUNK_STEPS - 1", "TRUNK_STEPS - 2", 1))


def test_the_manifest_covers_each_ip_and_only_what_it_is_built_from():
    checker, producer = flow.ip_sources("checker"), flow.ip_sources("producer")
    assert "src/accord_checker.cpp" in checker and "src/accord_gate.cpp" in checker and "include/accord_certify.h" not in checker
    assert "include/accord_certify.h" in producer and not any("accord_checker" in f or "accord_gate" in f for f in producer)
    assert set(manifest("test")["sources"]) == set(checker) | set(producer)


@kept
def test_the_ports_fit_the_shell_and_the_wrappers(kind):
    aw = shell.parameters(CONTRACT[kind]())["AW_PAYLOAD"]
    chk, prd = ports(kind, "accord_checker_hls"), ports(kind, "accord_producer_hls")
    for p in (chk, prd):
        assert p["clock"] == p["reset"] == p["start_port"] == ("input", 1) and p["done_port"] == p["idle_port"] == ("output", 1)
        assert p["payload_address0"] == p["payload_address1"] == ("output", aw)
        assert p["counters_address0"] == ("output", 5) and max(st.PC_COUNT, st.CC_COUNT) <= 32
    for s in ("s_base", "s_evidence", "s_witness"):
        assert chk[f"{s}_TDATA"] == ("input", 33) and chk[f"{s}_TREADY"] == ("output", 1)
    assert chk["m_out_TDATA"] == ("output", 33) and chk["burst"] == ("input", 32) and chk["deadline_expired"] == chk["fault_in"] == ("input", 1)
    assert "payload_we0" not in chk and "payload_d0" not in chk         # the checker IP cannot write the payload buffer
    assert prd["payload_we0"] == ("output", 1) and "payload_q0" not in prd        # ... and the producer IP cannot read it
    assert prd["slack"] == ("input", 64) and prd["retired"] == prd["scheduler"] == ("input", 32)
    # every port of the generated module is connected in its wrapper, by name
    for which, p in (("checker", chk), ("producer", prd)):
        text = (ROOT / "hw" / "rtl" / f"accord_{which}_ip.v").read_text()
        inst = text[text.index(f"accord_{which}_hls hls ("):]
        assert set(re.findall(r"\.(\w+)\(", inst[:inst.index(");")])) == set(p), which


@kept
def test_the_two_ips_and_the_library_share_no_module_name(kind):
    folder = flow.KEPT[kind]
    mods = {f: re.findall(r"^module\s+(\w+)", (folder / f).read_text(), re.M) for f in ("accord_checker_hls.v", "accord_producer_hls.v", flow.LIBRARY)}
    every = [m for ms in mods.values() for m in ms]
    assert len(every) == len(set(every))
    assert all(m.startswith("chk_") or m == "accord_checker_hls" for m in mods["accord_checker_hls.v"])
    assert all(m.startswith("prd_") or m == "accord_producer_hls" for m in mods["accord_producer_hls.v"])
    # each file that initialises a memory is there, and belongs to one IP
    for which, pre in (("checker", "chk_"), ("producer", "prd_")):
        used = set(re.findall(r'"(\w+\.mem)"', (folder / f"accord_{which}_hls.v").read_text()))
        assert used == {f.name for f in folder.glob(f"{pre}*.mem")} and used


def test_every_stream_read_is_corrected_and_no_access_leaves_the_ip():
    for folder, (which, (_, reads)) in itertools.product(flow.KEPT.values(), flow.IPS.items()):
        text = (folder / f"accord_{which}_hls.v").read_text()
        assert text.count(flow.CANCELLED) == reads and not flow.PENDING.search(text)
        assert not re.search(r"MEMORY_CTRL", text)
    # the build refuses both when they come back
    sample = "assign started_0 = active & ~p_s_base_TVALID;\n"
    assert flow.corrected(3 * sample, "checker") == 3 * (flow.CANCELLED + "\n")
    with pytest.raises(RuntimeError, match="2 non-blocking stream reads"):
        flow.corrected(2 * sample, "checker")
    with pytest.raises(RuntimeError, match="bus the IP does not have"):
        flow.corrected(sample + "  BMEMORY_CTRLN #(.BITSIZE_in1(1)) x ();\n", "producer")


def test_names_of_the_tool_are_renumbered_in_order():
    text, ids = flow.renumbered("wire out_reg_429227; fu_top_429102_430001 x (.a(array_429227_0));")
    assert text == "wire out_reg_n1; fu_top_n2_n3 x (.a(array_n1_0));" and ids == {"429227": "n1", "429102": "n2", "430001": "n3"}
    assert "\n// Bambu executed" not in flow.without_banner("a\n// Bambu executed with: x\nb\n") and flow.prefixed("module a(x);\na b ();", "checker") == "module chk_a(x);\nchk_a b ();"


# ------------------------------------------------------------------------------------------- with the tool
@needs_tool
@kept
def test_a_new_run_of_the_tool_gives_the_same_files(kind):
    r = subprocess.run([sys.executable, str(ROOT / "hls" / "bambu" / "build.py"), "--contract", kind, "--check"], capture_output=True, text=True, timeout=1800)
    assert r.returncode == 0 and f"equal to {flow.KEPT[kind].relative_to(ROOT)}, file by file" in r.stdout, r.stdout + r.stderr


@needs_tool
@pytest.mark.skipif(shutil.which("iverilog") is None, reason="needs iverilog")
def test_the_defect_that_the_build_corrects_is_still_there(tmp_path):
    """40 words with pauses to a module that reads its stream without blocking: as generated it loses words, with the
    correction it does not. When a release passes as generated, the correction in hls/bambu/build.py can go."""
    exe = flow.find_tool()
    src = ROOT / "hls" / "bambu" / "axis_read.cpp"
    r = subprocess.run([*flow.tool_command(exe), str(src), "--top-fname=axis_read", *flow.OPTIONS, "-v1"], cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode == 0, (r.stdout + r.stderr)[-2000:]
    text = (tmp_path / "axis_read.v").read_text()

    def counted(body: str) -> tuple[int, int]:
        (tmp_path / "dut.v").write_text(body)
        subprocess.run(["iverilog", "-g2012", "-o", "tb", "dut.v", "panda_libtech.v", str(ROOT / "hls" / "bambu" / "axis_read_tb.v")], cwd=tmp_path, check=True)
        out = subprocess.run(["vvp", "tb"], cwd=tmp_path, capture_output=True, text=True).stdout
        return tuple(int(x) for x in re.search(r"(\d+) words taken at the pins, (\d+) counted", out).groups())
    fixed, n = flow.PENDING.subn(flow.CANCELLED, text)
    assert n == 1
    sent, kept = counted(text)
    assert sent == 40 and kept < 40, "the release no longer loses words"
    assert counted(fixed) == (40, 40)


def test_the_flow_says_what_is_missing():
    env = dict(os.environ, PATH="/nonexistent")
    env.pop("BAMBU", None)
    r = subprocess.run([sys.executable, str(ROOT / "hls" / "bambu" / "build.py")], capture_output=True, text=True, env=env)
    assert r.returncode == 2 and "bambu not found" in r.stderr and "OPEN_HLS.md" in r.stderr
