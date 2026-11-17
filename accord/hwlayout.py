"""Memory layout of the records the PS exchanges with the IPs (hls/include/accord_types.h and
accord_gate.h) and conversion to and from the reference types.

The dtypes follow the natural-alignment layout of the C++ structs (numpy ``align=True``);
tests/test_hwlayout.py checks every offset and size against the host C++ compiler. The Vitis HLS-generated
driver header and the synthesised m_axi interface are the authority for the board; compare them with
``describe()`` after synthesis (docs/HARDWARE.md). Nothing here has run on a board.
"""
from __future__ import annotations

import numpy as np

from .checker import Grant, Verdict
from .config import ANCHOR, Anchor
from .evidence import Evidence
from .witness import Witness

MAXMEM = 4          # members slots of a witness (a hostile witness may name more than R_max)
REASONS = ("ok", "refused", "frame", "epoch", "dest", "digest", "request", "rescue_flag", "cardinality",
           "masks", "closure", "tie_flag", "rescue_predicate")


def dtypes(a: Anchor = ANCHOR, ncls: int = 100) -> dict:
    i4, i8, u2, u8, b1 = "<i4", "<i8", "<u2", "<u8", "?"
    grant = np.dtype([("frame", i8), ("epoch", i8), ("dest", i4), ("r_commit", i4), ("nmem", i4),
                      ("members", i4, (a.RMAX,)), ("rescue", b1), ("tag", u8)], align=True)
    return {
        "Evidence": np.dtype([("q", i4, (a.N, a.DS)), ("k", i4, (a.N, a.DS)), ("P", i4, (a.N, a.DC)),
                              ("frame", i8), ("epoch", i8), ("row_epoch", i4, (a.N,)),
                              ("row_id", i4, (a.N,)), ("row_crc", i4, (a.N,))], align=True),
        "Witness": np.dtype([("frame", i8), ("epoch", i8), ("dest", i4), ("r_req", i4), ("r_claim", i4),
                             ("nmem", i4), ("members", i4, (MAXMEM,)), ("qmask", i4),
                             ("cmask", i4, (a.NCAND,)), ("tie_claim", b1), ("rescue", b1),
                             ("digest", u2)], align=True),
        "Grant": grant,
        "SidecarStats": np.dtype([("W", i8), ("WQ", i8), ("tq", i4), ("steps", i4)], align=True),
        "Verdict": np.dtype([("ok", b1), ("reason", i4), ("has_grant", b1), ("grant", grant)], align=True),
        "Outcome": np.dtype([("z", i8, (ncls,)), ("c_commit", i4), ("Rhat", i4, (a.N,)), ("dz", i8, (ncls,)),
                             ("adm_ok", b1), ("replay_ok", b1), ("range_ok", b1), ("deadline_ok", b1),
                             ("checker_ok", b1)], align=True),
    }


def describe(dt: np.dtype) -> dict:
    """{field: (offset, size)} and the total size, for comparison with a generated driver header."""
    out = {n: (dt.fields[n][1], dt.fields[n][0].itemsize) for n in dt.names}
    out["sizeof"] = (0, dt.itemsize)
    return out


# ------------------------------------------------------------------------------------- pack
def pack_evidence(ev: Evidence, a: Anchor = ANCHOR) -> bytes:
    rec = np.zeros((), dtype=dtypes(a)["Evidence"])
    rec["q"], rec["k"], rec["P"] = ev.q, ev.k, ev.P
    rec["frame"], rec["epoch"] = ev.frame, ev.epoch
    rec["row_epoch"], rec["row_id"], rec["row_crc"] = ev.row_epoch, ev.row_id, ev.row_crc
    return rec.tobytes()


def pack_witness(w: Witness, a: Anchor = ANCHOR) -> bytes:
    if len(w.members) > MAXMEM or len(w.cmask) != a.NCAND:
        raise ValueError("witness does not fit the record")
    rec = np.zeros((), dtype=dtypes(a)["Witness"])
    rec["frame"], rec["epoch"], rec["dest"] = w.frame, w.epoch, w.dest
    rec["r_req"], rec["r_claim"], rec["nmem"] = w.r_req, w.r_claim, len(w.members)
    rec["members"][:len(w.members)] = w.members
    rec["qmask"], rec["cmask"] = w.qmask, w.cmask
    rec["tie_claim"], rec["rescue"], rec["digest"] = w.tie_claim, w.rescue, w.digest
    return rec.tobytes()


def unpack_evidence(buf: bytes, a: Anchor = ANCHOR) -> Evidence:
    r = np.frombuffer(buf, dtype=dtypes(a)["Evidence"], count=1)[0]
    i64 = lambda x: np.array(x, dtype=np.int64)   # noqa: E731
    return Evidence(i64(r["q"]), i64(r["k"]), i64(r["P"]), int(r["frame"]), int(r["epoch"]),
                    i64(r["row_epoch"]), i64(r["row_id"]), i64(r["row_crc"]))


