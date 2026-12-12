"""
ShopMix Optimizer: Streamlit web app for product-mix production planning.
ENMF 514 Term Project, Fall 2026 (Group 3).

Launch from this folder:   python -m streamlit run ShopMix_App.py

The app only gathers inputs and shows results. The optimization model itself lives in
ShopMix_Core.py and is imported here, so the app and the terminal program cannot drift apart.
"""

from __future__ import annotations

import hashlib
import io
from datetime import datetime

import altair as alt
import pandas as pd
import streamlit as st

from ShopMix_Core import (AVAIL_COL, BASE_PRODUCTS, BASE_RESOURCES, BASE_SETTINGS, DATA_DIR,
                          DEFAULT_TIME_LIMIT_S, MAX_COL, MIN_COL, PRODUCT_COL, PROFIT_COL, RESOURCE_COL,
                          UNIT_COL, baseline_rule, default_bottleneck_guess, enumerate_all_plans, read_workbook,
                          sensitivity_sweep, solve_product_mix, use_col, validate_inputs, write_workbook)

st.set_page_config(page_title="ShopMix Optimizer", page_icon="🏭", layout="wide")

DATASETS = {
    "NAYO Aluminium – case study (Enugu, 2023)": None,     # built-in base case
    "Sidneyville desks – lecture check problem": DATA_DIR / "check_sidneyville_desks.xlsx",
    "Dakota Furniture – lecture check problem": DATA_DIR / "check_dakota_furniture.xlsx",
}

# --------------------------------------------------------------------------
# Session state: the input tables, the editor version, and the last run
# --------------------------------------------------------------------------
ss = st.session_state
if "products_src" not in ss:
    ss.products_src = BASE_PRODUCTS.copy()
    ss.resources_src = BASE_RESOURCES.copy()
    ss.settings = dict(BASE_SETTINGS)
    ss.editor_version = 0
    ss.run_count = 0
    ss.last_run = None          # dict describing the most recent run (success or failure)
    ss.last_good = None         # most recent successful run, used for "change vs previous run"
    ss.loaded_file = None
    ss.history = []             # one row per run, for the run-history table
    ss.sweep = None             # last sensitivity analysis


def load_tables(products: pd.DataFrame, resources: pd.DataFrame, settings: dict) -> None:
    ss.products_src = products.copy()
    ss.resources_src = resources.copy()
    ss.settings = dict(settings)
    ss.editor_version += 1      # a new widget key gives the editors fresh contents
    ss.last_run = None
    ss.last_good = None
    ss.sweep = None


def signature(products: pd.DataFrame, resources: pd.DataFrame, integer: bool, rule: str) -> str:
    text = products.to_csv(index=False) + resources.to_csv(index=False) + str(integer) + rule
    return hashlib.md5(text.encode()).hexdigest()


CUR = ss.settings.get("Currency", "")
PER = ss.settings.get("Period", "period")


def money(v: float) -> str:
    return f"{'-' if v < 0 else ''}{CUR}{abs(v):,.2f}"


