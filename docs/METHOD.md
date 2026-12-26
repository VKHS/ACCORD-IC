# Method and module map

This note follows one frame through the code and says which module owns each step. Equation, lemma and
theorem numbers are the paper's. `docs/ASSUMPTIONS.md` lists the details the paper leaves open; they are
marked **[choice]** here.

## 1. The contract

`accord/contract.py` holds the frozen manifest `C_q10`: the integer trunk (`Wq, Wk, Wp` and their RNE shifts),
the pair tables of the relation path (`bias`, `gate`, `kappa`, `beta`, the message bases `Bmat`, the head `Wg`),
the score rounding shift `sigma`, the tie order `tie_rank`, the exit threshold, the degree LUT, the output
range, the omission bounds `omega` / `omega_bar` and the retirement deadline. One manifest feeds the Python
reference model and, through `contract/gen_contract.py`, every C++ kernel, so the producer, the checker and
the gate are generated from the same data but live in separate modules (and separate IPs).

All arithmetic is exact integer arithmetic (`accord/arith.py`): round-to-nearest-even shifts and divisions,
signed saturation, CRC-16. `rne_shift` is monotone, which is what allows an interval to be pushed through it
endpoint by endpoint.

The anchor is `N = 16`, `D = 128`, `d_c / d_s / d_m = 24 / 16 / 24`, `b_r = 10`, `b_p = 6` (`Δb = 4`), `R_max = 2`,
two message bases, 8-bit payloads, 5-bit gates, 4-bit shifts, a 24-bit shadow state, `T_max = 80,000` cycles
(`accord/config.py`). `Contract.random` builds a self-consistent contract for tests and C simulation; it is not
a trained model.

![one frozen contract](figures/contract_flow.svg)

*Where a contract comes from and what reads it.*

## 2. Evidence and the reference identity

`accord/evidence.py` turns the lattice `H` into canonical evidence (assumption A5): the q10 words `q`, `k`, the
q8 payloads `P`, and per-row replay tags (frame ID, epoch, owner, CRC-16). The reference set of destination `i` is the
Top-`R` of `s_ij = RNE_σ(q_i·k_j + b_ij)` over its 15 candidates, ordered by score descending and then by the
contract's tie rank (`certify.scores`, `certify.reference_order`). Everything the protocol certifies is
identity with that set.

## 3. Certification: the sidecar

`accord/certify.py` implements the bit-plane split `x = 16·x6 + r` (MSB-first residual planes), the interval
hull of Eqs. (4)–(5) (`bounds`, `bounds_mask`), closure (6) with the fixed tie order at full disclosure
(`closes`), pruning (7) (`pruned_mask`) and CA-ARCS (Algorithm 1) (`ca_arcs`).

* The q6 codes propose: `q6_scores` ranks candidates by `RNE_σ(2^{2Δb}·q6·k6 + b)` **[choice]**.
* Plane requests are issued by gap gain per cost (`scheduler="gap"`) or level by level (`"level"`); the choice
  affects work, not soundness (Lemma 1 does not depend on the order).
* Revealing plane `t+1` of a candidate also reveals that plane of the query if it is still hidden **[choice]**;
  `W` counts (candidate, plane) transactions and `WQ` first reveals of query planes.
* Closure is tested only on the top-`R` set by interval midpoint: any set that closes must be that set,
  because `L_j > U_k` implies a larger midpoint.
* A destination that does not close within its slack is refused (`r_claim = 0`); a requested Top-2 that stays
  open may fall back to a certified Top-1 when the frame's omission predicate allows it (section 5).

![bit-plane split](figures/bitplane_split.svg)

![CA-ARCS](figures/ca_arcs_flow.svg)

*The bit-plane split with its residual intervals, and CA-ARCS for one destination.*

![which two of fifteen](clock/bounds.svg)

