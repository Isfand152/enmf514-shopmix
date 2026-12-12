"""Worked calculations for the NAYO base case, done the way they are taught in ENMF 514 Week 6.

Run from this folder:   python hand_calculations.py

1. Simplex method with exact fractions (standard form, slack variables, most-negative Row 0 rule,
   minimum-ratio test, Gauss-Jordan pivots), printing every tableau.
2. Reading the final tableau: decisions, slacks, shadow prices, reduced costs.
3. Sensitivity report (Excel Solver style): allowable increase/decrease for every objective
   coefficient and right-hand side, from the final tableau.
4. The dual LP and the strong-duality check.
5. Branch-and-bound by hand for the integer model (each node is an LP solved with GLOP).
6. Optional cross-check with SciPy linprog/milp (HiGHS), the Week 7 Python method.

Writes results/hand_simplex.txt, results/hand_sensitivity.csv and results/hand_branch_and_bound.csv.
"""
from __future__ import annotations

import math
from fractions import Fraction as F
from pathlib import Path

import pandas as pd
from ortools.linear_solver import pywraplp

OUT = Path(__file__).resolve().parent / "results"
OUT.mkdir(exist_ok=True)

PRODUCTS = ["x1 sliding", "x2 casement", "x3 projected", "x4 door"]
RESOURCES = ["Aluminium sheet (m²)", "Cutting (h)", "Drilling (h)", "Milling (h)"]
C = [F(1720), F(4000), F(3990), F(2970)]
A = [[F("1.8"), F("0.9"), F("1.0"), F("2.0")],
     [F("0.5"), F("0.8"), F("0.3"), F("0.6")],
     [F("0.7"), F("0.7"), F("0.2"), F("0.5")],
     [F("0.2"), F("0.5"), F("0.2"), F("0.3")]]
B = [F(30), F(28), F(7), F(21)]
COLS = ["x1", "x2", "x3", "x4", "s1", "s2", "s3", "s4"]


def fmt(v: F) -> str:
    x = float(v)
    return f"{x:,.4f}".rstrip("0").rstrip(".") if abs(x - round(x)) > 1e-9 else f"{int(round(x)):,}"


def show(T, basis, title, lines):
    lines.append(title)
    lines.append("Basic | " + " | ".join(f"{c:>9}" for c in COLS + ["RHS"]))
    for name, row in zip(["Z"] + basis, T):
        lines.append(f"{name:>5} | " + " | ".join(f"{fmt(v):>9}" for v in row))
    lines.append("")


def simplex():
    """Course tableau convention: Row 0 is Z - sum c_j x_j = 0; enter the most negative Row 0 entry."""
    T = [[-c for c in C] + [F(0)] * 4 + [F(0)]]
    for i in range(4):
        T.append(A[i] + [F(1) if j == i else F(0) for j in range(4)] + [B[i]])
    basis = ["s1", "s2", "s3", "s4"]
    lines = ["Standard form: add slack s1..s4 (aluminium, cutting, drilling, milling) to each <= constraint.", ""]
    show(T, basis, "Initial tableau (basis = slacks, all x = 0, Z = 0)", lines)
    it = 0
    while min(T[0][:8]) < 0:
        it += 1
        e = T[0][:8].index(min(T[0][:8]))
        ratios = [(T[i][8] / T[i][e]) if T[i][e] > 0 else None for i in range(1, 5)]
        r, piv = min((v, i) for i, v in enumerate(ratios, start=1) if v is not None)
        pe = T[piv][e]
        lines.append(f"Iteration {it}: most negative Row 0 entry is {fmt(T[0][e])} -> {COLS[e]} enters.")
        lines.append("  Minimum-ratio test (RHS / pivot-column entry): "
                     + ", ".join(f"{b}: {fmt(v) if v is not None else '-'}" for b, v in zip(basis, ratios)))
        lines.append(f"  Smallest ratio {fmt(r)} -> {basis[piv - 1]} leaves; pivot element = {fmt(pe)}.")
        T[piv] = [v / pe for v in T[piv]]
        for i in range(5):
            if i != piv and T[i][e] != 0:
                f = T[i][e]
                T[i] = [T[i][k] - f * T[piv][k] for k in range(9)]
        basis[piv - 1] = COLS[e]
        show(T, basis, f"Tableau after iteration {it}", lines)
    lines.append("Row 0 has no negative entry -> STOP, the basic feasible solution is optimal.")
    return T, basis, lines


