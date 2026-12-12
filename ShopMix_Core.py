"""
ShopMix Core: product-mix optimization for a small fabrication shop.
ENMF 514 Term Project, Fall 2026 (Group 3).

This file holds the whole mathematical model. The Streamlit app (ShopMix_App.py)
imports solve_product_mix() from here, so the terminal program and the web app
always use the same objective and constraints.

Model (integer linear program)
    Sets        i = products, r = resources (machine hours or material)
    Parameters  p_i     profit per unit                         (currency/unit)
                a_ri    amount of resource r one unit uses      (h/unit or m2/unit)
                b_r     amount of resource r available          (h/period or m2/period)
                L_i     minimum units of product i              (units/period, 0 if none)
                U_i     maximum units the market will take      (units/period, blank = no limit)
    Decision    x_i     units of product i to make              (units/period)
    Objective   maximize Z = sum_i p_i x_i                      (currency/period)
    Constraints sum_i a_ri x_i <= b_r        for every resource r
                L_i <= x_i <= U_i             for every product i
                x_i integer >= 0              (whole units)

Default data: NAYO Aluminium, Enugu, Nigeria (Nwobodo-Anyadiegwu, 2023, IEOM Society,
DOI 10.46254/EV01.20230058), one working day of 7 machine hours.

Run in a terminal:  python ShopMix_Core.py  [optional path to an .xlsx input file]
"""

from __future__ import annotations

import math
import sys
import time
from pathlib import Path

import pandas as pd
from ortools.linear_solver import pywraplp

# --------------------------------------------------------------------------
# Input schema
# --------------------------------------------------------------------------
PRODUCT_COL = "Product"
PROFIT_COL = "Profit per unit"
MIN_COL = "Min units"
MAX_COL = "Max units"            # blank cell = no upper limit
RESOURCE_COL = "Resource"
UNIT_COL = "Unit"
AVAIL_COL = "Available"


def use_col(resource: str) -> str:
    """Column name in the product table for how much of a resource one unit uses."""
    return f"{resource} per unit"


DATA_DIR = Path(__file__).resolve().parent / "data"
DATA_PATH = DATA_DIR / "nayo_aluminium_case.xlsx"

# --------------------------------------------------------------------------
# Base case: NAYO Aluminium (all numbers from Nwobodo-Anyadiegwu, 2023, Tables 2-4)
# --------------------------------------------------------------------------
BASE_SETTINGS = {
    "Case name": "NAYO Aluminium, Enugu, Nigeria (base case)",
    "Currency": "₦",
    "Period": "day",
    "Source": "Nwobodo-Anyadiegwu, E. N. (2023), IEOM Society, DOI 10.46254/EV01.20230058, Tables 2-4",
}

BASE_PRODUCTS = pd.DataFrame(
    {
        PRODUCT_COL: ["Sliding window", "Casement window", "Projected window", "Door"],
        PROFIT_COL: [1720.0, 4000.0, 3990.0, 2970.0],
        use_col("Aluminium sheet"): [1.8, 0.9, 1.0, 2.0],
        use_col("Cutting"): [0.5, 0.8, 0.3, 0.6],
        use_col("Drilling"): [0.7, 0.7, 0.2, 0.5],
        use_col("Milling"): [0.2, 0.5, 0.2, 0.3],
        MIN_COL: [0.0, 0.0, 0.0, 0.0],
        MAX_COL: [float("nan")] * 4,                  # no published demand limit
    }
)

BASE_RESOURCES = pd.DataFrame(
    {
        RESOURCE_COL: ["Aluminium sheet", "Cutting", "Drilling", "Milling"],
        UNIT_COL: ["m²", "h", "h", "h"],
        AVAIL_COL: [30.0, 28.0, 7.0, 21.0],
    }
)

DEFAULT_TIME_LIMIT_S = 30