def unpack_witness(buf: bytes, a: Anchor = ANCHOR) -> Witness:
    r = np.frombuffer(buf, dtype=dtypes(a)["Witness"], count=1)[0]
    return Witness(int(r["frame"]), int(r["epoch"]), int(r["dest"]), int(r["r_req"]), int(r["r_claim"]),
                   tuple(int(x) for x in r["members"][:int(r["nmem"])]), int(r["qmask"]),
                   tuple(int(x) for x in r["cmask"]), bool(r["tie_claim"]), bool(r["rescue"]),
                   int(r["digest"]))


def _grant_from(r) -> Grant:
    n = int(r["nmem"])
    return Grant(int(r["frame"]), int(r["epoch"]), int(r["dest"]), int(r["r_commit"]),
                 tuple(int(x) for x in r["members"][:n]), bool(r["rescue"]),
                 int(r["tag"]).to_bytes(8, "little"))


def pack_grant(g: Grant, a: Anchor = ANCHOR) -> bytes:
    """A grant for the gate. The tag is the checker's 64-bit word, carried untouched."""
    if len(g.token) != 8 or len(g.members) > a.RMAX:
        raise ValueError("grant does not fit the record (8-byte tag, at most R_max members)")
    rec = np.zeros((), dtype=dtypes(a)["Grant"])
    rec["frame"], rec["epoch"], rec["dest"], rec["r_commit"] = g.frame, g.epoch, g.dest, g.r_commit
    rec["nmem"], rec["rescue"] = len(g.members), g.rescue
    rec["members"][:len(g.members)] = g.members
    rec["tag"] = int.from_bytes(g.token, "little")
    return rec.tobytes()


def unpack_grant(buf: bytes, a: Anchor = ANCHOR) -> Grant:
    return _grant_from(np.frombuffer(buf, dtype=dtypes(a)["Grant"], count=1)[0])


def pack_verdict(v: Verdict, a: Anchor = ANCHOR) -> bytes:
    """What the checker IP writes (used by software models of the IP)."""
    rec = np.zeros((), dtype=dtypes(a)["Verdict"])
    rec["ok"], rec["reason"] = v.ok, REASONS.index(v.reason)
    if v.grant is not None:
        rec["has_grant"] = True
        rec["grant"] = np.frombuffer(pack_grant(v.grant, a), dtype=dtypes(a)["Grant"], count=1)[0]
    return rec.tobytes()


def unpack_verdict(buf: bytes, a: Anchor = ANCHOR) -> Verdict:
    r = np.frombuffer(buf, dtype=dtypes(a)["Verdict"], count=1)[0]
    reason = REASONS[int(r["reason"])]
    return Verdict(bool(r["ok"]), reason, _grant_from(r["grant"]) if bool(r["has_grant"]) else None)


def unpack_stats(buf: bytes, a: Anchor = ANCHOR) -> dict:
    r = np.frombuffer(buf, dtype=dtypes(a)["SidecarStats"], count=1)[0]
    return dict(W=int(r["W"]), WQ=int(r["WQ"]), tq=int(r["tq"]), steps=int(r["steps"]))


def unpack_outcome(buf: bytes, a: Anchor = ANCHOR, ncls: int = 100) -> dict:
    r = np.frombuffer(buf, dtype=dtypes(a, ncls)["Outcome"], count=1)[0]
    return dict(z=np.array(r["z"], dtype=np.int64), c_commit=int(r["c_commit"]),
                Rhat=np.array(r["Rhat"], dtype=np.int64), dz=np.array(r["dz"], dtype=np.int64),
                adm_ok=bool(r["adm_ok"]), replay_ok=bool(r["replay_ok"]), range_ok=bool(r["range_ok"]),
                deadline_ok=bool(r["deadline_ok"]), checker_ok=bool(r["checker_ok"]))


def pack_outcome(z, c_commit: int, Rhat, dz, flags, a: Anchor = ANCHOR) -> bytes:
    """What the gate IP writes (used by software models of the IP). ``flags`` = (adm_ok, replay_ok,
    range_ok, deadline_ok, checker_ok)."""
    rec = np.zeros((), dtype=dtypes(a, len(z))["Outcome"])
    rec["z"], rec["c_commit"], rec["Rhat"], rec["dz"] = z, c_commit, Rhat, dz
    rec["adm_ok"], rec["replay_ok"], rec["range_ok"], rec["deadline_ok"], rec["checker_ok"] = flags
    return rec.tobytes()


def pack_stats(W: int, WQ: int, tq: int, steps: int, a: Anchor = ANCHOR) -> bytes:
    rec = np.zeros((), dtype=dtypes(a)["SidecarStats"])
    rec["W"], rec["WQ"], rec["tq"], rec["steps"] = W, WQ, tq, steps
    return rec.tobytes()