# --------------------------------------------------------------------------
# Sidebar: guidance, data, model settings
# --------------------------------------------------------------------------
with st.sidebar:
    st.header("How to use")
    st.markdown(
        "1. Check or edit the **products** table (profit, resource use, min and max units).\n"
        "2. Check or edit the **resources available** (machine hours, material).\n"
        "3. Press **Run optimization**.\n"
        "4. Read the plan, the profit and which resource is the bottleneck.\n"
        "5. Change a number and run again to test a what-if."
    )

    st.subheader("Data")
    choice = st.selectbox("Built-in data set", list(DATASETS), index=0,
                          help="The case study is the default. The two lecture problems have known answers "
                               "and are used to check the model.")
    if st.button("Load / reset this data set", width="stretch"):
        path = DATASETS[choice]
        if path is None:
            load_tables(BASE_PRODUCTS, BASE_RESOURCES, BASE_SETTINGS)
        else:
            p_, r_, s_ = read_workbook(path)
            load_tables(p_, r_, s_)
        st.rerun()

    buf = io.BytesIO()
    write_workbook(buf, ss.products_src, ss.resources_src, ss.settings)
    st.download_button("Download current data as Excel", buf.getvalue(), file_name="ShopMix_input.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                       width="stretch",
                       help="Use this file as a template: edit it in Excel and upload it below.")
    uploaded = st.file_uploader("Upload your own data (.xlsx with sheets 'Products' and 'Resources')",
                                type=["xlsx"])
    if uploaded is not None and ss.loaded_file != uploaded.file_id:
        ss.loaded_file = uploaded.file_id
        try:
            up_p, up_r, up_s = read_workbook(uploaded)
            validate_inputs(up_p, up_r, integer=False)
            if up_s.get("Case name") in ("", "Uploaded data"):
                up_s["Case name"] = uploaded.name
            load_tables(up_p, up_r, up_s)
            st.rerun()
        except ValueError as exc:
            st.error(f"File not loaded: {exc}")

    st.divider()
    st.subheader("Model settings")
    integer = st.toggle("Whole units only (integer model)", value=True,
                        help="On: integer linear program solved with CBC (branch-and-cut). "
                             "Off: linear program solved with GLOP (simplex); allows fractional units "
                             "and also reports shadow prices.")
    time_limit = st.number_input("Solver time limit (seconds)", min_value=1, max_value=300,
                                 value=DEFAULT_TIME_LIMIT_S, step=1)
    res_names = ss.resources_src[RESOURCE_COL].astype(str).tolist()
    guess = default_bottleneck_guess(ss.resources_src)
    rule_res = st.selectbox("Bottleneck used by rule of thumb 2", res_names,
                            index=res_names.index(guess) if guess in res_names else 0,
                            key=f"rule_{ss.editor_version}",
                            help="Rule 2 ranks products by profit per unit of this resource. Default: the "
                                 "machine with the fewest hours, the one a planner would call the bottleneck.")

    if ss.settings.get("Case name", "").startswith("NAYO"):
        with st.expander("What-if ideas (case study)"):
            st.markdown(
                "- Second drilling machine: Drilling **7 → 14 h**\n"
                "- More aluminium delivered: Aluminium sheet **30 → 40 m²**\n"
                "- Market limits: every product **Min units 2, Max units 10**\n"
                "- Aluminium 10% dearer: profits **−423 / 797 / 2614 / 807**\n"
                "- Impossible order: Casement **Min units 11**"
            )

# --------------------------------------------------------------------------
# Main page: inputs
# --------------------------------------------------------------------------
st.title("ShopMix Optimizer")
st.caption("Production planning for a fabrication shop: how many of each product to make to earn the most "
           "profit within machine hours, material supply, minimum units and market limits. "
           "ENMF 514 Term Project, Group 3.")
st.markdown(f"**Data set:** {ss.settings.get('Case name', '')}  \n"
            f"**Planning period:** one {PER} · **Currency:** {CUR or '-'}"
            + (f"  \n**Source:** {ss.settings['Source']}" if ss.settings.get("Source") else ""))

st.subheader("1. Products")
st.caption("One row per product. Add a row with the + at the bottom of the table. "
           "**Max units** left empty (shown as None) means no market limit. Hover over a heading for its meaning.")
unit_of = dict(zip(ss.resources_src[RESOURCE_COL].astype(str), ss.resources_src[UNIT_COL].fillna("").astype(str)))
prod_config = {
    PRODUCT_COL: st.column_config.TextColumn("Product", required=True, help="Unique product name", width="medium"),
    PROFIT_COL: st.column_config.NumberColumn(f"Profit {CUR}/unit", format="%.2f", required=True, width="small",
                                              help=f"Profit per unit ({CUR}/unit): selling price minus "
                                                   "production cost"),
    MIN_COL: st.column_config.NumberColumn(f"Min units/{PER}", min_value=0, format="%g", width="small",
                                           help=f"Units that must be made this {PER} (orders already "
                                                "promised). 0 if none."),
    MAX_COL: st.column_config.NumberColumn(f"Max units/{PER}", min_value=0, format="%g", width="small",
                                           help=f"Most units the market will take this {PER}. "
                                                "Empty = no limit."),
}
for name in res_names:
    u = unit_of.get(name, "")
    prod_config[use_col(name)] = st.column_config.NumberColumn(
        f"{name} {u}/unit", min_value=0.0, format="%.2f", required=True, width="small",
        help=f"{name} used by one unit ({u}/unit)")
products_in = st.data_editor(ss.products_src, key=f"products_{ss.editor_version}", num_rows="dynamic",
                             column_config=prod_config, width="stretch", hide_index=True)

st.subheader(f"2. Resources available per {PER}")
st.caption("Machine hours and material supply. Edit the amounts here. To add a resource, use the + row and then "
           "press **Update product table**, which adds a column for it in the products table.")
