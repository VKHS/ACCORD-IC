"""What the page docs/index.html runs in the browser (with Pyodide) and what fills its examples: the integer reference of this
repository, a frame of synthetic data, and a lie the visitor writes.

    python3 docs/demo/lab.py             play the lies the page offers, print what became of them
    python3 docs/demo/lab.py --write     put the examples and the lies into docs/index.html again
"""
from __future__ import annotations

import collections
import json
import random
import sys
import traceback
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import numpy as np

from accord.certify import bounds, reference_topr, scores
from accord.demo import hls_test_contract
from accord.evidence import trunk
from accord.pipeline import Faults, run_frame
from accord.tour import interesting
from accord.virtual import synthetic_frames
from accord.witness import make_witness

C = hls_test_contract()
FIELDS = ("members", "r_claim", "qmask", "cmask", "tie_claim", "rescue", "frame", "epoch", "dest", "r_req")

# what the page offers to start from: name, code
LIES = [
    ("another neighbour", '''def lie(claim, pool):
    # put a neighbour in that does not belong there
    rest = set(range(pool)) - set(claim.members)
    return {"members": (min(rest),) + claim.members[1:]}
'''),
    ("and pretend to have read every bit", '''def lie(claim, pool):
    # the same, and claim that all bit planes were read
    rest = set(range(pool)) - set(claim.members)
    return {"members": (min(rest),) + claim.members[1:],
            "qmask": 15, "cmask": (15,) * pool}
'''),
    ("the right answer, no proof", '''def lie(claim, pool):
    # keep the neighbours, hide which bits were read
    return {"qmask": 0, "cmask": (0,) * pool}
'''),
    ("somebody else's request", '''def lie(claim, pool):
    # ask for a token that wants no neighbour
    return {"dest": (claim.dest + 1) % 16}
'''),
    ("yesterday's claim", '''def lie(claim, pool):
    # a claim that was true for another frame
    return {"frame": claim.frame - 1}
'''),
    ("anything at all", '''import random

def lie(claim, pool):
    # guess
    n = len(claim.members)
    planes = [random.randrange(16) for _ in range(pool)]
    return {"members": random.sample(range(pool), n),
            "qmask": random.randrange(16), "cmask": planes}
'''),
]


def claim(seed: int) -> dict:
    """One token that needs two neighbours: the score intervals after 6 bits and after the planes that made it certain."""
    _, _, ev, i, p, r = interesting(C, seed)
    cand, db = C.cand(i), C.a.DB
    zeros = np.zeros(C.a.NCAND, dtype=np.int64)
    L0, U0 = bounds(p.q, p.K, p.bias, 0, zeros, db, C.sigma)
    L1, U1 = bounds(p.q, p.K, p.bias, r.tq, r.tc, db, C.sigma)
    full = scores(ev.q[i], ev.k[cand], C.bias[i, cand], C.sigma)
    members = [int(m) for m in r.members]
    show = sorted({*members, *sorted(range(C.a.NCAND), key=lambda s: -(int(L0[s]) + int(U0[s])))[:6]}, key=lambda s: -int(full[s]))
    read = int(r.tq) + int(np.sum(r.tc))
    return {"dest": i, "read": read, "planes": (1 + C.a.NCAND) * db, "members": [int(cand[m]) for m in members],
            "rows": [{"token": int(cand[s]), "before": [int(L0[s]), int(U0[s])], "after": [int(L1[s]), int(U1[s])], "score": int(full[s]),
                      "member": s in members} for s in show]}