def sensitivity(T, basis):
    rows = []
    for j in range(4):
        name = COLS[j]
        if name not in basis:
            rows.append(["Variable", PRODUCTS[j], 0.0, float(T[0][j]), float(C[j]), float(T[0][j]), math.inf])
        else:
            r = basis.index(name) + 1
            inc, dec = [], []
            for k in range(8):
                if COLS[k] in basis:
                    continue
                a, d = T[r][k], T[0][k]
                if a > 0:
                    dec.append(d / a)
                elif a < 0:
                    inc.append(-d / a)
            rows.append(["Variable", PRODUCTS[j], float(T[r][8]), 0.0, float(C[j]),
                         float(min(inc)) if inc else math.inf, float(min(dec)) if dec else math.inf])
    for i in range(4):
        col, s = 4 + i, COLS[4 + i]
        if s in basis:
            slack = T[basis.index(s) + 1][8]
            rows.append(["Constraint", RESOURCES[i], float(B[i] - slack), 0.0, float(B[i]), math.inf, float(slack)])
        else:
            inc, dec = [], []
            for r in range(1, 5):
                a, v = T[r][col], T[r][8]
                if a > 0:
                    dec.append(v / a)
                elif a < 0:
                    inc.append(-v / a)
            rows.append(["Constraint", RESOURCES[i], float(B[i]), float(T[0][col]), float(B[i]),
                         float(min(inc)) if inc else math.inf, float(min(dec)) if dec else math.inf])
    return pd.DataFrame(rows, columns=["Type", "Name", "Final value", "Reduced cost / Shadow price",
                                       "Objective coeff. / RHS", "Allowable increase", "Allowable decrease"])


def lp_node(bounds):
    s = pywraplp.Solver.CreateSolver("GLOP")
    x = [s.NumVar(lo, s.infinity() if hi is None else hi, f"x{j+1}") for j, (lo, hi) in enumerate(bounds)]
    for i in range(4):
        s.Add(sum(float(A[i][j]) * x[j] for j in range(4)) <= float(B[i]))
    s.Maximize(sum(float(C[j]) * x[j] for j in range(4)))
    if s.Solve() != pywraplp.Solver.OPTIMAL:
        return None, None
    return [v.solution_value() for v in x], s.Objective().Value()


def branch_and_bound():
    """Depth-first branch-and-bound; branch on the variable with the largest fractional part,
    'down' branch (x <= floor) first; prune by infeasibility, by bound, or when the LP answer is whole."""
    rows, best = [], {"z": -math.inf, "x": None}

    def node(bounds, label, parent):
        nid = len(rows) + 1
        x, z = lp_node(bounds)
        if x is None:
            rows.append([nid, parent, label, "infeasible", None, "Pruned: no feasible LP solution"])
            return
        lp = " / ".join(f"{v:.4f}".rstrip("0").rstrip(".") for v in x)
        frac = [(j, x[j] - math.floor(x[j])) for j in range(4) if abs(x[j] - round(x[j])) > 1e-6]
        if z <= best["z"] + 1e-6:
            rows.append([nid, parent, label, lp, round(z, 2), f"Pruned: bound {z:,.2f} <= incumbent {best['z']:,.0f}"])
            return
        if not frac:
            best.update(z=z, x=[int(round(v)) for v in x])
            rows.append([nid, parent, label, lp, round(z, 2), "Whole numbers: new incumbent"])
            return
        j = max(frac, key=lambda t: t[1])[0]
        rows.append([nid, parent, label, lp, round(z, 2), f"Branch on x{j+1} = {x[j]:.4f}"])
        lo, hi = bounds[j]
        down, up = list(bounds), list(bounds)
        down[j], up[j] = (lo, math.floor(x[j])), (math.ceil(x[j]), hi)
        node(down, f"x{j+1} <= {math.floor(x[j])}", nid)
        node(up, f"x{j+1} >= {math.ceil(x[j])}", nid)

    node([(0, None)] * 4, "Root: LP relaxation", "-")
    df = pd.DataFrame(rows, columns=["Node", "Parent", "Added constraint", "LP solution x1/x2/x3/x4",
                                     "LP bound Z", "Decision"])
    return df, best