resources_in = st.data_editor(
    ss.resources_src, key=f"resources_{ss.editor_version}", num_rows="dynamic", hide_index=True, width="content",
    column_config={
        RESOURCE_COL: st.column_config.TextColumn("Resource", required=True,
                                                  help="Unique name, e.g. Drilling or Aluminium sheet"),
        UNIT_COL: st.column_config.TextColumn("Unit", help="Unit of the amount, e.g. h or m²"),
        AVAIL_COL: st.column_config.NumberColumn(f"Available per {PER}", min_value=0.0, format="%g",
                                                 required=True,
                                                 help=f"Amount of this resource available in one {PER}"),
    })

new_names = [str(n).strip() for n in resources_in[RESOURCE_COL].dropna() if str(n).strip()]
if new_names != res_names:
    added = [n for n in new_names if n not in res_names]
    removed = [n for n in res_names if n not in new_names]
    st.info("The resource list has changed"
            + (f" (added: {', '.join(added)})" if added else "")
            + (f" (removed: {', '.join(removed)})" if removed else "")
            + ". Press **Update product table** so every product has a column for each resource.")
    if st.button("Update product table"):
        prods = products_in.copy()
        for n in removed:
            prods = prods.drop(columns=[use_col(n)], errors="ignore")
        for n in added:
            prods[use_col(n)] = 0.0
        order = [PRODUCT_COL, PROFIT_COL] + [use_col(n) for n in new_names] + [MIN_COL, MAX_COL]
        prods = prods[[c for c in order if c in prods.columns]]
        load_tables(prods, resources_in.dropna(subset=[RESOURCE_COL]).reset_index(drop=True), ss.settings)
        st.rerun()

current_sig = signature(products_in, resources_in, integer, rule_res)

# --------------------------------------------------------------------------
# Run the optimization
# --------------------------------------------------------------------------
st.subheader("3. Run")
if st.button("Run optimization", type="primary"):
    ss.run_count += 1
    run = {"id": ss.run_count, "time": datetime.now().strftime("%H:%M:%S"), "sig": current_sig}
    with st.status(f"Run #{ss.run_count}: optimizing…", expanded=False) as box:
        try:
            box.write("Checking inputs…")
            validate_inputs(products_in, resources_in, integer)
            box.write("Building the model and calling the solver…")
            res = solve_product_mix(products_in, resources_in, integer=integer, time_limit_s=int(time_limit))
            run["result"] = res
            if res["ok"]:
                box.write("Running the two rules of thumb for comparison…")
                run["baselines"] = [baseline_rule(products_in, resources_in, None),
                                    baseline_rule(products_in, resources_in, rule_res)]
                box.update(label=f"Run #{ss.run_count} finished: {res['status']}", state="complete")
            else:
                box.update(label=f"Run #{ss.run_count} finished without a plan: {res['status']}", state="error")
        except (ValueError, RuntimeError) as exc:
            run["error"] = str(exc)
            box.update(label=f"Run #{ss.run_count} stopped: invalid input", state="error")
    if "result" in run and run["result"]["ok"]:
        run["previous"] = ss.last_good
        ss.last_good = run
    ss.last_run = run
    r_ = run.get("result")
    ss.history.append({
        "Run": run["id"], "Time": run["time"], "Data set": ss.settings.get("Case name", ""),
        "Model": ("ILP (CBC)" if integer else "LP (GLOP)"),
        "Status": r_["status"] if r_ else "INVALID INPUT",
        f"Profit ({CUR}/{PER})": r_["objective"] if r_ and r_["ok"] else None,
        "Plan (units)": " / ".join(f"{u:g}" for u in r_["plan"]["Units"]) if r_ and r_["ok"] else "-",
        "Bottleneck": (", ".join(r_["resource_use"].loc[r_["resource_use"]["Bottleneck?"] != "No", "Resource"])
                       if r_ and r_["ok"] else "-"),
    })

# --------------------------------------------------------------------------
# Results
# --------------------------------------------------------------------------
st.subheader("4. Results")


