#!/usr/bin/env python3
"""Turn a frozen contract manifest into the C++ header used by every kernel.

    python contract/gen_contract.py --manifest contract.json --out hls/include/accord_contract.h
    python contract/gen_contract.py --test-contract --out build/include/accord_contract.h
    python contract/gen_contract.py --stress-contract --out build/include_stress/accord_contract.h
    python contract/gen_contract.py --manifest contract.json --out ... --check     # header up to date?
    python contract/gen_contract.py --manifest contract.json --overlay-params build/overlay_params.tcl

``--overlay-params`` writes the parameters of the block design (packet sizes, queue depths, deadline and its
guard band, depth of the deadline timer, bin width of the probe's histogram) as a Tcl file for hw/pl/accord_overlay.tcl, so the design around the two IPs comes
from the same manifest as the IPs themselves.

The manifest is ``Contract.to_json()`` (see accord/contract.py). The producer (sidecar), the
independent checker and the gate are separate IPs that all include the one generated header, so
grant authority and recomputation are generated from the same data but live in separate sources.
``--test-contract`` emits the random contract of accord.demo.hls_test_contract(), which exists
for the C simulation and says nothing about accuracy.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from accord.config import ENVELOPE  # noqa: E402
from accord.contract import Contract  # noqa: E402
from accord.widths import signal_widths  # noqa: E402



def _fmt(a: np.ndarray, indent: int = 2) -> str:
    """Nested C initializer for an integer array."""
    a = np.asarray(a)
    if a.ndim == 1:
        items = [str(int(x)) for x in a]
        lines, cur = [], ""
        for it in items:
            if len(cur) + len(it) + 2 > 96:
                lines.append(cur.rstrip())
                cur = ""
            cur += it + ", "
        lines.append(cur.rstrip().rstrip(","))
        pad = " " * (indent + 2)
        return "{\n" + "\n".join(pad + ln for ln in lines) + "\n" + " " * indent + "}"
    inner = ",\n".join(" " * (indent + 2) + _fmt(sub, indent + 2) for sub in a)
    return "{\n" + inner + "\n" + " " * indent + "}"


def _ctype(a: np.ndarray) -> str:
    """The narrowest type that holds the table: a memory in hardware is as wide as its type."""
    a = np.asarray(a, dtype=np.int64)
    for bits in (8, 16, 32):
        if a.min() >= -(1 << (bits - 1)) and a.max() < (1 << (bits - 1)):
            return f"std::int{bits}_t"
    return "std::int64_t"


def validate(c: Contract) -> None:
    a, n = c.a, c.a.N
    shapes = {
        "bias": (n, n), "tie_source": (n,), "tie_coord": (n,), "Wq": (a.D, a.DS), "Wk": (a.D, a.DS), "Wp": (a.D, a.DC),
        "gate": (n, n), "kappa": (n, n), "beta": (n, n), "Bmat": (a.NBASIS, a.DM, a.DC),
        "Wg": (c.ncls, a.DM), "gamma": (n,), "pi": (n,), "tau": (n,), "omega": (n,), "omega_bar": (n,),
    }
    for name, shp in shapes.items():
        got = np.asarray(getattr(c, name)).shape
        if got != shp:
            raise ValueError(f"{name}: shape {got}, expected {shp}")
    if np.asarray(c.lut).ndim != 5 or np.asarray(c.lut).shape[:2] != (c.ncls, c.ncls):
        raise ValueError("lut: axes must be (ncls, ncls, gamma, pi, tau)")
    if not set(np.unique(c.lut)) <= {0, 1, 2}:
        raise ValueError("lut entries must lie in {0, 1, 2}")
    if len({(int(s), int(k)) for s, k in zip(c.tie_source, c.tie_coord)}) != n:
        raise ValueError("tie_source, tie_coord: the (source, coordinate) keys must give a strict total order on the tokens")
    if c.beta.min() < 0 or c.beta.max() >= a.NBASIS:
        raise ValueError("beta index out of range")
    if c.kappa.min() < 0 or c.kappa.max() >= (1 << a.SHIFT_BITS):
        raise ValueError("kappa outside the q4 shift format")
    if c.gate.min() < 0 or c.gate.max() >= (1 << (a.GATE_BITS - 1)):
        raise ValueError("gate outside the q5 gate format")
    if a.H_BITS != 8 or a.PAY_BITS != 8 or a.BR > 16:
        raise ValueError("the stream formats carry lattice entries and payloads as bytes and score words in 16-bit fields")
    lim = 1 << (a.BASIS_BITS - 1)
    if c.Bmat.min() < -lim or c.Bmat.max() >= lim:
        raise ValueError("Bmat entry outside the basis format")
    for axis, name in enumerate(("gamma", "pi", "tau"), start=2):
        t = np.asarray(getattr(c, name))
        if t.min() < 0 or t.max() >= np.asarray(c.lut).shape[axis]:
            raise ValueError(f"{name}: class code outside the lut")
    for name in ("sigma", "sq", "sk", "sp", "s_msg", "s_out"):
        if not (0 <= getattr(c, name) <= 40):
            raise ValueError(f"{name} must lie in [0, 40]")
    if not (1 <= a.DB <= 8):
        raise ValueError("the residual-plane count must lie in [1, 8]")
    if c.omega is None or c.omega_bar is None:
        raise ValueError("omega / omega_bar missing")


def render(c: Contract, origin: str) -> str:
    validate(c)
    a = c.a
    ints = {
        "N": a.N, "D": a.D, "DC": a.DC, "DS": a.DS, "DM": a.DM, "BR": a.BR, "BP": a.BP, "DB": a.DB,
        "NCAND": a.NCAND, "RMAX": a.RMAX, "NBASIS": a.NBASIS, "PAY_BITS": a.PAY_BITS,
        "GATE_BITS": a.GATE_BITS, "SHIFT_BITS": a.SHIFT_BITS, "SHADOW_BITS": a.SHADOW_BITS,
        "BASIS_BITS": a.BASIS_BITS, "H_BITS": a.H_BITS,
        "NCLS": c.ncls, "NGAMMA": int(np.asarray(c.lut).shape[2]), "NPI": int(np.asarray(c.lut).shape[3]),
        "NTAU": int(np.asarray(c.lut).shape[4]),
        "SIGMA": c.sigma, "SQ": c.sq, "SK": c.sk, "SP": c.sp, "S_MSG": c.s_msg, "S_OUT": c.s_out,
        "L_RHO": c.L_rho, "COST_PLANE": c.cost_plane, "COST_CHECKER": c.cost_checker,
        "COST_REPLAY": c.cost_replay, "COST_COMMIT": c.cost_commit,
        "ID_BITS": a.ID_BITS, "NONREUSE": a.NONREUSE,
        "Q_BASE": ENVELOPE.q_base, "Q_WITNESS": ENVELOPE.q_witness, "Q_CHECKER": ENVELOPE.q_checker, "Q_GCT": ENVELOPE.q_gct,
        "Q_REPLAY": ENVELOPE.q_replay, "Q_SHADOW": ENVELOPE.q_shadow, "Q_OUT": ENVELOPE.q_out,
    }
    # signed word length of every accumulator, derived from the formats and the tables (accord/widths.py)
    ints.update({f"W_{name}": w["bits"] for name, w in signal_widths(c).items()})
    wide = {"OUT_RANGE": c.out_range, "THETA_EXIT": c.theta_exit, "T_MAX": c.t_max}
    arrays = [
        ("BIAS", c.bias, "b_ij of Eq. (1), accumulator domain"),
        ("TIE_SOURCE", c.tie_source, "tie order (score, source, coordinate): source key of every token"),
        ("TIE_COORD", c.tie_coord, "tie order: coordinate key of every token"),
        ("TIE_RANK", c.tie_rank, "rank of every token in that order (derived from the two keys)"),
        ("TW_Q", c.Wq, "integer trunk weights, query"), ("TW_K", c.Wk, "integer trunk weights, key"),
        ("TW_P", c.Wp, "integer trunk weights, payload"),
        ("GATE", c.gate, "gate g_ij"), ("KAPPA", c.kappa, "shift exponent, alpha_ij = 2^kappa_ij"),
        ("BETA", c.beta, "basis index beta_ij"), ("BMAT", c.Bmat, "message bases B_beta"),
        ("WG", c.Wg, "graph head W_G"),
        ("LUT", c.lut, "request rule L(a, b*, gamma, pi, tau): [winner][rival][group][packet class][service class]"),
        ("GAMMA", c.gamma, "candidate group gamma_i of every destination"),
        ("PI_CLASS", c.pi, "packet class pi_i"), ("TAU", c.tau, "service class tau_i"),
        ("OMEGA", c.omega, "bound of one omitted relation message"),
        ("OMEGA_BAR", c.omega_bar, "cap on a committed message"),
    ]
    out = [
        "// Generated by contract/gen_contract.py. Do not edit.",
        f"// Source: {origin}",
        f"// Contract digest (SHA-256 prefix of the manifest): {c.digest()}",
        "#pragma once",
        "#include <cstdint>",
        "",
        "namespace accord {",
        "",
        f'constexpr const char* CONTRACT_DIGEST = "{c.digest()}";',
        "",
    ]
    out += [f"constexpr int {k} = {v};" for k, v in ints.items()]
    out += [f"constexpr std::int64_t {k} = {v}LL;" for k, v in wide.items()]
    out.append("")
    for name, arr, doc in arrays:
        arr = np.asarray(arr, dtype=np.int64)
        dims = "".join(f"[{d}]" for d in arr.shape)
        out.append(f"// {doc}")
        out.append(f"constexpr {_ctype(arr)} {name}{dims} = {_fmt(arr, 0)};")
        out.append("")
    out += ["static_assert(NCAND == N - 1, \"every other token is a candidate\");",
            "static_assert(DB == BR - BP && DB >= 1 && DB <= 8, \"residual planes\");",
            "", "}  // namespace accord", ""]
    return "\n".join(out)


def overlay_params(c: Contract) -> dict:
    """Parameters of the block design around the two IPs (hw/pl/accord_overlay.tcl), from the contract."""
    from accord import shell, stream as st
    a = c.a
    size = st.sizes(a, c.ncls)
    return {
        "words_base": size["base"], "words_frame": size["frame"], "words_evidence": size["evidence"],
        "words_witness": size["witness"], "words_out": size["out"], "words_payload": size["payload"],
        "depth_base": ENVELOPE.q_base, "depth_evidence": a.NONREUSE, "depth_witness": ENVELOPE.q_witness, "depth_out": ENVELOPE.q_out,
        "t_max": c.t_max, "t_guard": shell.guard(c), "timer_depth": shell.timer_depth(c),
        "hist_shift": shell.hist_shift(c.t_max), "clock_mhz": ENVELOPE.clock_mhz,
    }


def render_overlay_params(c: Contract, origin: str) -> str:
    validate(c)
    body = " ".join(f"{k} {v}" for k, v in overlay_params(c).items())
    return ("# Generated by contract/gen_contract.py --overlay-params. Do not edit.\n"
            f"# Source: {origin}; contract digest {c.digest()}\n"
            f"array set P {{{body}}}\n")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--manifest", type=Path, help="contract manifest (Contract.to_json())")
    src.add_argument("--test-contract", action="store_true", help="the random C-simulation contract")
    src.add_argument("--stress-contract", action="store_true",
                     help="the second C-simulation contract (other dimensions, sigma = 0, s_msg = 0)")
    src.add_argument("--load-contract", action="store_true", help="the paper's architecture under the paper's load")
    ap.add_argument("--out", type=Path, help="header to write")
    ap.add_argument("--overlay-params", type=Path, help="Tcl parameter file of the block design to write")
    ap.add_argument("--json", type=Path, help="copy of the contract manifest to write (what the PS driver loads)")
    ap.add_argument("--check", action="store_true", help="fail if the header on disk differs")
    args = ap.parse_args(argv)

    kind = next((k for k in ("test", "stress", "load") if getattr(args, f"{k}_contract")), None)
    if kind:
        from accord.demo import CONTRACTS
        c, origin = CONTRACTS[kind](), f"accord.demo.hls_{kind}_contract()"
    else:
        c, origin = Contract.from_json(args.manifest.read_text()), args.manifest.name
    if args.out is None and args.overlay_params is None and args.json is None:
        ap.error("give --out, --overlay-params, --json, or several of them")
    for path, content in ((args.overlay_params, lambda: render_overlay_params(c, origin)), (args.json, c.to_json)):
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content())
            print(f"wrote {path}  (contract {c.digest()})")
    if args.out is None:
        return 0
    text = render(c, origin)
    if args.check:
        if not args.out.exists() or args.out.read_text() != text:
            print(f"{args.out} is out of date", file=sys.stderr)
            return 1
        return 0
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text)
    print(f"wrote {args.out}  (contract {c.digest()})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
