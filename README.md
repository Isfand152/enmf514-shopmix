# ShopMix Optimizer: daily product-mix planning (ENMF 514 Term Project, Fall 2026, Group 3)

Group 3: Abdul Moheez (UCID 30180605), Isfandyar Ahmad (UCID 30196012), Paco Huang (UCID 30120271). Instructor: Prof. Nsuhoridem Jackson, University of Calgary.

ShopMix tells a fabrication shop how many units of each product to make in a planning period to earn the
most profit, without using more machine hours or material than are available, while meeting minimum orders
and staying within market limits.

* **Model:** integer linear program (ILP), solved with Google OR-Tools and the CBC branch-and-cut solver.
  Switching "Whole units only" off solves the continuous LP with GLOP (simplex) and shows shadow prices.
* **Interface:** Streamlit web app.
* **Case study:** NAYO Aluminium, a window and door fabricator in Enugu, Nigeria. All base data come from
  Nwobodo-Anyadiegwu, E. N. (2023), *Linear and Integer Programming for Production Optimisation in an
  Aluminum Company*, Proc. IEOM Int. Conf. on Smart Mobility and Vehicle Electrification, Detroit,
  DOI 10.46254/EV01.20230058 (Tables 1-4).
* **Hosted demo:** https://enmf514-group3-shopmix.streamlit.app (no installation needed)
* **Source code:** https://github.com/Isfand152/enmf514-shopmix

## Files

| File / folder | Purpose |
|---|---|
| `ShopMix_App.py` | Streamlit app (**entry point**). Imports the model from `ShopMix_Core.py` |
| `ShopMix_Core.py` | Input checks, optimization model, independent check, solver-free listing of every plan, sensitivity sweeps, two rule-of-thumb baselines, Excel input/output, terminal program |
| `reproduce_results.py` | Re-creates every case-study number in the report and writes `results/*.csv` |
| `hand_calculations.py` | Worked calculations with the course methods: simplex tableaux, sensitivity report, dual, branch-and-bound by hand, SciPy cross-check (report Appendix A) |
| `data/nayo_aluminium_case.xlsx` | Case-study base data (published) |
| `data/check_sidneyville_desks.xlsx`, `data/check_dakota_furniture.xlsx` | Lecture problems with known answers, used to verify the model |
| `data/scenarios/S1...S5_*.xlsx` | The five case-study scenarios |
| `data/scenarios/T1_*.xlsx`, `T2_*.xlsx` | Test files: an infeasible order and an invalid file |
| `results/*.csv` | Numeric records of every reported number (case study, solver-free check, sensitivity, profit ranges, scaling) |
| `data/examples/metal_shop_dec1_demo_illustrative.xlsx` | Hypothetical metal-shop data used in the Dec 1 presentation demo (not the case study) |
| `tests/test_model.py` | 14 automated checks (published answers, hand simplex and branch-and-bound, solver-free check of every plan, sensitivity, baselines, scenarios, infeasible, invalid, recovery) |
| `requirements.txt` | Python packages with tested versions |

## Environment requirements

* Python 3.11, 3.12 or 3.13 (tested on 3.13). OR-Tools does not support every new Python release immediately.
* Windows, macOS or Linux. No separate solver install: CBC and GLOP ship inside the `ortools` package.
* A web browser.

## Install (once)

Open Command Prompt / Anaconda Prompt (Windows) or Terminal (Mac) **in this folder**, then:

```
python -m pip install -r requirements.txt
```

Optional check:

```
python -c "import ortools, streamlit, pandas, openpyxl; print('Installation successful')"
```

With Anaconda you can first make a clean environment: `conda create -n shopmix python=3.13 -y` then
`conda activate shopmix`, then run the pip command above.

## Launch

```
python -m streamlit run ShopMix_App.py
```

The browser opens at http://localhost:8501. Keep the terminal open while using the app; press Ctrl+C there to stop it.

Terminal version (same model, no browser): `python ShopMix_Core.py` or `python ShopMix_Core.py path/to/file.xlsx`.

## Operating the app

1. **Products** table: profit per unit, amount of each resource one unit uses, min units and max units per period.
   Leave *Max units* empty (shown as None) for no market limit. Add a product with the + row at the bottom.
2. **Resources** table: edit the amount available per period (machine hours, m² of material, ...).
   To add a resource, add a row (name, unit, amount), press **Update product table**, then fill in how much of
   it each product uses. Removing a row and pressing the button removes its column.
3. Sidebar: choose "Whole units only" (ILP, CBC) or off (LP, GLOP, with shadow prices); set the time limit;
   pick the bottleneck used by rule of thumb 2.
4. Press **Run optimization**. The status box shows the run in progress and when it finishes.
5. Read the solver status, profit, gain over the two rules of thumb, bottleneck, plan, resource use, the
   comparison table and the independent check. Download the results as CSV.
6. Change any number and run again for a what-if. If inputs change after a run, the app warns that the
   results shown are for the old inputs. **Run history** lists every run of the session (downloadable).
7. **Independent check** panel: "Check every possible plan" lists every whole-number plan without any solver
   and confirms the optimum (small cases, up to 5 million plans).
8. **5. Sensitivity analysis**: choose a resource amount or a product profit, a range (From, To) and Steps,
   press **Run sensitivity analysis**. The app re-solves at every value and charts profit and the plan.

Other data: sidebar **Built-in data set** + **Load / reset this data set**, or upload a workbook (below).
"Download current data as Excel" gives a ready-made template.

## Input file format (.xlsx)