def main():
    T, basis, lines = simplex()
    values = {b: T[i + 1][8] for i, b in enumerate(basis)}
    lines.append("Reading the final tableau:")
    lines.append("  " + ", ".join(f"{c} = {fmt(values.get(c, F(0)))}" for c in COLS) + f", Z = {fmt(T[0][8])}")
    lines.append("  Shadow prices = Row 0 entries under the slack columns: "
                 + ", ".join(f"{r}: {fmt(T[0][4 + i])}" for i, r in enumerate(RESOURCES)))
    lines.append("  Reduced costs = Row 0 entries under non-basic x columns: x1: "
                 f"{fmt(T[0][0])}, x4: {fmt(T[0][3])}")
    y = [T[0][4 + i] for i in range(4)]
    w = sum(B[i] * y[i] for i in range(4))
    lines.append("")
    lines.append("Dual LP: minimize W = 30 y1 + 28 y2 + 7 y3 + 21 y4 subject to A^T y >= c, y >= 0.")
    lines.append(f"  Dual solution y = ({', '.join(fmt(v) for v in y)}); W = {fmt(w)} = Z = {fmt(T[0][8])} "
                 "(strong duality).")
    for j in range(4):
        lhs = sum(A[i][j] * y[i] for i in range(4))
        lines.append(f"  {PRODUCTS[j]}: sum a_ij y_i = {fmt(lhs)} >= {fmt(C[j])}, surplus {fmt(lhs - C[j])}")
    text = "\n".join(lines)
    print(text)
    (OUT / "hand_simplex.txt").write_text(text, encoding="utf-8")

    sens = sensitivity(T, basis)
    print("\nSensitivity report (Excel Solver style):")
    print(sens.to_string(index=False))
    sens.to_csv(OUT / "hand_sensitivity.csv", index=False)

    bb, best = branch_and_bound()
    print("\nBranch-and-bound by hand:")
    print(bb.to_string(index=False))
    print(f"Best integer plan: {best['x']}, Z = {best['z']:,.2f}")
    bb.to_csv(OUT / "hand_branch_and_bound.csv", index=False)

    try:
        import numpy as np
        from scipy.optimize import Bounds, LinearConstraint, linprog, milp
        c = -np.array([float(v) for v in C])
        a = np.array([[float(v) for v in row] for row in A])
        b = np.array([float(v) for v in B])
        r = linprog(c, A_ub=a, b_ub=b, bounds=[(0, None)] * 4, method="highs")
        m = milp(c=c, constraints=LinearConstraint(a, -np.inf, b), integrality=np.ones(4), bounds=Bounds(0, np.inf))
        print(f"\nSciPy linprog (HiGHS): x = {np.round(r.x, 4)}, Z = {-r.fun:,.2f}, "
              f"duals = {np.round(-r.ineqlin.marginals, 2)}")
        print(f"SciPy milp (HiGHS):    x = {np.round(m.x).astype(int)}, Z = {-m.fun:,.2f}")
    except ImportError:
        print("\nSciPy not installed: skipping the optional SciPy cross-check.")


if __name__ == "__main__":
    main()
