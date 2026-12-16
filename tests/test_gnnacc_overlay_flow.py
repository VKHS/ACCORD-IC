"""Control flow of the Ultra96 overlay build (gnnacc/ultra96_overlay) with stand-in tools.

tests/gnnacc_fakes/{vivado,v++} replace the AMD tools: the real create_overlay.tcl and shell
scripts run under tclsh against stub Tcl commands. This checks what the scripts decide (timing
gate, reset-polarity check, handoff selection, error exits, file hygiene), not Vivado itself.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FAKES = ROOT / "tests" / "gnnacc_fakes"
FIXTURES = ROOT / "tests" / "gnnacc_fixtures"

pytestmark = pytest.mark.skipif(not all(shutil.which(t) for t in ("tclsh", "zip", "unzip", "bash")),
                                reason="needs tclsh, zip and unzip")


@pytest.fixture
def tree(tmp_path):
    g = tmp_path / "gnnacc"
    for d in ("ultra96_overlay", "hls", "tools", "pynq"):
        shutil.copytree(ROOT / "gnnacc" / d, g / d, ignore=shutil.ignore_patterns("overlay_out_*", "gnnacc_q*",
                                                                                  "board_files", "__pycache__"))
    for f in (ROOT / "gnnacc").glob("*.sh"):
        shutil.copy2(f, g / f.name)
    (g / "ultra96_overlay" / "board_files" / "bdf").mkdir(parents=True)   # no network fetch
    return g


def run(cmd, tree, **env):
    e = dict(os.environ, PATH=f"{FAKES}:{os.environ['PATH']}", FAKE_FIXTURES=str(FIXTURES),
             FAKE_VPP_LOG=str(tree.parent / "vpp.log"), GNNACC_JOBS="1")
    e.update({k: str(v) for k, v in env.items()})
    return subprocess.run(["bash", *map(str, cmd)], cwd=tree.parent, env=e, capture_output=True, text=True,
                          timeout=120)


def outdir(tree, q=8):
    return tree / "ultra96_overlay" / f"overlay_out_q{q}"


def test_build_runs_hls_then_vivado_and_delivers_a_checked_pair(tree):
    r = run([tree / "ultra96_overlay" / "build_overlay.sh", 8], tree)
    assert r.returncode == 0, r.stdout + r.stderr
    o = outdir(tree)
    for f in ("gnnacc_q8.bit", "gnnacc_q8.hwh", "gnnacc_q8.xsa", "timing_summary.rpt", "utilization.rpt",
              "timing.json"):
        assert (o / f).is_file(), f
    t = json.loads((o / "timing.json").read_text())
    assert t["timing_met"] is True and t["qbits"] == 8 and t["wns_ns"] == 0.5 and t["pl_clock_mhz_requested"] == 100
    vpp = (tree.parent / "vpp.log").read_text()
    assert "--config hls_config_sweep_q8.cfg" in vpp and f"(cwd {tree / 'hls'})" in vpp
    assert "inspect" not in r.stderr and "OK" in r.stdout
    # second build: the IP exists, HLS is not run again
    (tree.parent / "vpp.log").unlink()
    assert run([tree / "ultra96_overlay" / "build_overlay.sh", 8], tree).returncode == 0
    assert not (tree.parent / "vpp.log").exists()


@pytest.mark.parametrize("env", [dict(FAKE_WNS=-0.123), dict(FAKE_WHS=-0.004)])
def test_negative_slack_stops_the_build_and_leaves_no_bitstream(tree, env):
    assert run([tree / "ultra96_overlay" / "build_overlay.sh", 8], tree).returncode == 0   # a good build first
    r = run([tree / "ultra96_overlay" / "build_overlay.sh", 8], tree, **env)
    assert r.returncode != 0
    assert "timing not met" in r.stdout + r.stderr
    o = outdir(tree)
    assert not (o / "gnnacc_q8.bit").exists() and not (o / "gnnacc_q8.hwh").exists()   # stale files removed
    t = json.loads((o / "timing.json").read_text())
    assert t["timing_met"] is False and t["allowed_to_fail"] is False


def test_allowed_timing_failure_writes_the_bitstream_and_says_so(tree):
    r = run([tree / "ultra96_overlay" / "build_overlay.sh", 8], tree, FAKE_WNS=-0.2, GNNACC_ALLOW_TIMING_FAIL=1)
    assert r.returncode == 0, r.stdout + r.stderr
    t = json.loads((outdir(tree) / "timing.json").read_text())
    assert t["timing_met"] is False and t["allowed_to_fail"] is True
    assert (outdir(tree) / "gnnacc_q8.bit").is_file()


@pytest.mark.parametrize("handoff", ["sub", "none"])
def test_a_missing_or_sub_design_handoff_is_replaced_from_the_xsa(tree, handoff):
    r = run([tree / "ultra96_overlay" / "build_overlay.sh", 8], tree, FAKE_HANDOFF=handoff)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "taking the top-level .hwh from the XSA" in r.stdout
    assert "zynq_ultra_ps_e" in (outdir(tree) / "gnnacc_q8.hwh").read_text()


@pytest.mark.parametrize("env,msg", [
    (dict(FAKE_EXT_RESET_HIGH=0), "active low"),
    (dict(FAKE_NO_BOARD=1), "board files were not found"),
    (dict(FAKE_NO_IPDEF=1), "No gnnacc IP definition"),
    (dict(FAKE_IMPL_STATUS="route_design ERROR"), "Implementation did not complete"),
])
def test_design_errors_stop_the_build(tree, env, msg):
    r = run([tree / "ultra96_overlay" / "build_overlay.sh", 8], tree, **env)
    assert r.returncode != 0
    assert msg in r.stdout + r.stderr
    assert not (outdir(tree) / "gnnacc_q8.bit").exists()


def test_argument_and_hls_errors(tree):
    r = run([tree / "ultra96_overlay" / "build_overlay.sh", 3], tree)
    assert r.returncode == 2 and "one of 1, 2, 4, 8" in r.stderr
    r = run([tree / "ultra96_overlay" / "build_overlay.sh", 4], tree, FAKE_VPP_RC=5)
    assert r.returncode == 5 and "HLS step failed" in r.stderr


def test_build_all_reports_each_q_and_stops_or_keeps_going(tree):
    r = run([tree / "ultra96_overlay" / "build_overlay_all.sh"], tree, QS="4 8")
    assert r.returncode == 0, r.stdout + r.stderr
    lines = [ln for ln in r.stdout.splitlines() if ln[:2] in ("4 ", "8 ")]
    assert len(lines) == 2 and all(" ok " in ln and '"timing_met": true' in ln for ln in lines)
    r = run([tree / "ultra96_overlay" / "build_overlay_all.sh"], tree, QS="2 8", FAKE_WNS=-1, KEEP_GOING=1)
    assert r.returncode == 1
    assert sum("FAILED" in ln for ln in r.stdout.splitlines()) == 2


def test_extract_from_xsa_prefers_the_top_level_handoff(tmp_path):
    xsa = tmp_path / "d.xsa"
    with zipfile.ZipFile(xsa, "w") as z:                   # sub-design first, larger than the top
        z.writestr("ip/sc/design_1_sc_ctrl_0.hwh", (FIXTURES / "hwh_subdesign.hwh").read_text() + " " * 5000)
        z.writestr("design_1.hwh", (FIXTURES / "hwh_top.hwh").read_text())
    out = tmp_path / "o.hwh"
    r = subprocess.run(["bash", ROOT / "gnnacc/ultra96_overlay/extract_from_xsa.sh", xsa, out], capture_output=True,
                       text=True)
    assert r.returncode == 0 and r.stdout.strip() == "design_1.hwh"
    assert "zynq_ultra_ps_e" in out.read_text()
    with zipfile.ZipFile(xsa, "w") as z:
        z.writestr("ip/sc/design_1_sc_ctrl_0.hwh", (FIXTURES / "hwh_subdesign.hwh").read_text())
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    r = subprocess.run(["bash", ROOT / "gnnacc/ultra96_overlay/extract_from_xsa.sh", xsa, out], capture_output=True,
                       text=True, env=dict(os.environ, TMPDIR=str(scratch)))
    assert r.returncode == 1 and "processing system" in r.stderr
    assert scratch.is_dir() and not any(scratch.iterdir())     # its work folder was made in TMPDIR and removed


def test_diagnose_reports_problems_and_a_clean_tree(tree):
    assert run([tree / "ultra96_overlay" / "build_overlay.sh", 8], tree).returncode == 0
    r = run([tree / "tools" / "diagnose_overlay_issue.sh", tree], tree)
    assert r.returncode == 0, r.stdout
    assert "overlay_out_q8 timing met" in r.stdout
    (outdir(tree) / "gnnacc_q8.hwh").unlink()
    os.chmod(tree / "RUN_OVERLAY.sh", 0o644)
    r = run([tree / "tools" / "diagnose_overlay_issue.sh", tree], tree)
    assert r.returncode == 1
    assert "has no gnnacc_q8.hwh" in r.stdout and "not executable" in r.stdout


def test_copy_scripts_dry_run(tree, tmp_path):
    assert run([tree / "ultra96_overlay" / "build_overlay.sh", 8], tree).returncode == 0
    o = outdir(tree)
    r = run([tree / "tools" / "scp_overlay_and_driver_to_ultra96.sh", o, "xilinx@10.0.0.9", "/home/xilinx/g8"], tree,
            DRY_RUN=1)
    assert r.returncode == 0, r.stderr
    scp = [ln for ln in r.stdout.splitlines() if ln.startswith("[dry-run] scp")][0]
    for f in ("gnnacc_q8.bit", "gnnacc_q8.hwh", "timing_summary.rpt", "timing.json", "gnnacc_pynq_driver.py",
              "gnnacc_ref.py", "block7_gnnacc.py", "gat_pl.py", "gnnacc_health.py", "gnnacc_ultra96_sanity.py",
              "gnnacc_ultra96_sanity.ipynb"):
        assert f in scp, f
    assert scp.endswith("xilinx@10.0.0.9:/home/xilinx/g8/")
    r = run([tree / "tools" / "scp_overlay_to_ultra96.sh", o, "gnnacc_q8", "xilinx@10.0.0.9"], tree, DRY_RUN=1)
    scp = [ln for ln in r.stdout.splitlines() if ln.startswith("[dry-run] scp")][0]
    assert "gnnacc_q8.bit" in scp and "gnnacc_pynq_driver.py" not in scp
    assert scp.endswith("xilinx@10.0.0.9:/home/xilinx/jupyter_notebooks/")
    shutil.copytree(ROOT / "gnnacc" / "notebooks", tree / "notebooks", ignore=shutil.ignore_patterns("runs"))
    r = run([tree / "tools" / "scp_overlay_and_driver_to_ultra96.sh", o], tree, DRY_RUN=1, WITH_NOTEBOOK=1)
    scp = [ln for ln in r.stdout.splitlines() if ln.startswith("[dry-run] scp")][0]
    assert "cifar100_gat_gnnacc_pl.ipynb" in scp and "gat_cifar.py" in scp
    (o / "gnnacc_q8.hwh").unlink()
    r = run([tree / "tools" / "scp_overlay_and_driver_to_ultra96.sh", o], tree, DRY_RUN=1)
    assert r.returncode == 1 and "same basename" in r.stderr