| Sheet | Column | Content |
|---|---|---|
| `Products` | `Product` | Unique product name (required) |
| `Products` | `Profit per unit` | Selling price minus production cost (may be negative) |
| `Products` | `<Resource> per unit` | One column per resource, named exactly as in `Resources`, e.g. `Drilling per unit` (>= 0) |
| `Products` | `Min units` | Units that must be made (>= 0; blank = 0) |
| `Products` | `Max units` | Most units the market takes (>= min; blank = no limit) |
| `Resources` | `Resource` | Unique resource name, e.g. `Drilling` |
| `Resources` | `Unit` | Shown in the app, e.g. `h` or `m²` (optional) |
| `Resources` | `Available` | Amount available in the period (>= 0) |
| `Settings` (optional) | `Setting`, `Value` | `Case name`, `Currency` (e.g. ₦ or $), `Period` (e.g. day), `Source` |

## Solver configuration

OR-Tools `pywraplp` defaults: relative MIP gap 1e-4, primal/dual tolerance 1e-7, presolve on.
Time limit 30 s by default (1-300 s in the sidebar). Status OPTIMAL = proven best within the gap;
FEASIBLE = valid plan, time limit reached before the proof (shown with the best bound).

## Error handling

* Invalid data (empty or duplicate names, text in number cells, negative values, min above max, missing
  columns, fractional min/max in integer mode): clear message, no plan shown.
* Bad upload: "File not loaded: ...", previous data kept.
* Impossible orders (e.g. Casement min units 11): status INFEASIBLE and the resource that cannot cover the
  minimums (Drilling needs 7.7 h, 7 h available).
* Time limit: plan marked "not proven optimal" with the best bound, or no plan.

## Reproduce the reported cases

In the app: load the file in the sidebar (upload it from `data/` or `data/scenarios/`), press Run.
All at once: `python reproduce_results.py` (about 1-2 minutes; writes `results/case_study_results.csv`, `exhaustive_check.csv`,
`sensitivity_aluminium.csv`, `sensitivity_drilling.csv`, `profit_ranges.csv`). Add `--scaling` for the timing study (about 1 more minute).
Hand calculations (report Appendix A): `python hand_calculations.py` (writes `results/hand_*.txt/csv`).
Tests: `python -m unittest discover -s tests -v`.

| Case | File | Expected integer plan (sliding / casement / projected / door) | Profit (₦/day) |
|---|---|---|---|
| Base | `nayo_aluminium_case.xlsx` | 0 / 2 / 28 / 0 (LP: ₦120,486.54; shadow prices aluminium 3,832.69, drilling 786.54) | 119,720 |
| Rule 1 / Rule 2 on base | same | 0 / 10 / 0 / 0 and 0 / 0 / 30 / 0 | 40,000 / 119,700 |
| S1 second drilling machine | `S1_second_drilling_machine.xlsx` | 0 / 15 / 16 / 0 | 123,840 |
| S2 aluminium 40 m²/day | `S2_more_aluminium.xlsx` | 0 / 0 / 35 / 0 | 139,650 |
| S3 market limits 2-10 | `S3_market_limits.xlsx` | 2 / 3 / 10 / 3 | 64,250 |
| S4 aluminium cost +10% | `S4_aluminium_cost_plus_10pct.xlsx` | 0 / 0 / 30 / 0 | 78,420 |
| S5 = S1 + S3 | `S5_market_limits_and_second_drill.xlsx` | 2 / 10 / 10 / 3 | 92,250 |
| T1 infeasible | `T1_infeasible_order.xlsx` | INFEASIBLE (Drilling 7.7 h needed, 7 h available) | - |
| T2 invalid | `T2_invalid_min_above_max.xlsx` | file rejected (min above max) | - |
| Sidneyville check | `check_sidneyville_desks.xlsx` | 12 rolltop / 4 regular | $1,740 |
| Dakota check | `check_dakota_furniture.xlsx` | 2 desks / 0 tables / 8 chairs | $280 |
| Dec 1 demo (illustrative) | `examples/metal_shop_dec1_demo_illustrative.xlsx` | 50 brackets / 100 shelves / 10 carts | $5,000/week |

Solver-free check (base case): 56,265 plans listed, 3,580 fit, best ₦119,720 at 0 / 2 / 28 / 0 (same as CBC).
Sensitivity (base case): aluminium worth about ₦4,000 per m² up to 35 m²/day, nothing beyond; drilling 7 to 11 h adds ₦20/h in whole units.

Solve times depend on the computer; plans and profits do not.

## Known limitations

* One planning period; no set-up times, labour constraint or inventory between periods.
* Identical machines are pooled (e.g. 4 cutting machines x 7 h = 28 h).
* Renaming a resource in the app clears its per-unit values (re-enter them). Sensitivity analysis changes one input at a time.
* Base data are May 2023 prices from one published study; S3/S5 market limits and S4 price change are assumptions.
* Very large catalogues (about 200 products and more) may reach the time limit; the app then reports FEASIBLE.
* The hosted demo is single-user and keeps no data between sessions.

## Versions used for the report

Python 3.13, OR-Tools 9.15.6755, Streamlit 1.67.0, pandas 2.3.3, openpyxl 3.1.5, Altair 6.3.0, numpy 2.5.3.

## Acknowledgements

Google OR-Tools (Apache 2.0), COIN-OR CBC (EPL), Streamlit (Apache 2.0), pandas, openpyxl, Altair.
Case-study data: Nwobodo-Anyadiegwu (2023), cited above. Check problems: ENMF 514 Week 6 lecture notes.
