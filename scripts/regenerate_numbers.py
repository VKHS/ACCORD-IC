#!/usr/bin/env python3
"""Recompute every derived number of the paper from the ledger inputs and compare it with the
value the paper prints.

Reads ledger/paper_reported.json (inputs and printed outputs), recomputes the derived values with
the repository's own code (accord.stats, accord.theory), and reports each as PASS when it agrees
with the printed value to within the rounding of the printed inputs. Exits non-zero on any FAIL.
This checks the paper's arithmetic; it does not reproduce any experiment.

    python scripts/regenerate_numbers.py [--json outputs/derived_numbers.json]
"""
from __future__ import annotations

import argparse
import json
import math
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from accord import stats, theory                                   # noqa: E402
from accord.stats import composites as comp                         # noqa: E402

CHECKS: list[dict] = []


def check(group, name, got, want, tol):
    CHECKS.append({"group": group, "name": name, "recomputed": got, "reported": want, "tol": tol,
                   "ok": bool(abs(got - want) <= tol + 1e-12)})


def prod_tol(prod, e, p99):
    """Rounding of E (2 d.p.) and p99 (3 d.p.) propagated to their product, plus rounding of it."""
    return prod * (0.005 / e + 0.0005 / p99) + 0.0005


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default=None, help="write the recomputed numbers here")
    args = ap.parse_args()
    L = json.loads((ROOT / "ledger" / "paper_reported.json").read_text(encoding="utf-8"))

    # ---- Table 5: paired differences, intervals, EDP99 ------------------------------------
    t5 = L["table5"]; n = t5["n_images"]
    for camp in ("reference_campaign", "optimized_campaign"):
        c = t5[camp]
        a = c["accord_ic"]
        check("Table 5", f"{camp} ACCORD-IC EDP99", a["energy_mj"] * a["p99_ms"], a["edp99"],
              prod_tol(a["edp99"], a["energy_mj"], a["p99_ms"]))
        for row in c["controls"]:
            r = stats.tost(row["n01"], row["n10"], n)
            nm = f'{camp[:3]} {row["name"].split(" (")[0]}'
            check("Table 5", f"{nm}: Delta (pp)", 100 * r.delta, row["delta_pp"], 0.051)
            check("Table 5", f"{nm}: CI95 lower", 100 * r.ci95[0], row["ci95_pp"][0], 0.0101)
            check("Table 5", f"{nm}: CI95 upper", 100 * r.ci95[1], row["ci95_pp"][1], 0.0101)
            check("Table 5", f"{nm}: EDP99", row["energy_mj"] * row["p99_ms"], row["edp99"],
                  prod_tol(row["edp99"], row["energy_mj"], row["p99_ms"]))
            check("Table 5", f"{nm}: Top-1 gap to ACCORD-IC (pp)", a["top1_pct"] - row["top1_pct"],
                  row["delta_pp"], 0.1)           # Top-1 values are printed to 0.1
    m = t5["optimized_campaign"]["controls"][1]
    check("Table 5", "matched: 90% half-width (pp)", 100 * stats.tost(38, 38, n).ci90[1],
          m["ci90_halfwidth_pp"], 0.0006)
    check("Table 5", "ungated: 90% interval lower (pp)",
          100 * stats.tost(120, 130, n).ci90[0], t5["reductions_pct"]["ungated_q10"]["top1_delta_ci90_pp"][0], 0.0051)
    check("Table 5", "ungated: 90% interval upper (pp)",
          100 * stats.tost(120, 130, n).ci90[1], t5["reductions_pct"]["ungated_q10"]["top1_delta_ci90_pp"][1], 0.0051)
    for nm, key in (("unchecked q6", 5), ("ungated", 6)):
        row = t5["reference_campaign"]["controls"][key]
        lp = stats.paired.mcnemar_exact_log10p(row["n01"], row["n10"])
        want = t5["mcnemar_p"]["unchecked_q6"] if key == 5 else t5["mcnemar_p"]["ungated"]
        check("Table 5", f"McNemar p {nm} (log10)", lp, math.log10(want), 0.02 if key == 5 else 0.005)
    check("Table 5", "McNemar p matched", 10 ** stats.paired.mcnemar_exact_log10p(38, 38), 1.0, 1e-9)

    # ---- Table 5: reductions --------------------------------------------------------------
    red = t5["reductions_pct"]
    ref = t5["reference_campaign"]["accord_ic"]; opt = t5["optimized_campaign"]["accord_ic"]
    pairs = {"matched_q10": (opt, t5["optimized_campaign"]["controls"][1]),
             "ungated_q10": (ref, t5["reference_campaign"]["controls"][6]),
             "unchecked_q6": (ref, t5["reference_campaign"]["controls"][5])}
    for k, (a, c) in pairs.items():
        e = comp.reduction_pct(a["energy_mj"], c["energy_mj"])
        p = comp.reduction_pct(a["p99_ms"], c["p99_ms"])
        d = comp.reduction_pct(a["energy_mj"] * a["p99_ms"], c["energy_mj"] * c["p99_ms"])
        check("Table 5", f"{k}: energy %", e, red[k]["energy"], 0.11)
        check("Table 5", f"{k}: p99 %", p, red[k]["p99"], 0.11)
        check("Table 5", f"{k}: EDP99 %", d, red[k]["edp99"], 0.21)
    r = red["matched_q10"]["ratios"]
    check("Table 5", "matched: energy x p99 ratio", r[0] * r[1], r[2], 0.0016)
    check("Table 5", "matched: energy share of log reduction (%)",
          100 * comp.log_share(0.35 / 0.57, 0.49), red["matched_q10"]["energy_log_share_pct"], 0.6)
    check("Table 5", "ungated: energy share of log reduction (%)",
          100 * comp.log_share(0.39 / 0.86, 0.39 * 0.176 / (0.86 * 0.286)), red["ungated_q10"]["log_split_pct"][0], 0.6)

    # ---- Proposition 2 worked example -------------------------------------------------------
    pr = stats.tost(38, 38, n); ex = L["prop2_example"]["matched"]
    check("Prop. 2", "matched s (pp)", 100 * pr.s, ex["s_pp"], 0.0006)
    check("Prop. 2", "matched threshold (pp)", 100 * pr.threshold, ex["threshold_pp"], 0.0006)
    check("Prop. 2", "matched z", pr.z_tost, ex["z"], 0.006)
    check("Prop. 2", "matched p", pr.p_tost_at_zero, ex["p"], 0.00006)
    check("Prop. 2", "matched power at zero", pr.power_at_zero, ex["power_at_zero"], 0.006)
    ug = stats.tost(120, 130, n); ex = L["prop2_example"]["ungated"]
    check("Prop. 2", "ungated s (pp)", 100 * ug.s, ex["s_pp"], 0.0006)
    check("Prop. 2", "s_max at the 0.25-pp margin (pp)", 100 * ug.s_max, ex["s_max_pp"], 0.0006)

    # ---- Table 6: zero-event bounds, formal and physical -------------------------------------
    z = L["table6"]["zero_event"]
    for k, v in z.items():
        for camp in ("reference", "optimized"):
            check("Table 6", f"UCB {k} ({camp})", stats.clopper_pearson_zero_event_ucb(v[camp]["n"]) * 1e8,
                  v[camp]["ucb"] * 1e8, v[camp]["ucb"] * 1e8 * 0.006)
    check("Table 6", "UCB = 4.38/n rule at n = 10^4", stats.ucb_rule_of_n(1e4) * 1e4, 4.38, 0.005)
    ph = L["table6"]["physical_bootstrap95"]
    for camp in ("reference", "optimized"):
        e, p99 = ph[camp]["energy_mj"][0], ph[camp]["p99_ms"][0]
        check("Table 6", f"{camp} EDP99 from E and p99", e * p99, ph[camp]["edp99"][0], 0.0006)
    cv = L["table6"]["counter_to_rail_validation"]
    check("Table 6", "relation path energy delta (mJ)", t5["optimized_campaign"]["accord_ic"]["energy_mj"]
          - t5["optimized_campaign"]["controls"][0]["energy_mj"], L["headline"]["relation_path_energy_mj"], 0.0001)
    check("Table 6", "relation path energy (%)", 100 * (0.35 / 0.29 - 1), L["headline"]["relation_path_energy_pct"], 0.06)
    check("Table 6", "relation path p99 (us)", 1e3 * (0.158 - 0.156), L["headline"]["relation_path_p99_us"], 0.0001)
    check("Table 6", "relation path p99 (%)", 100 * (0.158 / 0.156 - 1), L["headline"]["relation_path_p99_pct"], 0.06)

    # ---- Table 4 / Fig. 3 -----------------------------------------------------------------
    for camp in ("reference", "optimized"):
        own = L["table4_ownership"][camp]
        parts = [v for k, v in own.items() if k != "total"]
        for i, col in enumerate(("LUT", "FF", "DSP", "BRAM")):
            check("Table 4", f"{camp} {col} column sum", sum(p[i] for p in parts), own["total"][i], 0.051)
        for k, v in own.items():
            if k != "total":
                check("Table 4", f"{camp} {k} LUT share (%)", 100 * v[0] / own["total"][0], v[4], 0.06)
    o = L["table4_ownership"]["optimized"]
    check("Table 4", "gate LUT share (%) optimized",
          100 * (o["gate_checker_gct_replay"][0] + o["gate_messages_shadow_commit"][0]) / o["total"][0],
          L["headline"]["gate_lut_share_pct"], 0.06)
    check("Table 4", "gate DSP optimized", o["gate_checker_gct_replay"][2] + o["gate_messages_shadow_commit"][2], 7, 0)
    cfg = L["config"]
    for camp in ("reference", "optimized"):
        check("Fig. 3", f"throughput {camp} from II (kframe/s)", comp_kfps(cfg["ii_cycles"][camp]),
              cfg["throughput_kframe_s"][camp], 0.006)
        lb = cfg["latency_budget_kcycles"][camp]
        check("Fig. 3", f"p999 share of T_max {camp} (%)", 100 * lb["p999"] * 1e3 / cfg["t_max_cycles"],
              lb["p999_pct_tmax"], 0.06)
    st = cfg["storage"]
    check("Storage", "proof + visibility (KiB)", st["proof_service_kib"] + st["visibility_state_kib"], st["total_kib"], 0.051)
    check("Storage", "ratio to the learned graph", st["total_kib"] / st["learned_graph_kib"], st["ratio_to_graph"], 0.006)
    check("Storage", "share of optimized PL storage (%)", 100 * st["total_kib"] / st["optimized_pl_logical_kib"],
          st["share_of_optimized_pl_pct"], 0.06)

    f3 = L["fig3_rates"]; d = f3["derived_counts_per_10k_frames_opt"]
    post = 10000 * 0.26 * 16
    check("Fig. 3", "post-exit destinations per 10k frames", post, d["post_exit_destinations"], 0.5)
    check("Fig. 3", "R=0 destinations", post * 0.78, d["R0_destinations"], 0.5)
    req = post * 0.22
    check("Fig. 3", "requested destinations", req, d["requested_destinations"], 0.5)
    for nm, frac in zip(("q6", "q7", "q8_q9", "q10"), (0.87, 0.10, 0.025, 0.005)):
        check("Fig. 3", f"stop depth count {nm}", req * frac, d[nm], 0.51)
    check("Fig. 3", "full-precision service fraction (%)", 100 * d["q10"] / post,
          f3["full_precision_service_fraction_pct"], 0.006)
    sd = L["stop_depth_tables"]
    for camp, h in (("optimized", (.87, .10, .025, .005)), ("reference", (.84, .12, .03, .01))):
        (lo, hi), _ = theory.stop_depth_moments(*h)
        check("Sec. 5", f"E[T_stop] lower ({camp})", lo, sd["E_Tstop_range"][camp][0], 0.0006)
        check("Sec. 5", f"E[T_stop] upper ({camp})", hi, sd["E_Tstop_range"][camp][1], 0.0006)
        p0 = 1 - h[0]
        lo_p = theory.phi_from_tail([h[1] + h[2] + h[3], h[2] + h[3], h[3], h[3]])
        hi_p = theory.phi_from_tail([h[1] + h[2] + h[3], h[2] + h[3], h[2] + h[3], h[3]])
        check("Sec. 5", f"phi lower ({camp}, %)", 100 * lo_p, sd["bit_product_fraction_phi_pct"][camp][0], 0.1)
        check("Sec. 5", f"phi upper ({camp}, %)", 100 * hi_p, sd["bit_product_fraction_phi_pct"][camp][1], 0.1)
        check("Sec. 5", f"p0-only bound ({camp}, %)", 100 * theory.phi_p0_bound(p0), sd["p0_only_bound_pct"][camp], 0.1)
    check("Sec. 5", "mean stop depth over post-exit destinations, lower", 0.22 * 0.170, f3["mean_stop_depth_all_post_exit_planes"][0], 0.0006)
    check("Sec. 5", "mean stop depth over post-exit destinations, upper", 0.22 * 0.195, f3["mean_stop_depth_all_post_exit_planes"][1], 0.0006)
    tc = sd["theory_constants"]
    tb = theory.term_budget()
    for k in ("q6q6", "cross", "rr"):
        check("Sec. 5", f"term budget {k} (%)", 100 * tb[k], tc["term_budget_pct"][k], 0.051 if k != "rr" else 0.006)
    for t in range(4):
        check("Sec. 5", f"Gamma_{t}/range (%)", 100 * theory.gamma_ratio(t), tc["gamma_ratio_pct_t0_to_t3"][t], 0.0051)
    G0 = theory.gamma(0); f = 1 / (2 * G0)
    check("Sec. 5", "E[T_cert] coefficient on A", theory.prop1_expected(0, f, 0), tc["expected_depth_coeff_on_A"], 0.006)
    check("Sec. 5", "phi_cert coefficient on A", theory.phi_cert_bound(0, f, 0) - 0.36, tc["phi_cert_coeff_on_A"], 0.0006)
    check("Sec. 5", "Fig. 2 example T_cert", theory.t_cert_eq8(tc["fig2_example_gap"]), tc["fig2_example_T_cert"], 0)

    # ---- Fig. 5: the composites of panel (a) against panels (b)-(e) and the text -----------
    f5 = L["breadth"]["fig5"]; tasks = f5["tasks"]
    cb, pa, cc = f5["b_clustervig_over_optimized"], f5["a_composite_plane"], f5["c_codesigned"]
    top_opt, top_cv = L["breadth"]["top1_opt_pct"], L["breadth"]["top1_clustervig_pct"]
    for i, t in enumerate(tasks):
        x, y = pa["peers"]["ClusterViG"][t]                    # AEDP and A_R relative to optimized
        edp = x * y * top_opt[i] / top_cv[i]                   # EDP99 = A_R * AEDP / Top-1
        check("Fig. 5", f"ClusterViG AEDP ratio, {t}", x, cb["aedp"][i], 0.06)
        check("Fig. 5", f"ClusterViG EDP99 ratio = A_R AEDP / Top-1, {t}", edp, cb["edp99"][i], 0.06)
        check("Fig. 5", f"ClusterViG U_sigma ratio = AEDP / EDP99, {t}", x / edp, cb["u_sigma"][i], 0.06)
        check("Fig. 5", f"EDP99 share of the log ratio (%), {t}", 100 * comp.log_share(edp, x),
              cb["edp99_log_share_pct"][i], 0.6)
    prods = [x * y for peer in pa["peers"].values() for x, y in peer.values()]
    lo_hi = L["breadth"]["peer_product_ratio_range"]
    check("Fig. 5", "smallest peer product A_R AEDP / optimized", min(prods), lo_hi[0], 0.08)
    check("Fig. 5", "largest peer product A_R AEDP / optimized", max(prods), lo_hi[1], 0.08)
    ref_tot, opt_tot = L["table4_ownership"]["reference"]["total"], L["table4_ownership"]["optimized"]["total"]
    u_ref = comp.utilization_sigma(ref_tot[0] * 1e3, ref_tot[1] * 1e3, ref_tot[2], ref_tot[3])
    u_opt = comp.utilization_sigma(opt_tot[0] * 1e3, opt_tot[1] * 1e3, opt_tot[2], opt_tot[3])
    hd = L["headline"]
    check("Fig. 5", "reference build AEDP / optimized, CIFAR-100 (Tables 4-5)",
          comp.aedp(hd["ref_edp99"], u_ref) / comp.aedp(hd["edp99_opt"], u_opt), pa["reference_build"]["CIFAR-100"][0], 0.03)
    check("Fig. 5", "reference build A_R / optimized, CIFAR-100 (Tables 4-5)",
          comp.ar(hd["ref_top1_pct"], u_ref) / comp.ar(hd["top1_opt_pct"], u_opt), pa["reference_build"]["CIFAR-100"][1], 0.005)
    for pt in cc["all_48_points"]:
        check("Fig. 5", f"AEDP / anchor factorises, N = {pt['N']}, D = {pt['D']}",
              cc["aedp_over_anchor_N"][str(pt["N"])] * cc["aedp_over_anchor_D"][str(pt["D"])], pt["aedp_over_anchor"], 0.003)
    dq, de = f5["d_q6_closure_pct"], f5["e_demand_over_anchor"]
    c100 = L["breadth"]["cifar100_q6_closure_pct"]
    check("Fig. 5", "CIFAR-100 q6 closure at N = 16 (%)", dq["N_at_D128"]["CIFAR-100"][0], c100["N16_to_N96_D128"][0], 0)
    check("Fig. 5", "CIFAR-100 q6 closure at N = 96 (%)", dq["N_at_D128"]["CIFAR-100"][-1], c100["N16_to_N96_D128"][1], 0)
    check("Fig. 5", "CIFAR-100 q6 closure at D = 64 (%)", dq["D_at_N16"]["CIFAR-100"][0], c100["D64_to_D256_N16"][0], 0)
    check("Fig. 5", "CIFAR-100 q6 closure at D = 256 (%)", dq["D_at_N16"]["CIFAR-100"][1], c100["D64_to_D256_N16"][1], 0)
    check("Fig. 5", "CIFAR-100 plane-service demand at N = 96", de["N_at_D128"]["CIFAR-100"][-1],
          L["breadth"]["plane_service_demand_vs_anchor_at_N96"], 0.05)
    check("Fig. 5", "anchor q6 closure = the headline 87 %", dq["N_at_D128"]["CIFAR-100"][0], hd["q6_closure_pct"], 0)
    f1 = L["fig1_dataflow"]["lut_bar_optimized"]
    check("Fig. 1", "gate LUT share = 6.1 + 6.4 (%)", f1["gate_checker_gct_replay_pct"] + f1["gate_messages_shadow_commit_pct"],
          f1["gate_pct"], 0.051)
    check("Fig. 1", "LUT shares sum to 100 (%)", f1["base_pct"] + f1["speculative_pct"] + f1["gate_pct"], 100.0, 0.11)
    check("Fig. 3", "reference admitted frames = 6.9 + 0.1 + 21.0 (%)",
          f3["r_frame_2_pct_reference"] + f3["fail_closed_pct_of_frames"]["reference"] + f3["reference_lower_degree_or_base_pct"],
          f3["admitted_pct_of_frames"]["reference"], 0.051)

    # ---- composites (derived only, no printed value to compare with) -----------------------
    own = L["table4_ownership"]["optimized"]["total"]
    u_sigma = comp.utilization_sigma(own[0] * 1e3, own[1] * 1e3, own[2], own[3])
    derived = {"U_sigma_optimized": u_sigma,
               "AEDP_optimized": comp.aedp(0.055, u_sigma), "AR_optimized": comp.ar(93.0, u_sigma)}

    # ---- report ---------------------------------------------------------------------------
    w = max(len(c["name"]) for c in CHECKS)
    bad = 0
    group = None
    for c in CHECKS:
        if c["group"] != group:
            group = c["group"]; print(f"\n[{group}]")
        flag = "PASS" if c["ok"] else "FAIL"
        bad += not c["ok"]
        print(f"  {flag}  {c['name']:<{w}}  recomputed {c['recomputed']:>12.5g}   reported {c['reported']:>12.5g}")
    print(f"\n{len(CHECKS) - bad}/{len(CHECKS)} checks agree with the printed values within rounding.")
    print("Derived without a printed counterpart:", {k: round(v, 4) for k, v in derived.items()})
    if args.json:
        out = pathlib.Path(args.json); out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({"checks": CHECKS, "derived": derived}, indent=2))
    return 1 if bad else 0


def comp_kfps(cycles: float, f_hz: float = 200e6) -> float:
    return f_hz / cycles / 1e3


if __name__ == "__main__":
    raise SystemExit(main())