*The same for one token of a real digit, in the registers of the producer IP: bounds after 6 bits, one more plane, closure
([film 7](clock/README.md#7-which-two-of-fifteen)).*

`accord/theory.py` holds the closed forms of Sec. 5 (`Γ_t = 2·d_s·x̄·e_t`, Lemma 2; `Γ̄_t` after rounding; Eq. (8)
`T_cert`; Proposition 1 and Corollary 1 coefficients; stop-depth moments). The tests check them against the
interval arithmetic and against the values the paper prints.

![width per plane and certifiable depth](figures/certification_depth.svg)

`accord/witness.py` is the claim the sidecar hands over: frame, epoch, destination, requested and claimed
degree, proposed members (candidate slots), the disclosure masks, tie and rescue flags and a CRC-16 digest. The
digest carries no authority.

## 4. The checker and the gate

`accord/checker.py` is a separate implementation that reads only the contract and the canonical evidence. For
each witness it re-derives ownership, epoch and digest, the requested degree from `z_B` and the LUT,
cardinality, mask coverage, the interval bounds of every candidate in the full pool from only the plane bits the
witness declares, closure with the tie order, the tie and rescue flags and the omission predicate. A passing
witness yields a `Grant`; a refusal is acceptable and carries none. The grant token is a keyed MAC that only the
checker holds, which models the checker being the sole block wired to the GCT allocate port (assumption A2); it
is not a hardware design of that wire.

`accord/gate.py` is the trusted side: the Graph Commit Table (`GCT`) accepts only grants of this frame and
epoch whose token verifies and whose destination is not yet allocated; replay (`row_fault`) checks that every
granted payload row carries the frame ID and the epoch of this frame, is owned by its source and is CRC-valid
(the paper's "current payload; epoch, IDs, CRC"); `Gate.commit` evaluates

```
c = Adm_C ∧ ReplayOK ∧ RangeOK ∧ DeadlineOK ∧ ¬checker fault
z = z_B + c·Δz_G          (otherwise z_B is retired unchanged)
```

once per frame. `Adm_C` is evaluated from `z_B`, the requested degrees (the checker IP derives them from `z_B` itself) and the
grants the GCT holds, so it does not rely on what the driver claims. The shadow messages and the correction are `accord/graph_int.py` (Eq. (3)):

```
m_i  = Sat_wa( Σ_{j ∈ P_i} Q_msg( g_ij · 2^κ_ij · B_β_ij p_j ) )
Δz_G = Q_out( W_G · ρ( N⁻¹ Σ_i m_i ) )          ρ = ReLU, L_ρ = 1  [choice]
```

![checker obligations](figures/checker_obligations.svg)

![gate and Commit](figures/gate_commit.svg)

*The checker's obligations in the order it checks them, and the trusted gate.*

In the hardware, clock by clock: [an honest claim](clock/README.md#8-a-claim-is-checked), [a forged one beside it](clock/README.md#9-a-claim-with-a-lie-in-it), and
[the Commit](clock/README.md#10-one-commit).

## 5. Rescue

`accord/rescue.py` implements Eqs. (12)–(13). When a requested Top-2 stays open and Top-1 closes, the proposer
may commit degree 1 if the base winner survives every logit change the omitted relation messages can cause:
`M_{a,b} > Ω_{a,b}` for every rival `b`. `Ω` is evaluated in exact integer arithmetic with ceilings; the
arithmetic term is made explicit as one RNE step on the pooled vector (+1) and one per logit of the pair (+2 on
the gap) **[choice of derivation]**. The checker keeps its own `RescueBudget` and does not trust the sidecar's.

![rescue bound](figures/rescue_bound.svg)

## 6. A frame, end to end

![one frame through the IPs](figures/frame_sequence.svg)

`accord/pipeline.py` strings these together (`run_frame`): admission (exit test and degree LUT in
`accord/policy.py`), one sidecar run per requested destination, one checker verdict per witness, GCT
allocation, one Commit. `Faults` lets a test act as a hostile sidecar, rewrite witnesses, forge or replay
grants, corrupt payload rows after the grants, stall a frame or raise a checker fault. The cycle count is a
functional model with constants in the contract (not a measurement of any hardware).

| Guarantee | What checks it here |
|---|---|
| Lemma 1: a closed witness names the reference set, for every completion of the undisclosed bits | `test_checker.py::test_accepted_witness_is_blind_to_undisclosed_bits_and_sound_for_all_completions`, `test_certify.py::test_masks_and_depths_agree_and_any_mask_is_sound` |
| Lemmas 2–3, Eq. (8), Prop. 1, Cor. 1 | `test_theory.py`, `test_certify.py` |
| Theorem 1 (visible result is `z_B` or an admitted `z_B + Δz_G` of reference sets) | `test_pipeline.py::test_theorem1_against_a_hostile_sidecar`, `test_forged_and_replayed_grants_never_reach_the_gct`, `test_payload_faults_retire_the_base_logits`, `test_adm_c_refuses_inadmissible_committed_vectors` |
| Theorem 2 (each frame retires exactly once, by `T_max`) at the model level | `test_pipeline.py::test_each_frame_retires_exactly_once`, `test_deadline_checker_fault_and_exit` |
| Unlimited disclosure equals full q10 service | `test_pipeline.py::test_unlimited_slack_is_equivalent_to_the_full_q10_reference` |
| Omission bound holds for every relation, predicate is monotone and keeps the winner | `test_rescue.py` |

Of the paper's post-HLS properties, "the SBE is never back-pressured" is proved here for the tap in front of the producer and read from the
netlist. The others (GCT allocation only from the checker's token, current replay, no visible path from shadow state before the single
Commit) and the queue and service proofs are statements about generated RTL and about the system's arrival model; they are not reproduced as
proofs ([VERIFICATION.md](VERIFICATION.md)).

## 7. From a trained network to a contract

`accord/model/functional.py` is the relation path of the trained model as one backend-neutral function. With
integer tables and its NumPy backend it equals the integer pipeline above bit for bit
(`tests/test_model_functional.py`); with its torch backend (`accord/model/relation.py`) the same arithmetic runs
with straight-through gradients: `torch.round` is RNE, the Top-`R` selection is hard in the forward pass and
softmax-weighted in the backward pass, and every table is quantized by `round(clamp(·))`. The base engine is a
Brevitas CNN (`accord/model/sbe.py`) whose last feature map is the lattice, 16 tokens of 128 channels.

The objective is `CE(z_B) + CE(z)` and the penalties. `z` is what the hardware shows: `z_B` for a frame that exits, `z_B + Δz_G` for the
others, with as many relations as the request rule will ask for **[choice]**. The certifiability penalty asks the scores for what the
certifier needs, a Top-`R` gap above the two widths of Lemma 3 at each depth, and counts only what differs from image to image.

`accord/train/` holds the recipe of Sec. 7 (AdamW, 360 epochs, 18-epoch warm-up, cosine decay, batch 128,
`1e-3 → 1e-5`, weight decay `1e-4`, penalty weights `(0.4, 0.2, 0.3, 0.1, 0.1, 0.2)`), the six penalties,
sensitivity-aware bit allocation and a recorded train / held-out split. `accord/export/` takes the integer
tables and a calibration split to a frozen contract: it fits the exit threshold, the degree LUT and the output
range (`calibrate.py`) and writes the manifest. The base engine goes two ways: into integer tables for the engine of this repository
(`sbe_tables.py`, `accord/engine.py`), and to QONNX for FINN (`to_qonnx.py`).

`models/digits` is a network that has gone the whole way on a CPU: handwritten digits, 120 epochs, contract, base engine, both IPs as
Verilog ([its report](../models/digits/report.json)). It is what the accelerator and the overlay run in simulation. It demonstrates the
chain and stands for none of the paper's results.

![the digits](figures/digits.svg)

![training and export](figures/training_export.svg)

## 8. Kernels, the two IPs and the overlay

`hls/` holds the method as plain C++17 kernels and, on top of them, the two HLS IPs of the paper: the producer
(`accord_producer`: trunk, admission, proposal, CA-ARCS) and the checker (`accord_checker`: independent checker,
Graph Commit Table, replay, messages, shadow state, Commit). Between them lies the payload buffer of the paper's
Fig. 1, a memory of the speculative layer: the producer writes the payload rows of a frame into it, and the
checker reads a row through the read port only for a granted entry. The two IPs are separate translation
units built into separate IPs; a test follows their include graphs (the producer is built without the checker,
the gate and the grant token, the checker without the producer's certification code) and links each IP from its
own sources alone.

`tests/test_hls_csim.py` compiles everything for two design points and runs a testbench that

1. replays golden vectors written by the Python reference through the kernels and compares every output bit;
2. attacks the trusted side with what a vector cannot express (modified and replayed grants, a second grant for
   one destination, evidence of another frame or epoch, a second Commit, a gate whose `z_B` differs from the one
   the grants were minted under);
3. replays every golden case through the two IPs and the payload buffer, and adds what happens between them:
   packets of other frames and epochs, a producer that stops (also inside a packet), a reused frame ID, a flood
   of records, payload rows of another frame, rows nobody was granted, the producer's frame window, a slot
   overwritten by a later frame, an expired deadline, output bursts.

A mutation suite edits the sources and requires the testbench to fail for each mutant, and the same testbench
runs with every narrowed signal range-checked and with `ap_int` word lengths ([VERIFICATION.md](VERIFICATION.md)).

Around the two IPs, `hw/rtl` has the rest of the programmable logic in Verilog: the base engine, the tap that gives the producer its copy
of the lattice, the queues, the payload buffer, the deadline timer and the probe, and for the Ultra96-V2 a DMA and a register bridge. Its
parameters follow from the contract (`accord/shell.py`). `accord/driver.py` is the PS side: DMA and control, nothing else. The same driver
runs on the integer model (`accord/pl.py` behind `accord/virtual.py`), on the RTL (`accord/rtl.py`, `accord/ultra96.py`) and on the board.
See [HARDWARE.md](HARDWARE.md), [SIMULATION.md](SIMULATION.md) and [CONFORMANCE.md](CONFORMANCE.md).