# --------------------------------------------------------------------------
# Validation
# --------------------------------------------------------------------------
def _to_number(series: pd.Series, label: str, allow_blank: bool = False) -> pd.Series:
    values = pd.to_numeric(series, errors="coerce")
    bad_text = values.isna() & series.notna() & (series.astype(str).str.strip() != "")
    if bad_text.any():
        raise ValueError(f"'{label}' must contain numbers only.")
    if not allow_blank and values.isna().any():
        raise ValueError(f"'{label}' needs a number in every row.")
    if any(math.isinf(v) for v in values.dropna()):
        raise ValueError(f"'{label}' must contain finite numbers.")
    return values.astype(float)


def validate_inputs(products: pd.DataFrame, resources: pd.DataFrame, integer: bool = True):
    """Check the two input tables. Returns clean copies or raises ValueError with a plain message."""
    if resources is None or len(resources) == 0:
        raise ValueError("Enter at least one resource.")
    for col in (RESOURCE_COL, AVAIL_COL):
        if col not in resources.columns:
            raise ValueError(f"Resource table is missing the column '{col}'.")
    r = resources.copy()
    if UNIT_COL not in r.columns:
        r[UNIT_COL] = ""
    r = r[[RESOURCE_COL, UNIT_COL, AVAIL_COL]].dropna(how="all").copy()
    if r.empty:
        raise ValueError("Enter at least one resource.")
    r[RESOURCE_COL] = r[RESOURCE_COL].astype(str).str.strip()
    if (r[RESOURCE_COL] == "").any() or (r[RESOURCE_COL].str.lower() == "nan").any():
        raise ValueError("Every resource needs a name.")
    if r[RESOURCE_COL].duplicated().any():
        raise ValueError("Resource names must be unique.")
    r[UNIT_COL] = r[UNIT_COL].fillna("").astype(str).str.strip()
    r[AVAIL_COL] = _to_number(r[AVAIL_COL], AVAIL_COL)
    if (r[AVAIL_COL] < 0).any():
        bad = r.loc[r[AVAIL_COL] < 0, RESOURCE_COL].tolist()
        raise ValueError(f"Amount available cannot be negative (check: {', '.join(bad)}).")

    if products is None or len(products) == 0:
        raise ValueError("Enter at least one product.")
    needed = [PRODUCT_COL, PROFIT_COL, MIN_COL, MAX_COL] + [use_col(n) for n in r[RESOURCE_COL]]
    missing = [c for c in needed if c not in products.columns]
    if missing:
        raise ValueError("Product table is missing the column(s): " + ", ".join(missing))
    p = products[needed].dropna(how="all").copy()
    if p.empty:
        raise ValueError("Enter at least one product.")
    p[PRODUCT_COL] = p[PRODUCT_COL].astype(str).str.strip()
    if (p[PRODUCT_COL] == "").any() or (p[PRODUCT_COL].str.lower() == "nan").any():
        raise ValueError("Every product needs a name.")
    if p[PRODUCT_COL].duplicated().any():
        raise ValueError("Product names must be unique.")
    p[PROFIT_COL] = _to_number(p[PROFIT_COL], PROFIT_COL)          # may be negative (loss-making product)
    p[MIN_COL] = _to_number(p[MIN_COL], MIN_COL, allow_blank=True).fillna(0.0)
    p[MAX_COL] = _to_number(p[MAX_COL], MAX_COL, allow_blank=True)  # NaN = no limit
    for name in r[RESOURCE_COL]:
        p[use_col(name)] = _to_number(p[use_col(name)], use_col(name))
    for col in [MIN_COL, MAX_COL] + [use_col(n) for n in r[RESOURCE_COL]]:
        if (p[col] < 0).any():
            bad = p.loc[p[col] < 0, PRODUCT_COL].tolist()
            raise ValueError(f"'{col}' cannot be negative (check: {', '.join(bad)}).")
    over = p[MAX_COL].notna() & (p[MIN_COL] > p[MAX_COL])
    if over.any():
        raise ValueError(f"Min units is larger than max units for: {', '.join(p.loc[over, PRODUCT_COL])}.")
    if integer:
        for col in (MIN_COL, MAX_COL):
            vals = p[col].dropna()
            if (vals != vals.round()).any():
                raise ValueError(f"'{col}' must be whole numbers when 'Whole units only' is on.")
    # A profitable product that uses no resource and has no max would make profit unlimited.
    uses = p[[use_col(n) for n in r[RESOURCE_COL]]].sum(axis=1)
    free = (uses == 0) & p[MAX_COL].isna() & (p[PROFIT_COL] > 0)
    if free.any():
        raise ValueError("These products use no resource and have no max units, so profit would be "
                         f"unlimited: {', '.join(p.loc[free, PRODUCT_COL])}. Enter a max or a resource use.")
    return p.reset_index(drop=True), r.reset_index(drop=True)