def show_results():
    run = ss.last_run
    if run is None:
        st.info("No results yet. Check the inputs above and press **Run optimization**.")
        return

    st.markdown(f"**Showing run #{run['id']}**, finished at {run['time']}.")
    if run["sig"] != current_sig:
        st.warning("The inputs have changed since this run, so these results are for the OLD inputs. "
                   "Press **Run optimization** to update them.")

    if "error" in run:
        st.error(f"**Invalid input. No plan was calculated.** {run['error']}  \n"
                 "Correct that value and run again.")
        return

    res = run["result"]
    if not res["ok"]:
        st.error(f"**Solver status: {res['status']}.** {res['message']}  \n"
                 "No plan is shown because no valid plan exists for these inputs. "
                 "Lower a minimum or add resources, then run again.")
        return

    if res["optimal"]:
        st.success(f"**Solver status: OPTIMAL.** This is the proven best plan for these inputs "
                   f"({res['model_type']}, solver {res['solver']}).")
    else:
        st.warning(f"**Solver status: {res['status']}.** The plan below is valid but the solver could not prove "
                   f"it is the best one before stopping. Best possible profit bound: {money(res['best_bound'])}.")

    bases = [b for b in run.get("baselines", []) if b.get("ok")]
    prev = run.get("previous")
    ru = res["resource_use"]
    bottlenecks = ru.loc[ru["Bottleneck?"].str.startswith("Yes"), "Resource"].tolist()
    nearly = ru.loc[ru["Bottleneck?"].str.startswith("Nearly"), "Resource"].tolist()

    c1, c2, c3, c4 = st.columns([1.3, 1.1, 1.1, 0.8])
    c1.metric(f"Profit per {PER} (optimized)", money(res["objective"]),
              delta=(f"{res['objective'] - prev['result']['objective']:+,.2f} vs run #{prev['id']}" if prev else None))
    for col, k in ((c2, 0), (c3, 1)):
        b = run.get("baselines", [{}, {}])[k]
        if b.get("ok"):
            gain = res["objective"] - b["objective"]
            pct = 100 * gain / b["objective"] if b["objective"] > 0 else 0.0
            col.metric(f"Gain vs rule {k + 1}", money(gain), delta=f"{pct:+.1f}%" if b["objective"] > 0 else None,
                       delta_color="off", help=f"Rule {k + 1}: {b['label']}")
        else:
            col.metric(f"Gain vs rule {k + 1}", "n/a", help=b.get("message"))
    c4.metric("Solve time", f"{res['solve_time_s'] * 1000:.1f} ms")
    st.markdown("**Bottleneck (fully used):** " + (", ".join(bottlenecks) if bottlenecks else "none")
                + ("  ·  **Nearly full (no room for one more unit):** " + ", ".join(nearly) if nearly else ""))

    left, right = st.columns([1.2, 1])
    with left:
        st.markdown("**Optimized production plan**")
        st.dataframe(res["plan"], hide_index=True, width="stretch", column_config={
            "Units": st.column_config.NumberColumn(f"Units/{PER}", format="%g"),
            "Profit per unit": st.column_config.NumberColumn(f"{CUR}/unit", format="localized"),
            "Profit": st.column_config.NumberColumn(f"Profit {CUR}/{PER}", format="localized"),
        })
    with right:
        st.markdown("**Share of each resource used (%)**")
        chart_df = ru[["Resource", "Utilization (%)", "Used", "Available", "Unit"]].copy()
        bars = alt.Chart(chart_df).mark_bar(color="#C8102E").encode(
            x=alt.X("Resource:N", title=None, axis=alt.Axis(labelAngle=0)),
            y=alt.Y("Utilization (%):Q", scale=alt.Scale(domain=[0, 105]), title="Used (% of available)"),
            tooltip=["Resource", "Used", "Available", "Unit", "Utilization (%)"],
        )
        full = alt.Chart(pd.DataFrame({"y": [100]})).mark_rule(color="#6F6F6F", strokeDash=[5, 4]).encode(y="y:Q")
        st.altair_chart((bars + full).properties(height=230), width="stretch")
        st.caption("Dashed line = 100% (fully used). Units differ (hours, m²), so use is shown as a percentage.")

    st.markdown("**Resource use**")
    st.dataframe(ru, hide_index=True, width="stretch", column_config={
        "Used": st.column_config.NumberColumn("Used", format="%.2f"),
        "Spare": st.column_config.NumberColumn("Spare", format="%.2f"),
        "Available": st.column_config.NumberColumn("Available", format="%g"),
        "Shadow price (per extra unit)": st.column_config.NumberColumn(f"Shadow price ({CUR} per extra unit)",
                                                                      format="localized"),
    })
    if not integer:
        st.caption(f"Shadow price = extra profit per {PER} from one more unit of that resource (one more hour "
                   "or one more m²), valid while the change stays small. LP model only.")

    st.markdown("**Comparison with two rules of thumb a planner could use by hand**")
    if bases:
        comp = pd.DataFrame({"Product": res["plan"]["Product"], "Optimized": res["plan"]["Units"]})
        for k, b in enumerate(bases, start=1):
            comp[f"Rule {k}"] = b["units"]
        tot = {"Product": f"Profit per {PER}", "Optimized": res["objective"]}
        for k, b in enumerate(bases, start=1):
            tot[f"Rule {k}"] = b["objective"]
        comp = pd.concat([comp.astype({"Optimized": float}), pd.DataFrame([tot])], ignore_index=True)
        st.dataframe(comp, hide_index=True, width="stretch",
                     column_config={c: st.column_config.NumberColumn(c, format="localized") for c in comp.columns[1:]})
        st.caption(" · ".join(f"Rule {k}: {b['label']} (make the minimums, then add units in that order until a "
                              "resource or market limit stops it)" if k == 1 else f"Rule {k}: {b['label']}"
                              for k, b in enumerate(bases, start=1)))
    else:
        st.caption("The rules of thumb could not make a plan for these inputs.")

    with st.expander("Independent check of this plan"):
        chk = res["check"]
        st.write(f"Profit recalculated by hand from the plan: {money(chk['recomputed_profit'])} "
                 f"({'matches' if chk['profit_matches'] else 'DOES NOT match'} the solver).")
        st.write("Every resource within its limit and every product within its min/max: "
                 + ("yes ✓" if chk["feasible"] else "NO: " + "; ".join(chk["issues"])))
        st.write(f"Model size: {res['variables']} variables, {res['constraints']} resource constraints. "
                 f"Simplex iterations: {res['iterations']}. Branch-and-bound nodes: {res['nodes']}.")
        if integer:
            st.markdown("**Second check without any solver:** list every whole-number plan, keep the ones that fit, "
                        "and find the most profitable (small cases only).")
            if st.button("Check every possible plan", key=f"enum_{run['id']}"):
                e = enumerate_all_plans(res["products"], res["resources"])
                if e is None:
                    st.info("Too many possible plans to list for this data (over 5 million). The solver's "
                            "OPTIMAL status and bound remain the evidence here.")
                else:
                    same = e["best_profit"] is not None and abs(e["best_profit"] - res["objective"]) < 1e-6
                    st.write(f"Plans checked: {e['plans_checked']:,}; plans that fit every limit: "
                             f"{e['feasible_plans']:,}; best profit found: "
                             f"{money(e['best_profit']) if e['best_profit'] is not None else 'none'} "
                             f"with plan(s) {', '.join(' / '.join(map(str, pl)) for pl in e['best_plans'][:5])} "
                             f"({e['time_s'] * 1000:.0f} ms).")
                    (st.success if same else st.error)(
                        "Same profit as the solver: the plan is confirmed optimal." if same else
                        "The listed best differs from the solver result. Please report this.")

    with st.expander("Model used"):
        st.latex(r"\max\; Z=\sum_i p_i\,x_i")
        st.latex(r"\sum_i a_{ri}\,x_i \le b_r \quad \text{for every resource } r")
        st.latex(r"L_i \le x_i \le U_i,\qquad x_i \in \mathbb{Z}_{\ge 0} \text{ (whole units)}")
        st.caption(f"x = units of each product per {PER}, p = profit per unit, a = resource used per unit, "
                   "b = resource available, L = minimum units, U = maximum units (no limit if empty).")

    csv = (res["plan"].to_csv(index=False) + "\n" + res["resource_use"].to_csv(index=False))
    st.download_button("Download results (CSV)", csv, file_name=f"ShopMix_results_run{run['id']}.csv",
                       mime="text/csv")


