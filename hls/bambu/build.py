#!/usr/bin/env python3
"""Verilog of the two IPs from the HLS sources, with an open-source HLS tool: Bambu (PandA, Politecnico di Milano).

    python3 hls/bambu/build.py                      both IPs for the test contract, into build/bambu/test
    python3 hls/bambu/build.py --contract digits    for the network of models/digits
    python3 hls/bambu/build.py --contract stress    the second design point
    python3 hls/bambu/build.py --contract load      the paper's architecture under the paper's load
    python3 hls/bambu/build.py --contract my.json   a contract of your own (Contract.to_json()), into build/bambu/my
    ... --write      into the folder the repository keeps for that contract: hw/gen (test), models/digits/rtl (digits)
    ... --check      the same, compared with that folder file by file
    ... --period 4   a schedule for this clock period and no other (below), into build/
    ... --plain      the state machines as the tool writes them, to compare (below), into build/

The sources are the ones Vitis HLS builds (hls/scripts/run_hls.tcl); checker.cpp and producer.cpp next to this file
only give the two top-level functions a plain name and this tool's interface directives. What comes out, per
contract:

    accord_checker_hls.v, accord_producer_hls.v   the two IPs; the modules of an IP carry its prefix (chk_, prd_)
    accord_hls_lib.v                              the tool's module library, as far as the two IPs use it
    *.mem                                         initial contents of the memories ($readmemb, by file name)
    manifest.json                                 tool, options, contract, sources and what the tool reports

Two things are done to the tool's output:

* One line is corrected, in every stream that is read without blocking. In the release used here such a read, when the
  stream is empty, stays pending and swallows the next word, which nobody then sees (hls/bambu/axis_read.cpp reproduces
  it in a few lines). ``corrected`` below cancels the pending read; the number of places is checked, so a release that
  writes this module differently is noticed.
* The state machine is written as one register bit per state (controller.py). Few register inputs are then left behind more
  than ten levels of logic, and 9 % of the LUTs are saved (docs/OPEN_HLS.md has the numbers). With Verilator installed the
  two forms are compared in every state.

The board's clock is 5 ns. The schedule is made for 3.65 ns: 27 % of the period stay free for what the tool does not
know, the reserve Vitis HLS keeps by default. The tool's library has no ZU3EG, so its delays are those of a device of
the same family of LUTs and DSP blocks in the fastest grade, and the schedule is not a timing statement about the board.
The cycles are a property of the schedule, and hw/path counts them in the generated Verilog.

Whether the tool finds a schedule in which a loop starts an iteration every cycle can hang on a few hundredths of a
nanosecond, in either direction. If a loop of an IP misses it at 3.65 ns, the periods next to it are tried as well, and
the schedule with the fewest slow loops is taken. The manifest says which period each IP has.

The executable is taken from --bambu, $BAMBU or the path (docs/OPEN_HLS.md says where to get it).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
HLS = ROOT / "hls"
KEPT = {"test": ROOT / "hw" / "gen", "digits": ROOT / "models" / "digits" / "rtl"}      # the Verilog the repository carries
MANIFESTS = {"digits": ROOT / "models" / "digits" / "contract.json"}
sys.path.insert(0, str(ROOT))

sys.path.insert(0, str(HERE))
import controller                                                                                    # noqa: E402

RELEASE = "2026.11"
DEVICE = "xcku060-3ffva1156"
CLOCK_NS, RESERVE = 5, 0.27                                          # the board's clock, and the part of it the schedule leaves free
PERIODS = (round(CLOCK_NS * (1 - RESERVE), 2), 3.8, 3.5, 4.0)        # what the IPs are scheduled for: the first, unless a loop asks for another
IPS = {"checker": ("chk_", 3), "producer": ("prd_", 1)}             # prefix; streams that are read without blocking
SLOW = {"checker": 10, "producer": 6}                                # loops that cannot start an iteration every cycle (docs/OPEN_HLS.md says which)
LIBRARY = "accord_hls_lib.v"
BUILT_IN = ("test", "stress", "load")                                # the contracts of accord.demo


# ------------------------------------------------------------------------------------------- sources
def ip_sources(which: str) -> list[str]:
    """Every file of hls/ the translation unit of an IP includes, itself first, as paths relative to hls/."""
    seen, todo = [], [HERE / f"{which}.cpp"]
    while todo:
        f = todo.pop(0)
        if f in seen:
            continue
        seen.append(f)
        for name in re.findall(r'#include\s+"([^"]+)"', f.read_text(encoding="utf-8")):
            todo += [p for p in (HLS / "include" / name, HLS / "src" / name) if p.is_file()]
    return [f.relative_to(HLS).as_posix() for f in seen]


def code_digest(text: str) -> str:
    """SHA-256 of C++ source without its comments and with blank space collapsed: a new comment is no new hardware."""
    text = re.sub(r"//[^\n]*|/\*.*?\*/", " ", text, flags=re.S)
    return hashlib.sha256(" ".join(text.split()).encode()).hexdigest()


def source_digests() -> dict:
    return {f: code_digest((HLS / f).read_text(encoding="utf-8")) for f in sorted({s for w in IPS for s in ip_sources(w)})}


# ------------------------------------------------------------------------------------------- the tool
OPTIONS = ["--std=c++17", "--compiler=I386_CLANG16", "-O2", "--generate-interface=INFER", f"--device-name={DEVICE}", "--do-not-chain-memories"]
ONE_BIT_PER_STATE = "--fsm-encoding=one-hot"                         # the form controller.py reads


def find_tool(given: str | None = None) -> str | None:
    for cand in (given, os.environ.get("BAMBU"), "bambu"):
        if cand and shutil.which(cand):
            return shutil.which(cand)
    return None


def tool_version(exe: str) -> tuple[str, str]:
    text = subprocess.run([*tool_command(exe), "--version"], capture_output=True, text=True).stdout
    m = re.search(r"PandA\s+(\S+)\s+-\s+Revision\s+([0-9a-f]+)", text)
    return (m.group(1), m.group(2)) if m else ("unknown", "")


def tool_command(exe: str) -> list[str]:
    """How to start the tool: an installed tree wants its settings.sh first, the released AppImage does not."""
    settings = Path(exe).resolve().parents[1] / "settings.sh"
    if settings.is_file():
        return ["bash", "-c", f'source "{settings}" && exec "{exe}" "$@"', "bambu"]
    return [exe]


def run_tool(exe: str, which: str, contract_dir: Path, work: Path, timeout: int, period: float, options: list) -> Path:
    """One IP through the tool, in a new directory. Returns the directory."""
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    cmd = [*tool_command(exe), str(HERE / f"{which}.cpp"), f"--top-fname=accord_{which}_hls", *options, f"--clock-period={period:g}", "-v2",
           f"-I{HLS / 'include'}", f"-I{HLS / 'src'}", f"-I{contract_dir}"]
    r = subprocess.run(cmd, cwd=work, capture_output=True, text=True, timeout=timeout)
    (work / "log.txt").write_text(r.stdout + r.stderr, encoding="utf-8")
    if r.returncode != 0 or not (work / f"accord_{which}_hls.v").is_file():
        errors = [ln.strip() for ln in (r.stdout + r.stderr).splitlines() if "error" in ln.lower()]
        raise RuntimeError(f"{which}: the tool failed (exit {r.returncode}); {'; '.join(errors[:3])[:600]}; see {work / 'log.txt'}")
    return work


def report(log: str) -> dict:
    """What the tool says about the schedule of an IP. The last block is the top level, the ones before it are
    functions that were not taken into it."""
    def number(what: str) -> int:
        got = re.findall(what + r":?\s+(\d+)", log)
        return int(got[-1]) if got else -1
    fast, loops = len(re.findall(r"\bII=1 solution found", log)), len(re.findall(r"\bII=\d+ solution found|pipelining not possible for loop", log))
    return {"states": number("Number of states"), "loops_every_cycle": fast, "other_loops": loops - fast,
            "flip_flops": number(r"Total number of flip-flops in function \S+")}


def schedule(exe: str, which: str, contract_dir: Path, work: Path, timeout: int, periods: tuple, options: list) -> tuple[Path, float]:
    """One IP with the period of these at which the fewest loops are slow; the first that leaves none but those that always
    are ends the search. Returns the directory and the period."""
    best = None
    for k, period in enumerate(periods):
        where = run_tool(exe, which, contract_dir, work / f"{which}_{period:g}", timeout, period, options)
        slow = report((where / "log.txt").read_text(encoding="utf-8"))["other_loops"]
        best = min(best or (slow, k), (slow, k))
        if slow <= SLOW[which]:
            break
    return work / f"{which}_{periods[best[1]]:g}", periods[best[1]]


# ------------------------------------------------------------------------------------ the tool's output
PENDING = re.compile(r"assign started_0 = active & ~p_\w+_TVALID;")
CANCELLED = "assign started_0 = active & ~done_port[0];"


def corrected(text: str, which: str) -> str:
    """The generated Verilog with the pending read of an empty stream cancelled (see the module text), and the check
    that every memory access of the IP goes to a memory of the IP. When the tool cannot tell which array a pointer
    points into (two branches that update different elements of an array are enough: the compiler joins them into one
    access through a chosen pointer), it sends the access to a bus. These IPs have no such bus, and the access would
    read zero."""
    lost = re.findall(r"^  B?MEMORY_CTRLN?\b", text, re.M)
    if lost:
        raise RuntimeError(f"{which}: {len(lost)} memory accesses go to a bus the IP does not have: the source chooses between "
                           "array elements in a way the tool cannot follow (hls/bambu/build.py, corrected)")
    text, n = PENDING.subn(CANCELLED, text)
    want = IPS[which][1]
    if n != want:
        raise RuntimeError(f"{which}: {n} non-blocking stream reads found in the generated Verilog, {want} expected; "
                           f"is this Bambu {RELEASE}? (hls/bambu/build.py, corrected)")
    return text


def without_banner(text: str) -> str:
    """The tool opens each file with a banner that holds the date and the command line; both would change a file
    that is otherwise the same. The manifest names tool and options instead."""
    lines = text.splitlines(keepends=True)
    keep = [ln for ln in lines if not re.match(r"//\s+(Code created using PandA|Bambu executed with)", ln)]
    return "".join(ln.rstrip() + "\n" for ln in keep)


def renumbered(text: str) -> tuple[str, dict]:
    """The tool names things after numbers of its own, which start somewhere else in every run. Here they count
    from n1 in the order in which they appear, so that the same sources give the same file."""
    assert not re.search(r"'[bdh][0-9a-fA-F]*_", text), "a literal with underscores would be taken for a name"
    ids: dict = {}
    return re.sub(r"(?<=_)\d{6}(?!\d)", lambda m: ids.setdefault(m.group(0), f"n{len(ids) + 1}"), text), ids


def prefixed(text: str, which: str) -> str:
    """Two IPs in one design must not share module names: every module but the top gets the prefix of its IP."""
    pre, top = IPS[which][0], f"accord_{which}_hls"
    names = sorted(set(re.findall(r"^\s*module\s+(\w+)", text, re.M)) - {top}, key=len, reverse=True)
    return re.sub(r"\b(" + "|".join(names) + r")\b", lambda m: pre + m.group(1), text)


def library_modules(text: str) -> tuple[str, dict]:
    """The library file as its head and its modules, by name. Each is wrapped in an include guard."""
    parts = re.split(r"(?=^// This component is part of the PANDA/BAMBU IP LIBRARY)", text, flags=re.M)
    mods = {}
    for p in parts[1:]:
        mods[re.search(r"^module\s+(\w+)", p, re.M).group(1)] = p.rstrip() + "\n\n"
    return parts[0].rstrip() + "\n\n", mods


def assemble(works: dict, out: Path, meta: dict, plain: bool = False) -> int:
    """The files of both IPs into one directory, with the manifest. Returns how often the two forms of the state machines were
    compared (0 without Verilator, and when they are left as they are)."""
    if out.exists():
        for old in [*out.glob("accord_*.v"), *out.glob("*.mem"), out / "manifest.json"]:
            old.unlink(missing_ok=True)
    out.mkdir(parents=True, exist_ok=True)
    note = ("// Generated from the C++ sources in hls/ by hls/bambu/build.py; do not edit. manifest.json in this directory\n"
            "// names the tool, its options, the contract and the sources.\n")
    head, library, reports, machines, texts = "", {}, {}, {}, {}
    for which, work in works.items():
        text = without_banner((work / f"accord_{which}_hls.v").read_text(encoding="utf-8"))
        text, ids = renumbered(corrected(text, which))
        text = prefixed(text, which)
        for m in sorted(work.glob("*.mem")):
            name = re.sub(r"(?<=_)\d{6}(?!\d)", lambda x: ids[x.group(0)], m.name)
            assert text.count(f'"{name}"') >= 1, m.name
            text = text.replace(f'"{name}"', f'"{IPS[which][0]}{name}"')
            (out / f"{IPS[which][0]}{name}").write_bytes(m.read_bytes())
        if not plain:
            tools = text
            text, machines[which] = controller.rewrite(tools)
            texts[which] = (tools, text, work / "controller")
        (out / f"accord_{which}_hls.v").write_text(note + text, encoding="utf-8")
        h, mods = library_modules(without_banner((work / "panda_libtech.v").read_text(encoding="utf-8")))
        head = head or h
        for name, body in mods.items():
            if library.setdefault(name, body) != body:
                raise RuntimeError(f"the two IPs come with different versions of library module {name}")
        reports[which] = report((work / "log.txt").read_text(encoding="utf-8"))
    (out / LIBRARY).write_text(note + head + "".join(library[k] for k in sorted(library)), encoding="utf-8")
    files = sorted([*out.glob("accord_*.v"), *out.glob("*.mem")])
    manifest = {**meta, "corrected_stream_reads": {w: n for w, (_, n) in IPS.items()}, "state_machines": machines, "report": reports,
                "sources": source_digests(), "files": {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in files}}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
    if plain or shutil.which("verilator") is None:
        return 0
    with ThreadPoolExecutor(len(texts)) as pool:
        return sum(pool.map(lambda t: controller.compare(*t), texts.values()))


# -------------------------------------------------------------------------------------------- driver
def contract_header(contract: str, out: Path) -> str:
    """accord_contract.h of a contract; returns the fingerprint of the contract."""
    gen = [sys.executable, str(ROOT / "contract" / "gen_contract.py"), "--out", str(out)]
    gen += [f"--{contract}-contract"] if contract in BUILT_IN else ["--manifest", str(MANIFESTS.get(contract, contract))]
    r = subprocess.run(gen, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip())
    return re.search(r"contract ([0-9a-f]{16})", r.stdout).group(1)


def build(contract: str, out: Path, work: Path, exe: str, timeout: int = 1800, periods: tuple = PERIODS, plain: bool = False) -> dict:
    fingerprint = contract_header(contract, work / "include" / "accord_contract.h")
    options = OPTIONS if plain else [*OPTIONS, ONE_BIT_PER_STATE]
    with ThreadPoolExecutor(len(IPS)) as pool:
        got = dict(zip(IPS, pool.map(lambda w: schedule(exe, w, work / "include", work, timeout, periods, options), IPS)))
    version, revision = tool_version(exe)
    n = assemble({w: where for w, (where, _) in got.items()}, out, {"tool": f"Bambu (PandA) {version}", "revision": revision, "options": options,
                 "schedule_ns": {w: period for w, (_, period) in got.items()}, "contract": fingerprint}, plain)
    return {**json.loads((out / "manifest.json").read_text(encoding="utf-8")), "compared": n}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--contract", default="test", help="test, digits, stress, load or a contract manifest (.json)")
    ap.add_argument("--out", type=Path, default=None, help="where the Verilog goes")
    ap.add_argument("--bambu", default=None, help="the tool's executable")
    ap.add_argument("--period", type=float, default=None, help=f"clock period to schedule for, in ns (default {PERIODS[0]:g}, the {CLOCK_NS} ns of the "
                    f"board's clock less a reserve of {100 * RESERVE:.0f} %%, or one next to it). Less gives shorter paths and more cycles")
    ap.add_argument("--plain", action="store_true", help="leave the state machines as the tool writes them")
    ap.add_argument("--write", action="store_true", help="regenerate the folder the repository keeps for this contract")
    ap.add_argument("--check", action="store_true", help="compare the result with that folder")
    args = ap.parse_args(argv)
    exe = find_tool(args.bambu)
    if exe is None:
        print("bambu not found: give --bambu or set BAMBU (docs/OPEN_HLS.md says where to get the tool)", file=sys.stderr)
        return 2
    name = args.contract if args.contract in BUILT_IN else Path(args.contract).stem
    if (args.write or args.check) and args.contract not in KEPT:
        ap.error("the repository keeps the Verilog of " + " and ".join(KEPT))
    if (args.write or args.check) and (args.period is not None or args.plain):
        ap.error("the repository keeps the schedule this script finds, with rewritten state machines; anything else goes to build/ or to --out")
    kept = KEPT.get(args.contract)
    work = ROOT / "build" / "bambu" / name
    out = kept if args.write else (args.out or work / "verilog")
    m = build(args.contract, out.resolve(), work / "work", exe, periods=(args.period,) if args.period else PERIODS, plain=args.plain)
    for which, r in m["report"].items():
        print(f"{which:9} {r['states']} states at {m['schedule_ns'][which]:g} ns, {r['loops_every_cycle']} loops that start an iteration every cycle, "
              f"{r['other_loops']} others")
    if not args.plain:
        print("state machines rewritten with one bit per state" + (f" and compared with the tool's in {m['compared']:,} settings" if m["compared"] else
                                                                   "; not compared with the tool's (needs verilator)"))
    print(f"{m['tool']}, contract {m['contract']}: {len(m['files'])} files in {out}")
    if args.check:
        want = json.loads((kept / "manifest.json").read_text(encoding="utf-8"))
        where = kept.relative_to(ROOT)
        diff = sorted(f for f in {*want["files"], *m["files"]} if want["files"].get(f) != m["files"].get(f))
        if diff or want["contract"] != m["contract"]:
            print(f"{where} differs in {len(diff)} files: {', '.join(diff[:5])}", file=sys.stderr)
            return 1
        print(f"equal to {where}, file by file")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