def minimum_order_check(products: pd.DataFrame, resources: pd.DataFrame):
    """Amount of each resource needed just to make the minimum units. Used to explain infeasibility."""
    rows = []
    for _, res in resources.iterrows():
        name = res[RESOURCE_COL]
        need = float((products[use_col(name)] * products[MIN_COL]).sum())
        rows.append((name, res[UNIT_COL], need, float(res[AVAIL_COL])))
    return rows


# --------------------------------------------------------------------------
# Optimization model
# --------------------------------------------------------------------------
STATUS_TEXT = {
    pywraplp.Solver.OPTIMAL: "OPTIMAL",
    pywraplp.Solver.FEASIBLE: "FEASIBLE (not proven optimal)",
    pywraplp.Solver.INFEASIBLE: "INFEASIBLE",
    pywraplp.Solver.UNBOUNDED: "UNBOUNDED",
    pywraplp.Solver.ABNORMAL: "ABNORMAL (solver failure)",
    pywraplp.Solver.NOT_SOLVED: "NOT SOLVED (time limit reached)",
}


def solve_product_mix(products: pd.DataFrame, resources: pd.DataFrame,
                      integer: bool = True, time_limit_s: int = DEFAULT_TIME_LIMIT_S) -> dict:
    """Build and solve the product-mix model. Returns a dictionary of results.

    integer=True  -> integer linear program solved with CBC (branch-and-cut).
    integer=False -> linear program solved with GLOP (simplex); also gives shadow prices.
    """
    p, r = validate_inputs(products, resources, integer)
    n = len(p)
    names = p[PRODUCT_COL].tolist()
    profit = p[PROFIT_COL].tolist()
    lo = p[MIN_COL].tolist()
    hi = p[MAX_COL].tolist()

    solver_name = "CBC" if integer else "GLOP"
    solver = pywraplp.Solver.CreateSolver(solver_name)
    if solver is None:
        raise RuntimeError(f"The {solver_name} solver is not available in this OR-Tools installation.")
    solver.SetTimeLimit(int(time_limit_s * 1000))
    inf = solver.infinity()

    # Decision variables x_i with bounds L_i <= x_i <= U_i (no upper bound when U_i is blank)
    make = solver.IntVar if integer else solver.NumVar
    x = [make(lo[i], inf if pd.isna(hi[i]) else hi[i], f"x_{i+1}") for i in range(n)]

    # Resource constraints: sum_i a_ri x_i <= b_r
    cons = {}
    for _, res in r.iterrows():
        name = res[RESOURCE_COL]
        a = p[use_col(name)].tolist()
        cons[name] = solver.Add(sum(a[i] * x[i] for i in range(n)) <= float(res[AVAIL_COL]), name)

    # Objective: maximize total profit for the period
    solver.Maximize(sum(profit[i] * x[i] for i in range(n)))

    start = time.perf_counter()
    status = solver.Solve()
    elapsed = time.perf_counter() - start

    result = {
        "status": STATUS_TEXT.get(status, f"UNKNOWN ({status})"),
        "ok": status in (pywraplp.Solver.OPTIMAL, pywraplp.Solver.FEASIBLE),
        "optimal": status == pywraplp.Solver.OPTIMAL,
        "solver": solver_name,
        "model_type": "Integer linear program (ILP)" if integer else "Linear program (LP)",
        "solve_time_s": elapsed,
        "variables": solver.NumVariables(),
        "constraints": solver.NumConstraints(),
        "iterations": solver.iterations(),
        "nodes": solver.nodes() if integer else 0,
        "products": p,
        "resources": r,
        "message": "",
    }

    if not result["ok"]:
        if status == pywraplp.Solver.INFEASIBLE:
            short = [f"{nm}: the minimum units need {need:g} {unit} but only {have:g} {unit} are available"
                     for nm, unit, need, have in minimum_order_check(p, r) if need > have + 1e-9]
            result["message"] = ("No production plan can meet every limit. "
                                 + ("; ".join(short) + "." if short else
                                    "Check the minimum units and the amounts available."))
        elif status == pywraplp.Solver.NOT_SOLVED:
            result["message"] = "The solver stopped at the time limit before finding a plan."
        elif status == pywraplp.Solver.UNBOUNDED:
            result["message"] = "Profit has no upper limit. Add a max units value or a resource use."
        else:
            result["message"] = "The solver did not return a usable plan."
        return result

    units = [v.solution_value() for v in x]
    if integer:
        units = [int(round(u)) for u in units]
    else:
        units = [round(u, 6) for u in units]
    plan = pd.DataFrame({
        "Product": names,
        "Units": units,
        "Profit per unit": profit,
        "Profit": [profit[i] * units[i] for i in range(n)],
        "Limit reached": [
            "At min units" if lo[i] > 0 and abs(units[i] - lo[i]) < 1e-6 else
            ("At max units" if not pd.isna(hi[i]) and abs(units[i] - hi[i]) < 1e-6 else "-")
            for i in range(n)],
    })

    rrows = []
    for _, res in r.iterrows():
        name = res[RESOURCE_COL]
        used = float(sum(p[use_col(name)].iloc[i] * units[i] for i in range(n)))
        have = float(res[AVAIL_COL])
        row = {
            "Resource": name,
            "Unit": res[UNIT_COL],
            "Used": round(used, 4),
            "Available": have,
            "Spare": round(have - used, 4),
            "Utilization (%)": round(100 * used / have, 1) if have > 0 else 0.0,
            "Bottleneck?": _bottleneck_label(have - used, p[use_col(name)]),
        }
        if not integer:
            row["Shadow price (per extra unit)"] = round(cons[name].dual_value(), 2) + 0.0
        rrows.append(row)

    result.update({
        "objective": float(solver.Objective().Value()),
        "plan": plan,
        "resource_use": pd.DataFrame(rrows),
        "best_bound": float(solver.Objective().BestBound()) if integer else float(solver.Objective().Value()),
    })
    result["check"] = verify_plan(p, r, units, result["objective"])
    return result