def play(code: str, frames: int = 30, seed: int = 11) -> dict:
    """Send every claim of some frames through the visitor's ``lie`` and then to the checker; count what became of them.

    ``wrong`` is what matters: neighbour sets that were committed and are not those of the full 10-bit scores."""
    space: dict = {"random": random}
    random.seed(1)
    try:
        exec(compile(code, "your lie", "exec"), space)                    # the visitor's own code, in the visitor's own browser
        lie = space["lie"]
    except KeyError:
        return {"error": "There is no function called lie(claim, pool)."}
    except Exception as e:                                               # noqa: BLE001 - whatever it is, it goes back to its author
        return {"error": f"{type(e).__name__}: {e}"}
    seen = {"claims": 0, "changed": 0}
    said: dict = {}

    def forge(w, _evidence):
        fields = {k: getattr(w, k) for k in FIELDS}
        new = lie(w, C.a.NCAND) or {}
        unknown = set(new) - set(fields)
        if unknown:
            raise ValueError(f"a claim has no field {sorted(unknown)[0]!r}; it has {', '.join(FIELDS)}")
        seen["claims"] += 1
        seen["changed"] += any(new[k] != fields[k] for k in new)
        fields.update(new)
        out = make_witness(int(fields.pop("frame")), int(fields.pop("epoch")), int(fields.pop("dest")), int(fields.pop("r_req")),
                           rmax=C.a.RMAX, **{**fields, "members": tuple(int(m) for m in fields["members"]), "cmask": tuple(int(m) for m in fields["cmask"])})
        said[w.dest] = (w, out)
        return out
    zB, H = synthetic_frames(C, frames, seed=seed, exits=False)
    verdicts, examples, commits, sets, wrong = collections.Counter(), [], 0, 0, 0
    for f in range(frames):
        said.clear()
        ev = trunk(C, H[f], f + 1, 0)
        try:
            r = run_frame(C, zB[f], ev, faults=Faults(witness=forge))
        except Exception as e:                                           # noqa: BLE001
            last = [t for t in traceback.extract_tb(e.__traceback__) if t.filename == "your lie"]
            return {"error": f"{type(e).__name__}: {e}" + (f" (line {last[-1].lineno})" if last else "")}
        verdicts.update(r.verdicts.values())
        commits += int(r.c_commit)
        for i, members in r.committed.items():
            sets += 1
            wrong += {int(m) for m in members} != truth(ev, i, len(members))
        for i, (w, out) in said.items():
            if len(examples) < 6 and out != w and i in r.verdicts:
                pool = C.cand(i)
                examples.append({"frame": f, "dest": int(i), "said": [int(pool[m]) if 0 <= m < C.a.NCAND else int(m) for m in out.members[:out.r_claim]],
                                 "truth": sorted(truth(ev, i, w.r_req)), "verdict": r.verdicts[i]})
    refused = {k: n for k, n in verdicts.most_common() if k != "ok"}
    return {"frames": frames, **seen, "granted": verdicts["ok"], "refused": refused, "committed": sets, "wrong": wrong, "commits": commits,
            "base": frames - commits, "examples": examples}


def truth(ev, i: int, n: int) -> set:
    """The best n neighbours of token i by the full scores."""
    pool = C.cand(i)
    return {int(pool[s]) for s in reference_topr(scores(ev.q[i], ev.k[pool], C.bias[i, pool], C.sigma), C.tie_rank[pool], n)}


def page_data() -> dict:
    """What the page shows before Python is loaded: a few tokens, the lies, what came of each of them here, and the files the
    browser has to fetch for this module to work."""
    root = Path(__file__).resolve().parents[2]
    files = sorted(Path(m.__file__).resolve().relative_to(root).as_posix() for n, m in sys.modules.items() if n.split(".")[0] == "accord")
    return {"claims": [claim(s) for s in (7, 1, 2, 4, 5)], "lies": [{"name": n, "code": code, "result": play(code)} for n, code in LIES],
            "modules": [*files, "docs/demo/lab.py"]}


def main(argv=None) -> int:
    page = Path(__file__).resolve().parents[1] / "index.html"
    data = page_data()
    for x in data["lies"]:
        r = x["result"]
        print(f"{x['name']:38} {r['changed']:4} forged claims, granted {r['granted']:3}, refused {sum(r['refused'].values()):3} {r['refused']}, wrong sets {r['wrong']}")
    if "--write" in (argv if argv is not None else sys.argv[1:]):
        text = page.read_text(encoding="utf-8")
        a, b = '<script id="data" type="application/json">', "</script>"
        i = text.index(a) + len(a)
        page.write_text(text[:i] + json.dumps(data, separators=(",", ":")).replace("</", "<\\/") + text[text.index(b, i):], encoding="utf-8")
        print(f"wrote {page.name}")
    return 1 if any(x["result"]["wrong"] for x in data["lies"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
