#!/usr/bin/env python3
"""Formal checks of the shell and of the control logic around the generated IPs (hw/rtl), with open tools.

    python3 hw/formal/run.py                 run everything, print a table
    python3 hw/formal/run.py --check         ... and compare with ledger/rtl_formal.json
    python3 hw/formal/run.py --write         ... and rewrite ledger/rtl_formal.json
    python3 hw/formal/run.py --only proofs   only the proofs (or: cones)

Two kinds of check:

proofs   SymbiYosys with the Z3 solver. Each RTL block carries its properties in an ``ifdef FORMAL`` section;
         the .sby files of this directory prove them by k-induction for every instance of the shell, with the
         parameters it has at the anchor (accord.shell.parameters), for the register blocks and the address
         decoder of hw/rtl/accord_path.v, for the DMA channels and the bridge of hw/rtl/accord_ultra96.v, and for the marks an
         instrument outside gets (accord_marker.v). verdict.v
         holds the shell itself to its timer. The covers run on small instances and must all be reached, which shows that
         the properties are not satisfied vacuously.

cones    Yosys on the shell at the anchor parameters. For every group of outputs the inputs in its cone of
         influence are listed from the flattened netlist (through registers and memories) and compared with
         the inputs the group is allowed to depend on. An input that is not in the cone of an output cannot
         influence it, whatever the two IPs and the PS do. This is how the layer separation of the paper's
         Fig. 1 is checked on the shell: nothing from the producer reaches the base path, the output path or
         the deadline timer, nothing at all holds the base engine's stream to the producer back, the read port of the
         payload buffer cannot change the memory, and the probe drives nothing but its own bus.

Tools: ``sby``, ``yosys`` and ``yosys-smtbmc`` if they are on the path, else the YoWASP builds
(``pip install yowasp-yosys z3-solver``).
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RTL = ["accord_axis_fifo.v", "accord_tdp_ram.v", "accord_probe.v", "accord_deadline_timer.v", "accord_frame_tap.v", "accord_pl_shell.v"]

# block, {task: the instances of the design it proves (None: covers on a small instance)}, what is proved
PROOFS = [
    ("axis_fifo", {"base": ["base_fifo", "out_fifo"], "witness": ["witness_fifo"], "evidence": ["evidence_fifo", "frame_tap.words"],
                   "numbers": ["frame_tap.numbers"], "read": ["dma.img.queue"], "write": ["dma.out.queue"], "cover": None},
     "capacity; one arbitrary word comes out unchanged, once and in order; master side stable"),
    ("frame_tap", {"prove": ["frame_tap"], "cover": None},
     "the base engine is never held back; a frame is taken whole or passed over whole, and every word of a taken one has its place"),
    ("tdp_ram", {"prove": ["payload_buffer"]}, "the read port returns what the write port wrote last and changes nothing"),
    ("deadline_timer", {"prove": ["deadline_timer"], "cover": None},
     "one arbitrary frame keeps its counter; elapsed and expired are its age; overflow stays"),
    ("verdict", {"prove": ["shell"], "cover": None},
     "the registers around the timer: `expired` rises in the same cycle as without them, and falls two cycles after a frame has left"),
    ("probe", {"prove": ["probe"], "cover": None},
     "AXI4-Lite responses; maxima follow their inputs; one arbitrary histogram bin counts its retirements"),
    ("ip_regs", {"prove": ["producer.regs", "checker_ip.regs"], "cover": None},
     "AXI4-Lite responses; every call of an IP was asked for, and none is begun twice; one arbitrary register byte and counter"),
    ("axil_decoder", {"prove": ["control"], "cover": None},
     "one answer per request, one at a time, from the block that was addressed; nothing reaches another block"),
    # around the accelerator on the Ultra96-V2 (hw/rtl/accord_ultra96.v)
    ("dma_mm2s", {"prove": ["dma.img"], "cover": None},
     "exactly the beats that hold a transfer's words, in bursts AXI allows; the queue takes every beat that comes; requests and words keep still"),
    ("dma_s2mm", {"prove": ["dma.out"], "cover": None},
     "every word at its place and none beyond the buffer, in bursts AXI allows whose beats are all there; requests and beats keep still"),
    ("reg_bridge", {"prove": ["bridge"], "cover": None},
     "one answer per beat from the block it names, the last one marked; an address beside the blocks reaches none and is an error; "
     "nothing is taken in reset"),
    # beside it, for an instrument on the supply rails (hw/measure/README.md)
    ("marker", {"prove": ["marker"], "cover": None},
     "one arbitrary frame is marked for as long as it is in the accelerator, an empty accelerator is not; an edge for every result"),
]

BASE_IN = ["s_base_tdata", "s_base_tlast", "s_base_tvalid", "m_base_tready"]
OUT_IN = ["s_out_tdata", "s_out_tlast", "s_out_tvalid", "m_out_tready"]
EVID_IN = ["s_evidence_tdata", "s_evidence_tlast", "s_evidence_tvalid", "m_evidence_tready"]
WIT_IN = ["s_witness_tdata", "s_witness_tlast", "s_witness_tvalid", "m_witness_tready"]
PA_IN = ["pa_addr", "pa_en", "pa_we", "pa_din"]
PB_IN = ["pb_addr", "pb_en"]
AXI_IN = ["s_axi_awaddr", "s_axi_awvalid", "s_axi_wvalid", "s_axi_bready", "s_axi_araddr", "s_axi_arvalid", "s_axi_rready"]
ENTER = ["enter_tvalid", "enter_tready"]
FRAME_IN = ["s_frame_tdata", "s_frame_tlast", "s_frame_tvalid", "m_frame_tready"]
HANDSHAKES = [*ENTER, "s_frame_tvalid", "m_frame_tready", "s_base_tvalid", "m_base_tready", "s_out_tvalid", "m_out_tready", "s_evidence_tvalid", "m_evidence_tready",
              "s_witness_tvalid", "m_witness_tready", "pa_en", "pa_we", "pb_en"]

# group of outputs: (outputs, inputs the group may depend on besides clk and rst_n)
CONES = {
    "base path": (["s_base_tready", "m_base_tdata", "m_base_tlast", "m_base_tvalid"], BASE_IN),
    "output path": (["s_out_tready", "m_out_tdata", "m_out_tlast", "m_out_tvalid"], OUT_IN),
    "deadline timer": (["expired", "retired"], [*ENTER, "s_out_tvalid", "m_out_tready"]),
    "stream of the base engine": (["s_frame_tready"], []),
    "frame tap": (["m_frame_tdata", "m_frame_tlast", "m_frame_tvalid"], FRAME_IN),
    "evidence queue": (["s_evidence_tready", "m_evidence_tdata", "m_evidence_tlast", "m_evidence_tvalid"], EVID_IN),
    "witness queue": (["s_witness_tready", "m_witness_tdata", "m_witness_tlast", "m_witness_tvalid"], WIT_IN),
    "payload write port": (["pa_dout"], PA_IN),
    "payload read port": (["pb_dout"], PA_IN + PB_IN),
    "probe": (["s_axi_awready", "s_axi_wready", "s_axi_bresp", "s_axi_bvalid", "s_axi_arready", "s_axi_rdata", "s_axi_rresp",
               "s_axi_rvalid"], HANDSHAKES + AXI_IN),
}
# an input that must be in the cone: the check would be empty if the netlist had lost the logic
MUST_REACH = {"frame tap": "s_frame_tdata", "base path": "s_base_tdata", "output path": "s_out_tdata", "deadline timer": "s_out_tvalid",
              "evidence queue": "s_evidence_tdata", "witness queue": "s_witness_tdata", "payload write port": "pa_din",
              "payload read port": "pa_din", "probe": "pb_en"}


def tool(*names: str) -> str | None:
    for n in names:
        if shutil.which(n):
            return n
    return None


def tools() -> dict:
    return {"sby": tool("sby", "yowasp-sby"), "yosys": tool("yosys", "yowasp-yosys"),
            "smtbmc": tool("yosys-smtbmc", "yowasp-yosys-smtbmc"), "z3": tool("z3")}


def missing() -> list[str]:
    return [k for k, v in tools().items() if v is None]


def version(cmd: str) -> str:
    out = subprocess.run([cmd, "-V"], capture_output=True, text=True).stdout.strip()
    return out.split("(")[0].strip() if out else cmd


def parameters_of(name: str, task: str) -> dict:
    """The parameters a .sby file sets for a task: its own ``chparam`` line, or the one all tasks share."""
    txt = (HERE / f"{name}.sby").read_text()
    m = re.search(rf"^{task}:\s*chparam (.*)$", txt, re.M) or re.search(r"^chparam (.*)$", txt, re.M)
    return {k: int(v) for k, v in re.findall(r"-set (\w+) (\d+)", m.group(1))} if m else {}


def properties(name: str) -> Path:
    """The file with the properties of a proof: the block itself, or a module of this directory that holds the block to them."""
    return HERE / f"{name}.v" if (HERE / f"{name}.v").is_file() else ROOT / "hw" / "rtl" / f"accord_{name}.v"


def run_proof(name: str, task: str, instances: list | None, build: Path, timeout: int) -> dict:
    t, source = tools(), properties(name)
    prefix = build / name
    t0 = time.time()
    cmd = [t["sby"], "-f", "--prefix", str(prefix), "--yosys", t["yosys"], "--smtbmc", t["smtbmc"], f"{name}.sby", task]
    try:
        p = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True, timeout=timeout)
        log, rc = p.stdout + p.stderr, p.returncode
    except subprocess.TimeoutExpired as e:
        log, rc = (e.stdout or b"").decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or ""), 124
    (build / f"{name}_{task}.log").write_text(log)
    kind = "cover" if instances is None else "prove"
    res = {"block": name, "task": task, "kind": kind, "status": "pass" if rc == 0 else ("timeout" if rc == 124 else "fail"),
           "parameters": parameters_of(name, task), "seconds": round(time.time() - t0, 1)}
    if kind == "prove":
        res["instances"] = instances
        res["method"] = "k-induction" if "successful proof by k-induction" in log else "none"
        m = re.findall(r"Trying induction in step (\d+)", log)
        res["assertions"] = len(re.findall(r"\bassert\s*\(", source.read_text().split("`ifdef FORMAL")[-1]))
        res["induction_depth"] = (max(map(int, m)) - min(map(int, m))) if m and rc == 0 else None
        if rc != 0:
            res["failed"] = sorted(set(re.findall(r"Assert failed in \w+: (\S+)", log)))
    else:
        res["covers_reached"] = len(set(re.findall(rf"Reached cover statement in step \d+ at \S+: ({source.name}\S+)", log)))
        res["covers"] = len(re.findall(r"\bcover\s*\(", source.read_text()))
        if res["covers_reached"] != res["covers"]:
            res["status"] = "fail"
    return res


def run_cones(build: Path) -> dict:
    """Input cones of every output group of the shell at its default (anchor) parameters."""
    t = tools()
    rel = build.relative_to(ROOT)
    lines = ["read_verilog -sv " + " ".join(f"hw/rtl/{f}" for f in RTL),
             "chparam -set FRAME_DROP 1 accord_pl_shell",         # as behind the base engine (hw/rtl/accord_system.v)
             "prep -flatten -top accord_pl_shell",
             # the payload memory as registers and multiplexers, so that its two ports have separate cones;
             # the other memories stay cells (a cell is taken to pass every input to every output)
             "memory_map t:$mem_v2 n:*payload_buffer* %i"]
    for i, (group, (outs, _)) in enumerate(CONES.items()):
        lines.append(f"select -set g{i} " + " ".join(f"o:{o}" for o in outs))
        lines.append(f"tee -q -o {rel}/cone_{i}.txt select -list @g{i} %ci* i:* %i")
    script = build / "cones.ys"
    script.write_text("\n".join(lines) + "\n")
    p = subprocess.run([t["yosys"], "-q", "-s", str(script.relative_to(ROOT))], cwd=ROOT, capture_output=True, text=True)
    (build / "cones.log").write_text(p.stdout + p.stderr)
    if p.returncode != 0:
        raise RuntimeError(f"yosys failed on the shell; see {build / 'cones.log'}")
    res = {}
    for i, (group, (outs, allowed)) in enumerate(CONES.items()):
        got = sorted({ln.strip().split("/")[-1] for ln in (build / f"cone_{i}.txt").read_text().splitlines() if "/" in ln})
        inputs = [x for x in got if x not in ("clk", "rst_n")]
        extra = sorted(set(inputs) - set(allowed))
        res[group] = {"outputs": outs, "inputs": inputs, "clock_reset": [x for x in got if x in ("clk", "rst_n")],
                      "not_allowed": extra, "status": "pass" if not extra and (group not in MUST_REACH or MUST_REACH[group] in inputs) else "fail"}
    return res


def all_inputs() -> list[str]:
    return ENTER + FRAME_IN + BASE_IN + OUT_IN + EVID_IN + WIT_IN + PA_IN + PB_IN + AXI_IN + ["s_axi_wdata", "s_axi_wstrb"]


def comparable(summary: dict) -> dict:
    """What a rerun must reproduce: statuses, methods and cones; not run times."""
    return {"proofs": [{k: v for k, v in p.items() if k != "seconds"} for p in summary.get("proofs", [])],
            "cones": summary.get("cones", {})}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", choices=["proofs", "cones"], default=None)
    ap.add_argument("--block", nargs="*", default=None, help="proofs of these blocks only")
    ap.add_argument("--build", type=Path, default=ROOT / "build" / "formal")
    ap.add_argument("--timeout", type=int, default=600, help="seconds per proof task")
    ap.add_argument("--json", type=Path, default=None, help="write the summary here")
    ap.add_argument("--check", action="store_true", help="compare with ledger/rtl_formal.json")
    ap.add_argument("--write", action="store_true", help="rewrite ledger/rtl_formal.json")
    args = ap.parse_args(argv)
    if missing():
        print("missing tools: " + ", ".join(missing()) + " (pip install yowasp-yosys z3-solver)", file=sys.stderr)
        return 2
    build = args.build.resolve()
    build.mkdir(parents=True, exist_ok=True)
    t = tools()
    summary: dict = {"tools": {"yosys": version(t["yosys"]), "solver": "z3", "flow": "SymbiYosys, k-induction (smtbmc)"}}
    ok = True
    if args.only in (None, "proofs"):
        summary["proofs"] = []
        for name, tasks, what in PROOFS:
            if args.block and name not in args.block:
                continue
            for task, instances in tasks.items():
                r = run_proof(name, task, instances, build, args.timeout)
                r["what"] = what
                summary["proofs"].append(r)
                ok &= r["status"] == "pass"
                if r["kind"] == "cover":
                    detail = f"{r['covers_reached']} of {r['covers']} covers reached on a small instance"
                elif r["status"] == "pass":
                    detail = f"{r['assertions']} assertions by {r['induction_depth']}-induction for {' and '.join(instances)}"
                else:
                    detail = "; ".join(r["failed"]) or "no proof"
                print(f"{r['status'].upper():5} {name:15} {task:8} {r['seconds']:6.1f} s  {detail}")
    if args.only in (None, "cones") and not args.block:
        summary["cones"] = run_cones(build)
        for group, r in summary["cones"].items():
            ok &= r["status"] == "pass"
            print(f"{r['status'].upper():5} cone of {group:19} <- " + ", ".join(r["inputs"])
                  + (f"   NOT ALLOWED: {', '.join(r['not_allowed'])}" if r["not_allowed"] else ""))
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(summary, indent=1) + "\n")
    ledger = ROOT / "ledger" / "rtl_formal.json"
    if args.write and ok:
        ledger.write_text(json.dumps(summary, indent=1) + "\n")
        print(f"wrote {ledger.relative_to(ROOT)}")
    if args.check:
        want = comparable(json.loads(ledger.read_text()))
        got = comparable(summary)
        if want != got:
            print("the results differ from ledger/rtl_formal.json", file=sys.stderr)
            ok = False
        else:
            print("the results equal ledger/rtl_formal.json")
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