def _bottleneck_label(spare: float, uses: pd.Series) -> str:
    """'Yes' if fully used; 'Nearly' if what is left is too little for one more unit of any product."""
    if spare < 1e-6:
        return "Yes (fully used)"
    positive = uses[uses > 0]
    if len(positive) and spare < positive.min() - 1e-9:
        return "Nearly (no room for one more unit)"
    return "No"


def verify_plan(products: pd.DataFrame, resources: pd.DataFrame, units, reported_objective: float) -> dict:
    """Independent check: recompute profit by hand and test every constraint."""
    profit = float(sum(products[PROFIT_COL].iloc[i] * units[i] for i in range(len(units))))
    issues = []
    for i, u in enumerate(units):
        hi = products[MAX_COL].iloc[i]
        if u < products[MIN_COL].iloc[i] - 1e-6 or (not pd.isna(hi) and u > hi + 1e-6) or u < -1e-9:
            issues.append(f"{products[PRODUCT_COL].iloc[i]} is outside its min/max")
    for _, res in resources.iterrows():
        used = sum(products[use_col(res[RESOURCE_COL])].iloc[i] * units[i] for i in range(len(units)))
        if used > res[AVAIL_COL] + 1e-6:
            issues.append(f"{res[RESOURCE_COL]} uses more than is available")
    return {
        "recomputed_profit": profit,
        "profit_matches": abs(profit - reported_objective) < 1e-6 * max(1.0, abs(profit)),
        "feasible": not issues,
        "issues": issues,
    }


