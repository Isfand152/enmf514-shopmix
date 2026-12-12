"""Automated checks for ShopMix_Core. Run from the project folder:
    python -m unittest discover -s tests -v

Published answers used as independent checks:
  * NAYO Aluminium (Nwobodo-Anyadiegwu, 2023): LP Z = 120,486.5 at P2 = 1.9231, P3 = 28.2692;
    integer Z = 119,720 at 2 casement + 28 projected windows; shadow prices 3,832.69 (aluminium)
    and 786.54 (drilling).
  * Sidneyville desks (ENMF 514 Week 6, problem 1): 12 rolltop + 4 regular, Z = $1,740.
  * Dakota Furniture (ENMF 514 Week 6, problem 2; Winston, Operations Research): 2 desks + 8 chairs,
    Z = $280, shadow prices $10 (finishing) and $10 (carpentry).
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ShopMix_Core import (AVAIL_COL, BASE_PRODUCTS, BASE_RESOURCES, DATA_DIR, MAX_COL, MIN_COL,  # noqa: E402
                          PROFIT_COL, RESOURCE_COL, baseline_rule, enumerate_all_plans, read_workbook,
                          sensitivity_sweep, solve_product_mix, use_col)


def shadow(res, name):
    ru = res["resource_use"].set_index("Resource")
    return ru.loc[name, "Shadow price (per extra unit)"]


class TestPublishedAnswers(unittest.TestCase):
    def test_nayo_lp_matches_paper(self):
        r = solve_product_mix(BASE_PRODUCTS, BASE_RESOURCES, integer=False)
        self.assertEqual(r["status"], "OPTIMAL")
        self.assertAlmostEqual(r["objective"], 120486.5, delta=0.1)
        units = r["plan"]["Units"].tolist()
        self.assertAlmostEqual(units[1], 1.9231, places=3)
        self.assertAlmostEqual(units[2], 28.2692, places=3)
        self.assertAlmostEqual(shadow(r, "Aluminium sheet"), 3832.69, places=2)
        self.assertAlmostEqual(shadow(r, "Drilling"), 786.54, places=2)
        self.assertAlmostEqual(shadow(r, "Cutting"), 0.0, places=6)

    def test_nayo_integer_matches_paper(self):
        r = solve_product_mix(BASE_PRODUCTS, BASE_RESOURCES, integer=True)
        self.assertEqual(r["status"], "OPTIMAL")
        self.assertEqual(r["plan"]["Units"].tolist(), [0, 2, 28, 0])
        self.assertAlmostEqual(r["objective"], 119720.0)
        self.assertTrue(r["check"]["profit_matches"])
        self.assertTrue(r["check"]["feasible"])

    def test_workbook_gives_same_answer_as_built_in_data(self):
        p, res, settings = read_workbook(DATA_DIR / "nayo_aluminium_case.xlsx")
        self.assertEqual(settings["Currency"], "₦")
        self.assertAlmostEqual(solve_product_mix(p, res)["objective"], 119720.0)

    def test_sidneyville(self):
        p, res, _ = read_workbook(DATA_DIR / "check_sidneyville_desks.xlsx")
        for integer in (True, False):
            r = solve_product_mix(p, res, integer=integer)
            self.assertAlmostEqual(r["objective"], 1740.0, places=6)
            self.assertEqual([round(u) for u in r["plan"]["Units"]], [12, 4])

    def test_dakota(self):
        p, res, _ = read_workbook(DATA_DIR / "check_dakota_furniture.xlsx")
        r = solve_product_mix(p, res, integer=False)
        self.assertAlmostEqual(r["objective"], 280.0, places=6)
        self.assertEqual([round(u, 6) for u in r["plan"]["Units"]], [2, 0, 8])
        self.assertAlmostEqual(shadow(r, "Finishing"), 10.0, places=6)
        self.assertAlmostEqual(shadow(r, "Carpentry"), 10.0, places=6)


class TestBaselinesAndScenarios(unittest.TestCase):
    def test_baselines(self):
        b1 = baseline_rule(BASE_PRODUCTS, BASE_RESOURCES, None)
        b2 = baseline_rule(BASE_PRODUCTS, BASE_RESOURCES, "Drilling")
        self.assertEqual((b1["units"], b1["objective"]), ([0, 10, 0, 0], 40000.0))
        self.assertEqual((b2["units"], b2["objective"]), ([0, 0, 30, 0], 119700.0))

    def test_second_drilling_machine(self):
        r = BASE_RESOURCES.copy()
        r.loc[r[RESOURCE_COL] == "Drilling", AVAIL_COL] = 14.0
        res = solve_product_mix(BASE_PRODUCTS, r)
        self.assertEqual(res["plan"]["Units"].tolist(), [0, 15, 16, 0])
        self.assertAlmostEqual(res["objective"], 123840.0)

    def test_market_limits(self):
        p = BASE_PRODUCTS.copy()
        p[MIN_COL], p[MAX_COL] = 2, 10
        res = solve_product_mix(p, BASE_RESOURCES)
        self.assertEqual(res["plan"]["Units"].tolist(), [2, 3, 10, 3])
        self.assertAlmostEqual(res["objective"], 64250.0)


class TestIndependentChecks(unittest.TestCase):
    def test_every_plan_listed_agrees_with_solver(self):
        # Solver-free check: list every whole-number plan for the base case and all scenarios.
        files = [DATA_DIR / "nayo_aluminium_case.xlsx"] + sorted((DATA_DIR / "scenarios").glob("S*.xlsx"))
        for f in files:
            p, r, _ = read_workbook(f)
            e = enumerate_all_plans(p, r)
            res = solve_product_mix(p, r)
            self.assertAlmostEqual(e["best_profit"], res["objective"], msg=f.name)
            self.assertIn(res["plan"]["Units"].tolist(), e["best_plans"], msg=f.name)

    def test_hand_simplex_and_branch_and_bound(self):
        import hand_calculations as hc
        T, basis, _ = hc.simplex()
        self.assertAlmostEqual(float(T[0][8]), 120486.5385, places=3)
        self.assertEqual(sorted(basis), ["s2", "s4", "x2", "x3"])
        self.assertAlmostEqual(float(T[0][4]), 3832.6923, places=3)     # aluminium shadow price
        self.assertAlmostEqual(float(T[0][6]), 786.5385, places=3)      # drilling shadow price
        bb, best = hc.branch_and_bound()
        self.assertEqual(best["x"], [0, 2, 28, 0])
        self.assertEqual(len(bb), 9)

    def test_sensitivity_profit_never_falls_when_a_resource_grows(self):
        df = sensitivity_sweep(BASE_PRODUCTS, BASE_RESOURCES, "resource", "Drilling", range(0, 22))
        profits = df["Profit"].tolist()
        self.assertTrue(all(b >= a - 1e-9 for a, b in zip(profits, profits[1:])))
        self.assertAlmostEqual(df.loc[df["Value"] == 7, "Profit"].iloc[0], 119720.0)
        self.assertAlmostEqual(df.loc[df["Value"] == 14, "Profit"].iloc[0], 123840.0)


class TestErrorHandling(unittest.TestCase):
    def test_infeasible_minimum(self):
        p = BASE_PRODUCTS.copy()
        p.loc[1, MIN_COL] = 11          # 11 casements need 7.7 drilling hours, only 7 exist
        r = solve_product_mix(p, BASE_RESOURCES)
        self.assertEqual(r["status"], "INFEASIBLE")
        self.assertIn("Drilling", r["message"])

    def test_invalid_inputs(self):
        p = BASE_PRODUCTS.copy()
        p.loc[0, MIN_COL], p.loc[0, MAX_COL] = 5, 3          # min above max
        with self.assertRaises(ValueError):
            solve_product_mix(p, BASE_RESOURCES)
        r = BASE_RESOURCES.copy()
        r.loc[2, AVAIL_COL] = -5                               # negative availability
        with self.assertRaises(ValueError):
            solve_product_mix(BASE_PRODUCTS, r)
        with self.assertRaises(ValueError):                    # missing column
            solve_product_mix(BASE_PRODUCTS.drop(columns=[use_col("Drilling")]), BASE_RESOURCES)
        p = BASE_PRODUCTS.copy()
        p[PROFIT_COL] = p[PROFIT_COL].astype(object)
        p.loc[0, PROFIT_COL] = "abc"                           # text in a number column
        with self.assertRaises(ValueError):
            solve_product_mix(p, BASE_RESOURCES)
        p = BASE_PRODUCTS.copy()
        p.loc[0, MIN_COL] = 1.5                                # fractional min in integer mode
        with self.assertRaises(ValueError):
            solve_product_mix(p, BASE_RESOURCES, integer=True)

    def test_recovers_after_failed_run(self):
        p = BASE_PRODUCTS.copy()
        p.loc[1, MIN_COL] = 11
        self.assertFalse(solve_product_mix(p, BASE_RESOURCES)["ok"])
        self.assertAlmostEqual(solve_product_mix(BASE_PRODUCTS, BASE_RESOURCES)["objective"], 119720.0)


if __name__ == "__main__":
    unittest.main()
