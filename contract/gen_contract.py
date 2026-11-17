#!/usr/bin/env python3
"""Turn a frozen contract manifest into the C++ header used by every kernel.

    python contract/gen_contract.py --manifest contract.json --out hls/include/accord_contract.h
    python contract/gen_contract.py --test-contract --out build/include/accord_contract.h
    python contract/gen_contract.py --stress-contract --out build/include_stress/accord_contract.h
    python contract/gen_contract.py --manifest contract.json --out ... --check     # header up to date?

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

from accord.contract import Contract  # noqa: E402

INT32 = (-(1 << 31), (1 << 31) - 1)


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
    a = np.asarray(a, dtype=np.int64)
    return "std::int32_t" if a.min() >= INT32[0] and a.max() <= INT32[1] else "std::int64_t"


def validate(c: Contract) -> None:
    a, n = c.a, c.a.N
    shapes = {
        "bias": (n, n), "tie_rank": (n,), "Wq": (a.D, a.DS), "Wk": (a.D, a.DS), "Wp": (a.D, a.DC),
        "gate": (n, n), "kappa": (n, n), "beta": (n, n), "Bmat": (a.NBASIS, a.DM, a.DC),
        "Wg": (c.ncls, a.DM), "dest_group": (n,), "omega": (n,), "omega_bar": (n,),
    }
    for name, shp in shapes.items():
        got = np.asarray(getattr(c, name)).shape
        if got != shp:
            raise ValueError(f"{name}: shape {got}, expected {shp}")
    if np.asarray(c.lut).shape[:2] != (c.ncls, c.ncls):
        raise ValueError("lut: first two axes must be (ncls, ncls)")
    if not set(np.unique(c.lut)) <= {0, 1, 2}:
        raise ValueError("lut entries must lie in {0, 1, 2}")
    if len(set(int(x) for x in c.tie_rank)) != n:
        raise ValueError("tie_rank must be a strict total order on the tokens")
    if c.beta.min() < 0 or c.beta.max() >= a.NBASIS:
        raise ValueError("beta index out of range")
    if c.kappa.min() < 0 or c.kappa.max() >= (1 << a.SHIFT_BITS):
        raise ValueError("kappa outside the q4 shift format")
    lim = 1 << (a.BASIS_BITS - 1)
    if c.Bmat.min() < -lim or c.Bmat.max() >= lim:
        raise ValueError("Bmat entry outside the basis format")
    if c.dest_group.min() < 0 or c.dest_group.max() >= np.asarray(c.lut).shape[2]:
        raise ValueError("dest_group index out of range")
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
        "NCLS": c.ncls, "NGROUPS": int(np.asarray(c.lut).shape[2]),
        "SIGMA": c.sigma, "SQ": c.sq, "SK": c.sk, "SP": c.sp, "S_MSG": c.s_msg, "S_OUT": c.s_out,
        "L_RHO": c.L_rho, "COST_PLANE": c.cost_plane, "COST_CHECKER": c.cost_checker,
        "COST_REPLAY": c.cost_replay, "COST_COMMIT": c.cost_commit,
    }
    wide = {"OUT_RANGE": c.out_range, "THETA_EXIT": c.theta_exit, "T_MAX": c.t_max}
    arrays = [
        ("BIAS", c.bias, "b_ij of Eq. (1), accumulator domain"),
        ("TIE_RANK", c.tie_rank, "tie-order key of every source token"),
        ("TW_Q", c.Wq, "integer trunk weights, query"), ("TW_K", c.Wk, "integer trunk weights, key"),
        ("TW_P", c.Wp, "integer trunk weights, payload"),
        ("GATE", c.gate, "gate g_ij"), ("KAPPA", c.kappa, "shift exponent, alpha_ij = 2^kappa_ij"),
        ("BETA", c.beta, "basis index beta_ij"), ("BMAT", c.Bmat, "message bases B_beta"),
        ("WG", c.Wg, "graph head W_G"), ("LUT", c.lut, "degree LUT [winner][rival][group]"),
        ("DEST_GROUP", c.dest_group, "destination class code"),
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


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--manifest", type=Path, help="contract manifest (Contract.to_json())")
    src.add_argument("--test-contract", action="store_true", help="the random C-simulation contract")
    src.add_argument("--stress-contract", action="store_true",
                     help="the second C-simulation contract (other dimensions, sigma = 0, s_msg = 0)")
    ap.add_argument("--out", type=Path, required=True, help="header to write")
    ap.add_argument("--check", action="store_true", help="fail if the header on disk differs")
    args = ap.parse_args(argv)

    if args.test_contract or args.stress_contract:
        from accord.demo import CONTRACTS
        kind = "test" if args.test_contract else "stress"
        c, origin = CONTRACTS[kind](), f"accord.demo.hls_{kind}_contract()"
    else:
        c, origin = Contract.from_json(args.manifest.read_text()), args.manifest.name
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