# --------------------------------------------------------------------------
# Second independent check: try every whole-number plan (small cases only)
# --------------------------------------------------------------------------
def enumerate_all_plans(products: pd.DataFrame, resources: pd.DataFrame, max_plans: int = 5_000_000) -> dict:
    """Exhaustive check that does not use any solver.

    Every whole-number plan between the minimums and an upper limit is listed, checked against every
    resource, and its profit computed. The upper limit for each product is its max units, or the most
    units that could fit in the scarcest resource if it were made alone, whichever is smaller, so no
    feasible plan is skipped. Returns None when there are too many plans to list (larger cases).
    """
    import numpy as np

    p, r = validate_inputs(products, resources, integer=True)
    n = len(p)
    A = np.array([[float(p[use_col(nm)].iloc[i]) for i in range(n)] for nm in r[RESOURCE_COL]])  # (m, n)
    b = r[AVAIL_COL].to_numpy(dtype=float)
    lo = p[MIN_COL].to_numpy(dtype=int)
    profit = p[PROFIT_COL].to_numpy(dtype=float)
    hi = []
    for i in range(n):
        cap = [np.floor(b[k] / A[k, i] + 1e-9) for k in range(len(b)) if A[k, i] > 0]
        u = p[MAX_COL].iloc[i]
        limit = min(cap) if cap else (np.inf if pd.isna(u) else u)
        if not pd.isna(u):
            limit = min(limit, u)
        if not np.isfinite(limit):          # uses nothing and has no max: only possible if it loses money
            limit = lo[i]
        hi.append(int(max(limit, lo[i] - 1)))
    sizes = [max(hi[i] - lo[i] + 1, 0) for i in range(n)]
    total = int(np.prod([float(s) for s in sizes])) if sizes else 0
    if total > max_plans:
        return None
    best, best_plans, feasible = -np.inf, [], 0
    start = time.perf_counter()
    if total > 0:
        rest = [np.arange(lo[i], hi[i] + 1) for i in range(1, n)]
        grid = (np.stack(np.meshgrid(*rest, indexing="ij"), axis=-1).reshape(-1, n - 1)
                if n > 1 else np.zeros((1, 0), dtype=int))
        for v in range(lo[0], hi[0] + 1):
            X = np.hstack([np.full((len(grid), 1), v), grid])                  # all plans with x_1 = v
            ok = np.all(X @ A.T <= b + 1e-9, axis=1)
            if not ok.any():
                continue
            feasible += int(ok.sum())
            z = X[ok] @ profit
            m = z.max()
            if m > best + 1e-9:
                best, best_plans = m, [X[ok][j].tolist() for j in np.flatnonzero(np.abs(z - m) < 1e-6)]
            elif abs(m - best) <= 1e-9:
                best_plans += [X[ok][j].tolist() for j in np.flatnonzero(np.abs(z - m) < 1e-6)]
    return {
        "plans_checked": total,
        "feasible_plans": feasible,
        "best_profit": float(best) if feasible else None,
        "best_plans": [[int(x) for x in pl] for pl in best_plans],
        "time_s": time.perf_counter() - start,
    }


# --------------------------------------------------------------------------
# Sensitivity analysis: re-solve while one number changes
# --------------------------------------------------------------------------
def _limiting_text(res: dict) -> str:
    """Short description of what stops the plan from growing."""
    ru, plan = res["resource_use"], res["plan"]
    parts = ru.loc[ru["Bottleneck?"] != "No", "Resource"].tolist()
    if (plan["Limit reached"] == "At max units").any():
        parts.append("max units")
    return ", ".join(parts) if parts else "several resources together"