show_results()

if ss.history:
    with st.expander(f"Run history ({len(ss.history)} runs this session)"):
        hist = pd.DataFrame(ss.history)
        st.dataframe(hist, hide_index=True, width="stretch")
        st.download_button("Download run history (CSV)", hist.to_csv(index=False), file_name="ShopMix_run_history.csv",
                           mime="text/csv")

# --------------------------------------------------------------------------
# Sensitivity analysis
# --------------------------------------------------------------------------
st.subheader("5. Sensitivity analysis")
st.caption("Re-solve the model many times while one number changes, using the current tables and model "
           "setting. Shows how profit and the plan respond, and where the best plan switches.")
sc1, sc2, sc3, sc4, sc5 = st.columns([1.3, 1.5, 1, 1, 0.8])
kind_label = sc1.radio("Change", ["Amount of a resource", "Profit of a product"], key=f"sw_kind_{ss.editor_version}")
if kind_label == "Amount of a resource":
    names = resources_in[RESOURCE_COL].dropna().astype(str).tolist()
    target = sc2.selectbox("Resource", names, index=names.index(rule_res) if rule_res in names else 0,
                           key=f"sw_res_{ss.editor_version}")
    cur = pd.to_numeric(resources_in.loc[resources_in[RESOURCE_COL] == target, AVAIL_COL], errors="coerce")
    unit = str(resources_in.loc[resources_in[RESOURCE_COL] == target, UNIT_COL].fillna("").iloc[0]) if len(cur) else ""
