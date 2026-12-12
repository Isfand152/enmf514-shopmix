"""Reproduce every number reported for the NAYO case study.

Run from this folder:
    python reproduce_results.py            # case study, baselines, scenarios, solver-free check, sensitivity
    python reproduce_results.py --scaling  # also the random-instance timing study (about 1 minute)

Writes results/case_study_results.csv, exhaustive_check.csv, sensitivity_aluminium.csv,
sensitivity_drilling.csv and profit_ranges.csv (and results/scaling.csv with --scaling).
Solve times depend on the computer; plans and profits do not.
"""
import sys
from pathlib import Path

import pandas as pd

from ShopMix_Core import (AVAIL_COL, BASE_PRODUCTS, BASE_RESOURCES, DATA_DIR, MAX_COL, MIN_COL, PRODUCT_COL,
                          PROFIT_COL, RESOURCE_COL, UNIT_COL, baseline_rule, enumerate_all_plans, read_workbook,
                          sensitivity_sweep, solve_product_mix, use_col)

OUT = Path(__file__).resolve().parent / "results"
OUT.mkdir(exist_ok=True)


def case_study():
    cases = [("Base", DATA_DIR / "nayo_aluminium_case.xlsx")]
    cases += [(f.stem.split("_")[0], f) for f in sorted((DATA_DIR / "scenarios").glob("S*.xlsx"))]
    rows = []
    for name, f in cases:
        p, r, s = read_workbook(f)
        ip = solve_product_mix(p, r, integer=True)
        lp = solve_product_mix(p, r, integer=False)
        b1 = baseline_rule(p, r, None)
        b2 = baseline_rule(p, r, "Drilling")
        ru = ip["resource_use"]
        rows.append({
            "Case": name, "Description": s["Case name"], "Status": ip["status"],
            "Plan S/C/P/D": "/".join(map(str, ip["plan"]["Units"])),
            "Profit ILP": ip["objective"], "Best bound": ip["best_bound"], "Profit LP": round(lp["objective"], 2),
            "Rule 1 plan": "/".join(map(str, b1["units"])), "Rule 1 profit": b1["objective"],
            "Rule 2 plan": "/".join(map(str, b2["units"])), "Rule 2 profit": b2["objective"],
            "Limiting (ILP)": ", ".join(ru.loc[ru["Bottleneck?"] != "No", "Resource"]),
            "Used alu/cut/drill/mill": "/".join(f"{v:g}" for v in ru["Used"]),
            "LP shadow alu/cut/drill/mill": "/".join(f"{v:g}" for v in lp["resource_use"]["Shadow price (per extra unit)"]),
            "Independent check passed": ip["check"]["profit_matches"] and ip["check"]["feasible"],
            "Solve time (ms)": round(ip["solve_time_s"] * 1000, 2), "B&B nodes": ip["nodes"],
        })
    df = pd.DataFrame(rows)
    df.to_csv(OUT / "case_study_results.csv", index=False)
    with pd.option_context("display.width", 250, "display.max_columns", 30):
        print(df.drop(columns=["Description", "Best bound"]).to_string(index=False))
    print()
    for f in ["T1_infeasible_order.xlsx", "T2_invalid_min_above_max.xlsx"]:
        p, r, _ = read_workbook(DATA_DIR / "scenarios" / f)
        try:
            res = solve_product_mix(p, r)
            print(f"{f}: {res['status']} - {res['message']}")
        except ValueError as exc:
            print(f"{f}: input rejected - {exc}")


def exhaustive():
    """Solver-free check: list every whole-number plan for the base case and each scenario."""
    rows = []
    files = [("Base", DATA_DIR / "nayo_aluminium_case.xlsx")]
    files += [(f.stem.split("_")[0], f) for f in sorted((DATA_DIR / "scenarios").glob("S*.xlsx"))]
    for name, f in files:
        p, r, _ = read_workbook(f)
        e = enumerate_all_plans(p, r)
        ip = solve_product_mix(p, r)
        rows.append({"Case": name, "Plans listed": e["plans_checked"], "Plans that fit": e["feasible_plans"],
                     "Best profit (listing)": e["best_profit"], "Best plan(s)": "; ".join("/".join(map(str, pl)) for pl in e["best_plans"]),
                     "CBC profit": ip["objective"], "Same": abs(e["best_profit"] - ip["objective"]) < 1e-6})
    df = pd.DataFrame(rows)
    df.to_csv(OUT / "exhaustive_check.csv", index=False)
    print(df.to_string(index=False))