def sensitivity_sweep(products: pd.DataFrame, resources: pd.DataFrame, kind: str, name: str, values,
                      integer: bool = True, time_limit_s: int = DEFAULT_TIME_LIMIT_S) -> pd.DataFrame:
    """Re-solve the model for each value of one input and record the result.

    kind = "resource": change the amount available of resource `name`
    kind = "profit":   change the profit per unit of product `name`
    """
    p0, r0 = validate_inputs(products, resources, integer)
    if kind == "resource" and name not in set(r0[RESOURCE_COL]):
        raise ValueError(f"Unknown resource '{name}'.")
    if kind == "profit" and name not in set(p0[PRODUCT_COL]):
        raise ValueError(f"Unknown product '{name}'.")
    rows, last_plan = [], None
    for v in values:
        v = round(float(v), 6)
        p, r = p0.copy(), r0.copy()
        if kind == "resource":
            r.loc[r[RESOURCE_COL] == name, AVAIL_COL] = float(v)
        else:
            p.loc[p[PRODUCT_COL] == name, PROFIT_COL] = float(v)
        res = solve_product_mix(p, r, integer=integer, time_limit_s=time_limit_s)
        row = {"Value": round(float(v), 6), "Status": res["status"]}
        if res["ok"]:
            units = res["plan"]["Units"].tolist()
            plan = " / ".join(f"{u:g}" for u in units)
            ru = res["resource_use"]
            row.update({"Profit": res["objective"], "Plan": plan,
                        **{prod: u for prod, u in zip(res["plan"]["Product"], units)},
                        "Limiting": _limiting_text(res),
                        "Plan changed": last_plan is not None and plan != last_plan})
            last_plan = plan
        else:
            row.update({"Profit": None, "Plan": "-", "Limiting": "-", "Plan changed": False})
        rows.append(row)
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------
# Baseline: the planner's rule of thumb
# --------------------------------------------------------------------------
def baseline_rule(products: pd.DataFrame, resources: pd.DataFrame, rank_by: str | None = None) -> dict:
    """Rule of thumb used for comparison (a greedy plan a planner could make by hand).

    rank_by=None      -> "most profitable per unit first"
    rank_by=<resource> -> "most profitable per unit of that resource first"
                          (the Theory of Constraints rule, using the resource the planner sees as the bottleneck)

    1. Make every minimum.
    2. Then add units of the top-ranked product, one at a time, until its max units is reached
       or the next unit would not fit in a resource.
    3. Move to the next product in the ranking and repeat. Products that lose money are not added.
    """
    p, r = validate_inputs(products, resources, integer=True)
    n = len(p)
    units = [int(v) for v in p[MIN_COL]]

    def fits(u):
        for _, res in r.iterrows():
            used = sum(p[use_col(res[RESOURCE_COL])].iloc[i] * u[i] for i in range(n))
            if used > res[AVAIL_COL] + 1e-9:
                return False
        return True

    if rank_by is None:
        label = "Most profitable per unit first"
        score = [float(p[PROFIT_COL].iloc[i]) for i in range(n)]
    else:
        if rank_by not in set(r[RESOURCE_COL]):
            raise ValueError(f"Unknown resource '{rank_by}'.")
        label = f"Most profitable per unit of {rank_by} first"
        a = p[use_col(rank_by)]
        score = [float(p[PROFIT_COL].iloc[i]) / a.iloc[i] if a.iloc[i] > 0 else math.inf for i in range(n)]

    if not fits(units):
        return {"ok": False, "label": label,
                "message": "The minimum units alone do not fit, so the rule cannot make a plan."}
    for i in sorted(range(n), key=lambda i: -score[i]):
        if p[PROFIT_COL].iloc[i] <= 0:
            continue
        hi = p[MAX_COL].iloc[i]
        while pd.isna(hi) or units[i] < hi:
            units[i] += 1
            if not fits(units):
                units[i] -= 1
                break
    profit = float(sum(p[PROFIT_COL].iloc[i] * units[i] for i in range(n)))
    plan = pd.DataFrame({"Product": p[PRODUCT_COL], "Units": units,
                         "Profit": [p[PROFIT_COL].iloc[i] * units[i] for i in range(n)]})
    return {"ok": True, "label": label, "units": units, "objective": profit, "plan": plan}


def baseline_most_profitable_first(products: pd.DataFrame, resources: pd.DataFrame) -> dict:
    """Baseline 1: most profitable per unit first."""
    return baseline_rule(products, resources, None)