else:
    names = products_in[PRODUCT_COL].dropna().astype(str).tolist()
    target = sc2.selectbox("Product", names, key=f"sw_prod_{ss.editor_version}")
    cur = pd.to_numeric(products_in.loc[products_in[PRODUCT_COL] == target, PROFIT_COL], errors="coerce")
    unit = f"{CUR}/unit"
base_val = float(cur.iloc[0]) if len(cur) and pd.notna(cur.iloc[0]) else 1.0
lo_default = 0.0 if kind_label == "Amount of a resource" else round(0.5 * base_val, 2)
hi_default = round(2 * base_val, 2) if kind_label == "Amount of a resource" else round(1.5 * base_val, 2)
v_from = sc3.number_input(f"From ({unit})", value=lo_default, key=f"sw_from_{kind_label}_{target}")
v_to = sc4.number_input(f"To ({unit})", value=hi_default, key=f"sw_to_{kind_label}_{target}")
steps = sc5.number_input("Steps", min_value=2, max_value=81, value=29, step=1, key="sw_steps")
if st.button("Run sensitivity analysis"):
    import numpy as np
    try:
        if v_to <= v_from:
            raise ValueError("'To' must be larger than 'From'.")
        if kind_label == "Amount of a resource" and v_from < 0:
            raise ValueError("A resource amount cannot be negative.")
        with st.spinner(f"Solving {int(steps)} models…"):
            df = sensitivity_sweep(products_in, resources_in,
                                   "resource" if kind_label == "Amount of a resource" else "profit", target,
                                   np.linspace(v_from, v_to, int(steps)), integer=integer,
                                   time_limit_s=int(time_limit))
        ss.sweep = {"df": df, "label": f"{target} ({unit})", "sig": current_sig, "base": base_val,
                    "model": "ILP" if integer else "LP"}
    except (ValueError, RuntimeError) as exc:
        ss.sweep = None
        st.error(f"**Sensitivity analysis not run.** {exc}")

sw = ss.sweep
if sw is not None:
    if sw["sig"] != current_sig:
        st.warning("The inputs have changed since this analysis; press **Run sensitivity analysis** again.")
    df = sw["df"].copy()
    ok = df[df["Profit"].notna()]
    n_bad = int(df["Profit"].isna().sum())
    st.markdown(f"**Profit as {sw['label']} changes** ({sw['model']}; current value {sw['base']:g}; "
                f"{int(df['Plan changed'].sum())} plan changes"
                + (f"; {n_bad} values with no feasible plan" if n_bad else "") + ")")
    line = alt.Chart(ok).mark_line(point=alt.OverlayMarkDef(color="#C8102E", size=30), color="#C8102E").encode(
        x=alt.X("Value:Q", title=sw["label"]),
        y=alt.Y("Profit:Q", title=f"Optimal profit ({CUR}/{PER})"),
        tooltip=["Value", "Profit", "Plan", "Limiting"])
    now = alt.Chart(pd.DataFrame({"x": [sw["base"]]})).mark_rule(color="#6F6F6F", strokeDash=[5, 4]).encode(x="x:Q")
    st.altair_chart((line + now).properties(height=300), width="stretch")
    st.caption("Dashed line = current value. Each point is a full re-solve; a change of slope usually means "
               "a different resource has become the limit.")
    show = df[["Value", "Status", "Profit", "Plan", "Limiting", "Plan changed"]]
    st.dataframe(show, hide_index=True, width="stretch", column_config={
        "Value": st.column_config.NumberColumn(sw["label"], format="%g"),
        "Profit": st.column_config.NumberColumn(f"Profit {CUR}/{PER}", format="localized"),
        "Plan": st.column_config.TextColumn("Plan (units, product order)"),
    })
    st.download_button("Download sensitivity results (CSV)", df.to_csv(index=False),
                       file_name="ShopMix_sensitivity.csv", mime="text/csv")
