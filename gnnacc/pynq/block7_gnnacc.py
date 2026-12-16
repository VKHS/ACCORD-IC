"""
block7_gnnacc.py — load a GNNACC overlay and return a checked driver
====================================================================

Replaces "Block 7" (the overlay-loading cell) of the CIFAR-100 notebooks. Paste-in cell:

    from block7_gnnacc import load_gnnacc
    S = load_gnnacc()                  # finds gnnacc_q*.bit next to the notebook
    acc, allocate, QBITS = S.driver, S.allocate, S.qbits

What it checks before any data reaches the IP
  * the .bit and the .hwh of the same basename are both present (PYNQ needs the top-level
    block-design handoff; the error names the fix when it is missing);
  * the overlay exposes an IP whose name contains "gnnacc" (an overlay built for another design,
    e.g. one with mmult_top_0, is reported as such);
  * one clear_state() call succeeds; for a revision >= 1 bitstream its status word reports the
    Q bits and the status-layout revision, which are checked against the file name and against
    ``qbits=`` when given. A revision-0 (earlier) bitstream does not report Q: it is then taken
    from ``qbits=`` or the file name, and the session says so.

backend="emulated" runs the same code against gnnacc_emulated.EmulatedOverlay (bit-exact NumPy
model, no board): the notebook can be smoke-tested on a PC.
"""
from __future__ import annotations

import glob
import os
import re
from dataclasses import dataclass, field
from typing import Any, Callable, List, Optional

from gnnacc_pynq_driver import GNNACCDriver, qbits_from_bitfile


@dataclass
class GNNACCSession:
    overlay: Any
    driver: GNNACCDriver
    allocate: Callable[..., Any]
    qbits: int
    revision: int
    ip_name: str
    bitfile: str
    backend: str
    notes: List[str] = field(default_factory=list)

    def summary(self) -> str:
        s = (f"[GNNACC] backend={self.backend} bitfile={os.path.basename(self.bitfile)} ip={self.ip_name} "
             f"Q={self.qbits} status-revision={self.revision}")
        return "\n".join([s] + [f"[GNNACC] note: {n}" for n in self.notes])


def find_bitfile(folder: str = ".", bitfile: Optional[str] = None) -> str:
    """The bitstream to load: ``bitfile`` (relative to ``folder``) or the only gnnacc_q*.bit there."""
    if bitfile:
        path = bitfile if os.path.isabs(bitfile) else os.path.join(folder, bitfile)
        if not os.path.isfile(path):
            raise FileNotFoundError(f"{path} not found (copy the .bit and the .hwh of the same basename here)")
        return path
    cands = sorted(glob.glob(os.path.join(folder, "gnnacc_q*.bit")))
    if len(cands) == 1:
        return cands[0]
    if not cands:
        raise FileNotFoundError(f"no gnnacc_q*.bit in {os.path.abspath(folder)}; pass bitfile=")
    raise FileNotFoundError("several bitstreams found, pass bitfile= one of: "
                            + ", ".join(os.path.basename(c) for c in cands))


def _hwh_for(bitfile: str) -> str:
    return re.sub(r"\.bit$", ".hwh", bitfile)


def load_gnnacc(bitfile: Optional[str] = None, *, folder: str = ".", backend: str = "board",
                ip_name: Optional[str] = None, qbits: Optional[int] = None, timeout_s: float = 10.0,
                verbose: bool = True) -> GNNACCSession:
    """Load the overlay (backend "board": pynq.Overlay; "emulated": the NumPy model) and return a
    GNNACCSession whose driver has been checked with one clear_state() call."""
    notes: List[str] = []
    if backend == "board":
        path = find_bitfile(folder, bitfile)
        hwh = _hwh_for(path)
        if not os.path.isfile(hwh):
            raise FileNotFoundError(
                f"{hwh} is missing. PYNQ needs the top-level block-design handoff next to the .bit with the "
                "same basename (ultra96_overlay/build_overlay.sh copies it as gnnacc_q<Q>.hwh).")
        from pynq import Overlay, allocate  # imported here so the module also loads on a PC
        ol = Overlay(path)
    elif backend == "emulated":
        import gnnacc_emulated as emu
        q_name = qbits_from_bitfile(bitfile) if bitfile else None
        path = bitfile or f"emulated_gnnacc_q{qbits or q_name or 8}.bit"
        ol = emu.EmulatedOverlay(path, qbits=qbits or q_name or 8)
        allocate = emu.allocate
        notes.append("emulated overlay: outputs come from the bit-exact NumPy model, timings are not PL timings")
    else:
        raise ValueError("backend must be 'board' or 'emulated'")

    ips = [k for k in getattr(ol, "ip_dict", {}) if "gnnacc" in k.lower()]
    if ip_name is None:
        if not ips:
            raise RuntimeError(
                f"no IP named *gnnacc* in this overlay (IPs: {list(getattr(ol, 'ip_dict', {}))}). An overlay that "
                "shows only 'ps' was loaded with a wrong or stale .hwh: check the basenames, remove ~/.cache/pynq "
                "and see tools/inspect_hwh.py. An overlay with e.g. mmult_top_0 is a different design.")
        ip_name = ips[0]
    drv = GNNACCDriver(ol, ip_name, timeout_s=timeout_s, allocator=allocate)
    res = drv.clear_state()
    q_file = qbits_from_bitfile(path)
    if res.revision >= 1:
        q = res.qbits
        if qbits is not None and qbits != q:
            raise RuntimeError(f"qbits={qbits} requested but the bitstream reports Q={q}")
        if q_file is not None and q_file != q:
            notes.append(f"file name says Q={q_file}, the bitstream reports Q={q} (the bitstream is used)")
    else:
        q = qbits if qbits is not None else q_file
        if q is None:
            raise RuntimeError("this bitstream (status revision 0) does not report its Q bits; pass qbits=")
        drv.qbits = q
        notes.append(f"status revision 0 (earlier bitstream): Q={q} taken from "
                     f"{'qbits=' if qbits is not None else 'the file name'}; its CSR checks are not in hardware")
    sess = GNNACCSession(overlay=ol, driver=drv, allocate=allocate, qbits=int(q), revision=int(res.revision),
                         ip_name=ip_name, bitfile=path, backend=backend, notes=notes)
    if verbose:
        print(sess.summary())
    return sess


if __name__ == "__main__":  # python3 block7_gnnacc.py [bitfile] [--emulated]
    import sys
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    load_gnnacc(args[0] if args else None, backend="emulated" if "--emulated" in sys.argv else "board")