def default_bottleneck_guess(resources: pd.DataFrame) -> str:
    """The resource a planner would call the bottleneck without a model: the machine (unit 'h')
    with the fewest hours available; if no resource is in hours, the smallest resource."""
    r = resources.dropna(subset=[RESOURCE_COL]).copy()
    r[AVAIL_COL] = pd.to_numeric(r[AVAIL_COL], errors="coerce")
    hours = r[r.get(UNIT_COL, pd.Series([""] * len(r))).astype(str).str.strip().str.lower() == "h"]
    pool = hours if not hours.empty else r
    return str(pool.sort_values(AVAIL_COL).iloc[0][RESOURCE_COL])


# --------------------------------------------------------------------------
# Excel input / output
# --------------------------------------------------------------------------
def read_workbook(file):
    """Read a workbook with sheets 'Products', 'Resources' and (optional) 'Settings'.

    Returns (products, resources, settings_dict).
    """
    try:
        sheets = pd.read_excel(file, sheet_name=None, engine="openpyxl")
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"Could not read the Excel file: {exc}") from exc
    if "Products" not in sheets or "Resources" not in sheets:
        raise ValueError("The workbook needs two sheets named 'Products' and 'Resources'.")
    settings = dict(BASE_SETTINGS)
    settings["Case name"] = "Uploaded data"
    settings["Source"] = ""
    if "Settings" in sheets:
        s = sheets["Settings"]
        if {"Setting", "Value"}.issubset(s.columns):
            for _, row in s.dropna(subset=["Setting"]).iterrows():
                val = "" if pd.isna(row["Value"]) else str(row["Value"]).strip()
                settings[str(row["Setting"]).strip()] = val
    return sheets["Products"], sheets["Resources"], settings


def write_workbook(path, products: pd.DataFrame, resources: pd.DataFrame, settings: dict | None = None) -> None:
    settings = settings or BASE_SETTINGS
    with pd.ExcelWriter(path, engine="openpyxl") as xw:
        products.to_excel(xw, sheet_name="Products", index=False)
        resources.to_excel(xw, sheet_name="Resources", index=False)
        pd.DataFrame({"Setting": list(settings), "Value": list(settings.values())}).to_excel(
            xw, sheet_name="Settings", index=False)


# --------------------------------------------------------------------------
# Terminal program (Stage A in the course tutorial)
# --------------------------------------------------------------------------
def main() -> None:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else DATA_PATH
    if path.exists():
        products, resources, settings = read_workbook(path)
    else:
        products, resources, settings = BASE_PRODUCTS.copy(), BASE_RESOURCES.copy(), dict(BASE_SETTINGS)
    cur, per = settings.get("Currency", ""), settings.get("Period", "period")
    print(f"Case: {settings.get('Case name', '')}")
    print(f"Amount available per {per} (press Enter to keep the value shown):")
    for idx, row in resources.iterrows():
        raw = input(f"  {row[RESOURCE_COL]} ({row[UNIT_COL]}) [{row[AVAIL_COL]}]: ").strip()
        if raw:
            resources.loc[idx, AVAIL_COL] = float(raw)
    try:
        res = solve_product_mix(products, resources)
    except (ValueError, RuntimeError) as exc:
        print("Input error:", exc)
        return
    print("\nStatus:", res["status"], f"| solver {res['solver']} | {res['solve_time_s']*1000:.1f} ms")
    if not res["ok"]:
        print(res["message"])
        return
    print(res["plan"].to_string(index=False))
    print(f"\nProfit per {per}: {cur}{res['objective']:,.2f}")
    print(res["resource_use"].to_string(index=False))
    for rank_by in (None, default_bottleneck_guess(resources)):
        base = baseline_rule(products, resources, rank_by)
        if base["ok"]:
            print(f"Rule of thumb ({base['label']}): {base['units']} = {cur}{base['objective']:,.2f}"
                  f"  ->  optimization adds {cur}{res['objective'] - base['objective']:,.2f} per {per}")


if __name__ == "__main__":
    main()