def sensitivity():
    """Sensitivity sweeps for the report (Figure 3 and Table 10)."""
    import numpy as np
    for res, vals, fname in [("Aluminium sheet", np.arange(10, 50.01, 0.5), "sensitivity_aluminium.csv"),
                             ("Drilling", np.arange(0, 21.01, 0.25), "sensitivity_drilling.csv")]:
        ip = sensitivity_sweep(BASE_PRODUCTS, BASE_RESOURCES, "resource", res, vals, integer=True)
        lp = sensitivity_sweep(BASE_PRODUCTS, BASE_RESOURCES, "resource", res, vals, integer=False)
        out = ip[["Value", "Status", "Profit", "Plan", "Limiting"]].rename(columns={"Profit": "Profit ILP", "Plan": "Plan ILP"})
        out["Profit LP"] = lp["Profit"].round(2).values
        out.to_csv(OUT / fname, index=False)
    base_plan = "0 / 2 / 28 / 0"
    rows = []
    for prod, cur in zip(BASE_PRODUCTS[PRODUCT_COL], BASE_PRODUCTS[PROFIT_COL]):
        df = sensitivity_sweep(BASE_PRODUCTS, BASE_RESOURCES, "profit", prod, np.arange(0, 15000.01, 10))
        same = set(df.loc[df["Plan"] == base_plan, "Value"].round(2))
        lo = hi = cur
        while round(lo - 10, 2) in same:
            lo -= 10
        while round(hi + 10, 2) in same:
            hi += 10
        nxt_up = df.loc[df["Value"] == hi + 10, "Plan"].tolist()
        nxt_dn = df.loc[df["Value"] == lo - 10, "Plan"].tolist()
        rows.append({"Product": prod, "Current profit": cur, "Plan unchanged from": lo, "to": hi,
                     "Plan just below": nxt_dn[0] if nxt_dn else "-", "Plan just above": nxt_up[0] if nxt_up else "-"})
    df = pd.DataFrame(rows)
    df.to_csv(OUT / "profit_ranges.csv", index=False)
    print(df.to_string(index=False))


def scaling():
    import numpy as np
    rng = np.random.default_rng(514)
    rows = []
    for n, m in [(4, 4), (10, 5), (25, 8), (50, 10), (100, 15), (200, 20)]:
        for rep in range(3):
            a = rng.uniform(0.1, 2.0, size=(m, n))
            prof = rng.uniform(1000, 5000, size=n)
            mx = rng.integers(5, 40, size=n).astype(float)
            av = a.sum(axis=1) * rng.uniform(2, 6, size=m)
            p = pd.DataFrame({PRODUCT_COL: [f"P{i}" for i in range(n)], PROFIT_COL: prof, MIN_COL: 0.0, MAX_COL: mx})
            for j in range(m):
                p[use_col(f"R{j}")] = a[j]
            r = pd.DataFrame({RESOURCE_COL: [f"R{j}" for j in range(m)], UNIT_COL: "h", AVAIL_COL: av})
            res = solve_product_mix(p, r, integer=True, time_limit_s=10)
            gap = 100 * (res["best_bound"] - res["objective"]) / res["objective"]
            rows.append({"Products": n, "Resources": m, "Run": rep + 1, "Status": res["status"],
                         "Solve time (ms)": round(res["solve_time_s"] * 1000, 1), "B&B nodes": res["nodes"],
                         "Gap (%)": round(gap, 4), "Check passed": res["check"]["feasible"]})
            print(rows[-1], flush=True)
    pd.DataFrame(rows).to_csv(OUT / "scaling.csv", index=False)


if __name__ == "__main__":
    case_study()
    exhaustive()
    sensitivity()
    if "--scaling" in sys.argv:
        scaling()
