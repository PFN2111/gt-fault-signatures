"""Gas turbine fault signature demo - Streamlit interface. Local only."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from gtdiag import config as C
from gtdiag import llm
from gtdiag import mapping as M
from gtdiag import matrix as MX
from gtdiag import matrix_io, service
from gtdiag.scoring import outcome_label
from gtdiag.store import Store

st.set_page_config(page_title="Gas turbine fault signatures", layout="wide")

CFG = C.load_config()
SIGNALS = C.load_signals()
OPTIONS = CFG["options"]
CLASS_IDS = list(SIGNALS)
BLANK = "(blank)"
IGNORE = "(ignore)"
PAGES = ["New case", "Cases", "Signature matrix", "Import / export", "Help"]


@st.cache_resource
def get_store() -> Store:
    return Store(C.resolve_path(CFG["app"]["db_path"]))


@st.cache_data(ttl=30, show_spinner=False)
def llm_status(cfg_json: str):
    return llm.status(json.loads(cfg_json))


@st.cache_data(show_spinner="Writing the case narrative ...")
def cached_narrative(ledger_json: str, cfg_json: str):
    return llm.narrative(json.loads(cfg_json), json.loads(ledger_json))


@st.cache_data(show_spinner=False)
def read_csv_bytes(data: bytes):
    return M.load_csv(data)


STORE = get_store()


def class_label(cls_id: str) -> str:
    return SIGNALS[cls_id]["label"]


def opt_label(kind: str, opt_id: str) -> str:
    return next((o["label"] for o in OPTIONS[kind] if o["id"] == opt_id), opt_id)


def goto(page: str, **state) -> None:
    st.session_state["_goto"] = page
    st.session_state.update(state)
    st.rerun()


def show_changes() -> None:
    """After any matrix change: which stored cases now have a different top answer."""
    msg = st.session_state.pop("flash", None)
    if msg:
        st.success(msg)
    changes = st.session_state.pop("changes", None)
    if changes is None:
        return
    if not changes:
        st.info("All stored cases were re-scored. No case changed its top answer.")
    else:
        st.warning(f"All stored cases were re-scored. {len(changes)} case(s) changed their top answer:")
        st.dataframe(pd.DataFrame([{"Case": c["case_id"], "Name": c["name"], "Before": c["before"],
                                    "After": c["after"]} for c in changes]), hide_index=True)


# =============================================================================
# plots
# =============================================================================
def _vline(fig, when: str | None, colour: str) -> None:
    if when:
        fig.add_shape(type="line", x0=when, x1=when, yref="paper", y0=0, y1=1,
                      line=dict(color=colour, width=1.5, dash="dash"))


def plot_signal(df: pd.DataFrame, sig_id: str, sig: dict, resolved: dict, finding: dict, trip_time: str | None):
    r = resolved.get(sig_id)
    if not r:
        return None
    fig = go.Figure()
    kind = sig["kind"]
    if kind == "pair":
        fig.add_scatter(x=df.index, y=df[r["demand"]], name=f"{r['demand']} (demand)", line=dict(color="#555", width=1.5))
        fig.add_scatter(x=df.index, y=df[r["feedback"]], name=f"{r['feedback']} (feedback)", line=dict(color="#d62728", width=1.5))
    elif kind in ("ring", "peers"):
        flagged = {m["column"] for m in finding.get("members", []) if m["direction"] != "flat"}
        for col in r["columns"]:
            if col not in flagged:
                fig.add_scatter(x=df.index, y=df[col], name=col, line=dict(color="#b8b8b8", width=1),
                                showlegend=kind == "peers")
        for col in r["columns"]:
            if col in flagged:
                fig.add_scatter(x=df.index, y=df[col], name=col, line=dict(width=2))
        if kind == "ring":
            fig.add_scatter(x=df.index, y=df[r["columns"]].median(axis=1), name="ring median",
                            line=dict(color="#000", width=1.5, dash="dot"))
    elif kind == "ring_median":
        fig.add_scatter(x=df.index, y=df[r["columns"]].median(axis=1), name="ring median", line=dict(color="#1f77b4"))
    else:
        col = r["columns"][0]
        fig.add_scatter(x=df.index, y=df[col], name=col, line=dict(color="#1f77b4", shape="hv" if kind == "flag" else "linear"))
    _vline(fig, finding.get("onset_time"), "#d62728")
    if trip_time and kind != "flag":
        _vline(fig, trip_time, "#000")
    fig.update_layout(height=300, margin=dict(l=10, r=10, t=30, b=10), legend=dict(orientation="h", y=-0.2),
                      title=dict(text=f"{sig['label']} [{sig.get('unit', '')}]", font=dict(size=14)))
    return fig


# =============================================================================
# signature row editor (used for "Save as new signature" and for editing the matrix)
# =============================================================================
def row_editor(row: dict, cls_id: str, key: str, findings: dict | None, is_new: bool) -> dict | None:
    class_signals = SIGNALS[cls_id]["signals"]
    all_patterns = sorted({f"pattern:{p}" for s in class_signals.values() for p in C.PATTERNS[s["kind"]]})
    other_ids = [r["id"] for r in STORE.list_rows(cls_id) if r["id"] != row["id"]]

    with st.form(key):
        c1, c2, c3 = st.columns([1, 3, 1])
        row_id = c1.text_input("ID", value=row["id"], disabled=not is_new)
        name = c2.text_input("Name of the failure mechanism", value=row["name"])
        status = c3.selectbox("Status", C.STATUSES, index=C.STATUSES.index(row["status"]))

        st.markdown("**Cells** - one line per signal group. Set *Expect* to `(blank)` to delete a cell "
                    "(for example a coincidental change). Set it to `flat` to add an *expected flat* cell.")
        lines = []
        for sig_id, sig in class_signals.items():
            cell = row["cells"].get(sig_id)
            line = {"Signal group": sig_id, "Description": sig["label"]}
            if findings is not None:
                f = findings.get(sig_id)
                line["Found in this case"] = "no data" if f is None else (
                    "flat" if f["direction"] == "flat" else
                    f"{f['direction']} {f['size']:+.1f} {f['unit']}" + (f" [{', '.join(f['patterns'])}]" if f["patterns"] else ""))
            line["Expect"] = cell["expect"] if cell else BLANK
            line["Strength"] = cell["strength"] if cell else "normal"
            lines.append(line)
        edited = st.data_editor(
            pd.DataFrame(lines), hide_index=True, key=key + "_cells",
            disabled=[c for c in lines[0] if c not in ("Expect", "Strength")],
            column_config={
                "Expect": st.column_config.SelectboxColumn(options=[BLANK] + C.DIRECTIONS + all_patterns, required=True),
                "Strength": st.column_config.SelectboxColumn(options=C.STRENGTHS, required=True),
            })

        c1, c2, c3 = st.columns(3)
        comb_ids = [o["id"] for o in OPTIONS["combustor_types"] if o["id"] != "not_specified"]
        fuel_ids = [o["id"] for o in OPTIONS["fuels"] if o["id"] != "not_specified"]
        cur_comb = [v for v in MX.split_ids(row["applies_combustor"]) if v in comb_ids]
        cur_fuel = [v for v in MX.split_ids(row["applies_fuel"]) if v in fuel_ids]
        comb = c1.multiselect("Applies to combustor types (empty = any)", comb_ids, default=cur_comb,
                              format_func=lambda v: opt_label("combustor_types", v))
        fuel = c2.multiselect("Applies to fuels (empty = any)", fuel_ids, default=cur_fuel,
                              format_func=lambda v: opt_label("fuels", v))
        onset = c3.selectbox("Onset", C.ONSETS, index=C.ONSETS.index(row["onset"]))
        st.caption(f"Machine class: {class_label(cls_id)}")

        ruled = st.text_input(
            "Ruled out by (score becomes 0 if any of these is seen)", value=row["ruled_out_by"],
            help="signal:condition; signal:condition - condition is up, down, flat, pattern:<name> or "
                 "onset:step / onset:ramp / onset:drift. Example:  trip:up; exhaust_spread:onset:step")
        rivals = st.multiselect("Rivals (other rows that look similar)", other_ids,
                                default=[r for r in MX.split_ids(row["rivals"]) if r in other_ids])
        c1, c2 = st.columns(2)
        sep = c1.text_area("Separating check (how to tell it from its rivals)", value=row["separating_check"], height=80)
        action = c2.text_area("Action", value=row["action"], height=80)
        submitted = st.form_submit_button("Save signature", type="primary")

    if not submitted:
        return None
    out = dict(row)
    out.update(id=row_id.strip(), name=name.strip(), status=status, onset=onset, ruled_out_by=ruled.strip(),
               rivals=", ".join(rivals), separating_check=sep.strip(), action=action.strip(),
               applies_combustor=", ".join(comb) or "any", applies_fuel=", ".join(fuel) or "any",
               machine_class=cls_id)
    out["cells"] = {}
    for _, line in edited.iterrows():
        if line["Expect"] and line["Expect"] != BLANK:
            out["cells"][line["Signal group"]] = {"expect": line["Expect"], "strength": line["Strength"] or "normal"}
    errors = MX.validate_row(out, class_signals, {r["id"] for r in STORE.list_rows()}, OPTIONS)
    if is_new and STORE.get_row(out["id"]):
        errors.append(f"ID '{out['id']}' already exists.")
    if errors:
        for e in errors:
            st.error(e)
        return None
    return out


# =============================================================================
# page: new case
# =============================================================================
def page_new_case() -> None:
    st.header("New case")
    st.caption("Upload one CSV of time series data for one gas turbine. Nothing leaves this computer.")
    demo_dir = C.resolve_path(CFG["app"]["demo_data_dir"])
    demo_files = sorted(p.name for p in demo_dir.glob("*.csv")) if demo_dir.exists() else []

    c1, c2 = st.columns(2)
    upload = c1.file_uploader("1. Upload a CSV file", type=["csv", "txt"])
    demo = c2.selectbox("... or pick a synthetic demo file", ["(none)"] + demo_files)
    if upload is not None:
        file_name, data = upload.name, upload.getvalue()
    elif demo != "(none)":
        file_name, data = demo, (demo_dir / demo).read_bytes()
    else:
        st.info("Choose a file to start.")
        return
    try:
        df, warnings = read_csv_bytes(data)
    except Exception as exc:  # noqa: BLE001
        st.error(f"Could not read this CSV: {exc}")
        return
    for w in warnings:
        st.warning(w)
    fid = f"{file_name}:{len(data)}"
    st.caption(f"{file_name}: {len(df)} rows, {len(df.columns)} signal columns, "
               f"{df.index[0]} to {df.index[-1]}")
    columns = list(df.columns)

    st.subheader("2. Machine and configuration")
    st.caption("Pre-filled from the column names. Please confirm or correct.")
    det_cls, _ = M.detect_class(columns, SIGNALS)
    det_comb = M.detect_option(columns, OPTIONS["combustor_types"])
    det_fuel = M.detect_option(columns, OPTIONS["fuels"])
    comb_ids = [o["id"] for o in OPTIONS["combustor_types"]]
    fuel_ids = [o["id"] for o in OPTIONS["fuels"]]
    c1, c2, c3 = st.columns(3)
    cls_id = c1.selectbox("Machine class", CLASS_IDS, index=CLASS_IDS.index(det_cls), format_func=class_label,
                          key=f"cls_{fid}")
    combustor = c2.selectbox("Combustor type", comb_ids, index=comb_ids.index(det_comb),
                             format_func=lambda v: opt_label("combustor_types", v), key=f"comb_{fid}")
    fuel = c3.selectbox("Fuel", fuel_ids, index=fuel_ids.index(det_fuel),
                        format_func=lambda v: opt_label("fuels", v), key=f"fuel_{fid}")
    c1, c2 = st.columns([1, 2])
    case_name = c1.text_input("Case name", value=Path(file_name).stem, key=f"name_{fid}")
    notes = c2.text_area("Alert text or notes (optional)", key=f"notes_{fid}", height=80)

    st.subheader("3. Tag mapping")
    class_signals = SIGNALS[cls_id]["signals"]
    remembered = STORE.load_mapping(cls_id)
    guess = M.guess_mapping(columns, class_signals, remembered)
    n_mem = sum(1 for c in columns if c in remembered)
    st.caption("Which column belongs to which signal group. Guessed from the column names"
               + (f"; {n_mem} column(s) taken from mappings you saved before" if n_mem else "")
               + ". Correct it where needed - your choice is remembered by column name.")
    targets = [IGNORE] + [t for t in M.target_options(class_signals) if t]
    table = pd.DataFrame({"CSV column": columns, "Signal group": [guess[c] or IGNORE for c in columns]})
    edited = st.data_editor(
        table, hide_index=True, disabled=["CSV column"], key=f"map_{fid}_{cls_id}", height=320,
        column_config={"Signal group": st.column_config.SelectboxColumn(options=targets, required=True)})
    with st.expander("What the signal groups mean"):
        st.dataframe(pd.DataFrame([{"Signal group": s, "Description": d["label"], "Kind": d["kind"],
                                    "Unit": d.get("unit", "")} for s, d in class_signals.items()]), hide_index=True)
    mapping = {r["CSV column"]: ("" if r["Signal group"] == IGNORE else r["Signal group"]) for _, r in edited.iterrows()}
    resolved, problems = M.resolve_mapping(mapping, class_signals)
    for p in problems:
        st.warning(p)
    missing = [class_signals[s]["label"] for s in class_signals if s not in resolved]
    if missing:
        st.caption("No column mapped for: " + "; ".join(missing) + ". These are treated as missing (they lower coverage).")

    if st.button("4. Analyse and store the case", type="primary", disabled=not resolved):
        STORE.save_mapping(cls_id, mapping)
        with st.spinner("Analysing ..."):
            res = service.analyse_frame(df, mapping, cls_id, SIGNALS, CFG)
            result = service.diagnose(res["findings"], STORE.list_rows(), cls_id, combustor, fuel, CFG)
            structured = llm.parse_notes(CFG["llm"], notes)
            case_id = STORE.add_case(case_name.strip() or file_name, cls_id, combustor, fuel, notes, structured,
                                     mapping, res["findings"], res["meta"], result, outcome_label(result))
            csv_dir = C.resolve_path(CFG["app"]["case_csv_dir"])
            csv_dir.mkdir(parents=True, exist_ok=True)
            (csv_dir / f"case_{case_id}.csv").write_bytes(data)
            STORE.set_case_csv(case_id, f"case_{case_id}.csv")
        goto("Cases", case_id=case_id)


# =============================================================================
# page: cases
# =============================================================================
def page_cases() -> None:
    st.header("Cases")
    show_changes()
    cases = STORE.list_cases()
    if not cases:
        st.info("No cases stored yet. Go to 'New case'.")
        return
    st.dataframe(pd.DataFrame([{
        "Case": c["id"], "Name": c["name"], "Class": class_label(c["machine_class"]) if c["machine_class"] in SIGNALS else c["machine_class"],
        "Result": c["top_label"], "Status": c["status"], "Confirmed cause": c["confirmed_cause"], "Stored": c["created"],
    } for c in cases]), hide_index=True)
    ids = [c["id"] for c in cases]
    current = st.session_state.get("case_id", ids[-1])
    if current not in ids:
        current = ids[-1]
    by_id = {c["id"]: c for c in cases}
    chosen = st.selectbox("Open case", ids, index=ids.index(current),
                          format_func=lambda i: f"{i} - {by_id[i]['name']} ({by_id[i]['top_label']})")
    st.session_state["case_id"] = chosen
    st.divider()
    render_case(by_id[chosen])


def render_case(case: dict) -> None:
    cls_id = case["machine_class"]
    if cls_id not in SIGNALS:
        st.error(f"Machine class '{cls_id}' is no longer in signals.yaml.")
        return
    class_signals = SIGNALS[cls_id]["signals"]
    findings, meta = case["findings"], case["meta"]
    rows = STORE.list_rows()
    # always computed fresh by the scorer, so what is shown is the scorer's output
    result = service.diagnose(findings, rows, cls_id, case["combustor"], case["fuel"], CFG)

    st.subheader(f"Case {case['id']}: {case['name']}")
    st.caption(f"{class_label(cls_id)} | combustor: {opt_label('combustor_types', case['combustor'])} | "
               f"fuel: {opt_label('fuels', case['fuel'])} | data {meta.get('start')} to {meta.get('end')} | "
               f"status: {case['status']}"
               + (f" | confirmed cause: {case['confirmed_cause']}" if case["status"] == "closed" else ""))
    if result["outcome"] == "match":
        top = result["ranking"][0]
        st.success(f"**Diagnosis: {top['id']} {top['name']}** - score {service.fmt(top['score'])}, "
                   f"coverage {service.fmt(top['coverage'])}, confidence {top['confidence']}"
                   + (" (row is provisional, so confidence is capped at medium)" if top["status"] == "provisional" else ""))
    elif result["outcome"] == "unknown":
        st.warning(f"**Diagnosis: Unknown** - something changed, but no signature scores at or above "
                   f"{service.fmt(result['threshold'])}. When the cause is known, save it below as a new signature.")
    else:
        st.info("**No fault found** - no signal group moved.")

    ns = case.get("notes_structured") or {}
    if case["notes"]:
        with st.expander("Alert / notes", expanded=False):
            st.write(case["notes"])
            st.dataframe(pd.DataFrame([{"Reported symptom": ns.get("reported_symptom", ""), "Time": ns.get("time", ""),
                                        "Already checked": ns.get("already_checked", "")}]), hide_index=True)
            st.caption(f"Structured by: {ns.get('source', '')}")

    # ---------------- findings
    st.markdown("### Findings (what changed)")
    st.caption("Baselines: " + meta.get("method", "") + (f" Trip recorded at {meta['trip_time']}." if meta.get("trip_time") else ""))
    st.dataframe(pd.DataFrame(service.findings_table(findings)), hide_index=True)
    if meta.get("missing"):
        st.caption("No data for: " + "; ".join(class_signals[s]["label"] for s in meta["missing"] if s in class_signals))

    csv_path = C.resolve_path(CFG["app"]["case_csv_dir"]) / case["csv_file"] if case["csv_file"] else None
    if csv_path and csv_path.exists():
        df, _ = read_csv_bytes(csv_path.read_bytes())
        resolved, _ = M.resolve_mapping(case["mapping"], class_signals)
        moved_ids = [s for s, f in findings.items() if f["direction"] != "flat"]
        flat_ids = [s for s in findings if s not in moved_ids]
        st.caption("Red dashed line = onset. Black dashed line = trip. Grey lines = members that did not move.")
        for i in range(0, len(moved_ids), 2):
            cols = st.columns(2)
            for col, sig_id in zip(cols, moved_ids[i:i + 2]):
                fig = plot_signal(df, sig_id, class_signals[sig_id], resolved, findings[sig_id], meta.get("trip_time"))
                if fig is not None:
                    col.plotly_chart(fig, key=f"plot_{case['id']}_{sig_id}")
        if flat_ids:
            with st.expander("Plots of signal groups that did not move"):
                pick = st.selectbox("Signal group", flat_ids, format_func=lambda s: class_signals[s]["label"],
                                    key=f"flatpick_{case['id']}")
                fig = plot_signal(df, pick, class_signals[pick], resolved, findings[pick], meta.get("trip_time"))
                if fig is not None:
                    st.plotly_chart(fig, key=f"plotflat_{case['id']}_{pick}")
        members = [dict(m, group=class_signals[s]["label"]) for s in moved_ids for m in findings[s].get("members", [])]
        if members:
            with st.expander("Probe-by-probe detail"):
                st.dataframe(pd.DataFrame([{
                    "Group": m["group"], "Column": m["column"], "Direction": m["direction"],
                    "Change": f"{m['size']:+.1f}" if m["direction"] != "flat" else "",
                    "Against group median now": f"{m['vs_group_median']:+.1f}",
                    "Against neighbours now": f"{m['vs_neighbours']:+.1f}" if "vs_neighbours" in m else "",
                    "Onset": m["onset"] or "", "Time": m["onset_time"] or "", "Flagged by": m["basis"]} for m in members]),
                    hide_index=True)
    else:
        st.caption("The CSV copy for this case is not available, so no plots are shown.")

    # ---------------- scoring
    st.markdown("### Scoring against the signature matrix")
    if not result["ranking"]:
        st.write(f"The matrix has no applicable signatures for {class_label(cls_id)} yet.")
    else:
        st.dataframe(pd.DataFrame(service.ranking_table(result)), hide_index=True)
        st.caption("score = (matched - contradicted) / observable weight, floor 0. coverage = observable weight / "
                   "total row weight. Weights: " + ", ".join(f"{k} {v}" for k, v in CFG["scoring"]["weights"].items())
                   + f". Below {service.fmt(result['threshold'])} = no match.")
        for r in result["ranking"]:
            with st.expander(f"{r['id']} {r['name']} - score {service.fmt(r['score'])}, coverage {service.fmt(r['coverage'])}"
                             + (f" - {r['zero_reason']}" if r["zero_reason"] else "")):
                st.dataframe(pd.DataFrame(service.cell_table(r, class_signals)), hide_index=True)
                st.caption(f"matched weight {service.fmt(r['matched_weight'])}, contradicted weight "
                           f"{service.fmt(r['contradicted_weight'])}, observable weight {service.fmt(r['observable_weight'])}, "
                           f"total row weight {service.fmt(r['total_weight'])}")
                full = STORE.get_row(r["id"]) or {}
                for label, key in (("Rivals", "rivals"), ("Separating check", "separating_check"), ("Action", "action"),
                                   ("Ruled out by", "ruled_out_by")):
                    if full.get(key):
                        st.write(f"**{label}:** {full[key]}")
    if result["not_applicable"]:
        st.caption("Not scored because they do not apply to this combustor / fuel: " + ", ".join(result["not_applicable"]))

    # ---------------- narrative
    st.markdown("### Case narrative")
    ledger = service.build_ledger(case, findings, meta, result, {r["id"]: r for r in rows}, ns)
    text, source = cached_narrative(json.dumps(ledger, sort_keys=True), json.dumps(CFG["llm"], sort_keys=True))
    st.text(text)
    st.caption(f"Written by: {source}")
    with st.expander("Evidence ledger (everything the narrative is allowed to use)"):
        st.json(ledger, expanded=False)

    # ---------------- save as new signature
    st.markdown("### Save as new signature")
    with st.expander("Build a signature row from this case", expanded=result["outcome"] == "unknown"):
        if not any(f["direction"] != "flat" for f in findings.values()):
            st.write("Nothing moved in this case, so there is nothing to build a signature from.")
        else:
            st.write("The draft below is pre-filled from the findings of this case. You decide what the signature is: "
                     "name it, set each cell's strength, delete coincidental cells, add *expected flat* cells, "
                     "rivals, the separating check and the action.")
            draft = MX.draft_row_from_findings(findings, cls_id, case["id"])
            draft["id"] = MX.next_id(cls_id, [r["id"] for r in rows])
            new = row_editor(draft, cls_id, f"new_{case['id']}", findings, is_new=True)
            if new:
                st.session_state["changes"] = service.save_row(STORE, new, CFG)
                st.session_state["flash"] = f"Signature {new['id']} '{new['name']}' saved."
                st.rerun()

    # ---------------- close case
    st.markdown("### Close case")
    with st.expander("Record the confirmed cause", expanded=False):
        class_rows = [r for r in rows if r["machine_class"] == cls_id]
        choices = ["(none of the stored signatures)"] + [r["id"] for r in class_rows]
        default = case.get("confirmed_signature_id") or (result["top_id"] if result["outcome"] == "match" else None)
        with st.form(f"close_{case['id']}"):
            sig_choice = st.selectbox("Confirmed signature", choices,
                                      index=choices.index(default) if default in choices else 0,
                                      format_func=lambda i: i if i.startswith("(") else f"{i} {STORE.get_row(i)['name']}")
            cause = st.text_area("Confirmed cause (what was actually found)", value=case["confirmed_cause"])
            if st.form_submit_button("Close case", type="primary"):
                if not cause.strip():
                    st.error("Please write the confirmed cause.")
                else:
                    service.close_case(STORE, case["id"], cause.strip(), None if sig_choice.startswith("(") else sig_choice)
                    st.session_state["flash"] = f"Case {case['id']} closed. It is stored with its findings."
                    st.rerun()
    with st.expander("Delete this case"):
        if st.checkbox("Yes, delete this case", key=f"delchk_{case['id']}") and st.button("Delete", key=f"del_{case['id']}"):
            STORE.delete_case(case["id"])
            st.session_state.pop("case_id", None)
            st.rerun()


# =============================================================================
# page: matrix
# =============================================================================
def page_matrix() -> None:
    st.header("Signature matrix")
    st.caption("One table per machine class. Rows come only from what you save from cases, type in here, or import.")
    show_changes()
    all_rows = STORE.list_rows()
    suggestions = service.strength_suggestions(STORE, CFG)
    tabs = st.tabs([f"{class_label(c)} ({sum(1 for r in all_rows if r['machine_class'] == c)})" for c in CLASS_IDS])
    for tab, cls_id in zip(tabs, CLASS_IDS):
        with tab:
            class_signals = SIGNALS[cls_id]["signals"]
            rows = [r for r in all_rows if r["machine_class"] == cls_id]
            if not rows:
                st.info("This table is empty. Analyse a case, then use 'Save as new signature'.")
            else:
                table = []
                for r in rows:
                    line = {"ID": r["id"], "Name": r["name"], "Status": r["status"], "Source": r["source"],
                            "Confirmed cases": r["confirmed_cases"], "Onset": r["onset"],
                            "Applies to": f"combustor {r['applies_combustor']}; fuel {r['applies_fuel']}"}
                    for s in class_signals:
                        line[s] = matrix_io.cell_to_text(r["cells"][s]) if s in r["cells"] else ""
                    line.update({"Ruled out by": r["ruled_out_by"], "Rivals": r["rivals"],
                                 "Separating check": r["separating_check"], "Action": r["action"]})
                    table.append(line)
                st.dataframe(pd.DataFrame(table), hide_index=True)

                for pair in MX.near_identical(rows, CFG["matrix"]["near_identical_similarity"]):
                    st.warning(f"Rows {pair['a']} and {pair['b']} have near-identical cells "
                               f"({service.fmt(pair['similarity'])} the same). "
                               + ("Please add a separating check to both, or a cell that tells them apart."
                                  if pair["needs_separating_check"] else "Both have a separating check."))
                for rid, sug in suggestions.items():
                    if any(r["id"] == rid for r in rows):
                        st.info(f"Suggested strength changes for {rid}, from its confirmed cases (nothing is changed automatically):")
                        st.dataframe(pd.DataFrame([{"Signal group": s["signal"], "Now": s["current"],
                                                    "Suggested": s["suggested"], "Why": s["why"]} for s in sug]), hide_index=True)

            choices = ["(choose)", "(new blank row)"] + [r["id"] for r in rows]
            pick = st.selectbox("Edit a row", choices, key=f"edit_{cls_id}")
            if pick == "(new blank row)":
                blank = MX.new_row(cls_id, MX.next_id(cls_id, [r["id"] for r in all_rows]))
                new = row_editor(blank, cls_id, f"blank_{cls_id}", None, is_new=True)
                if new:
                    st.session_state["changes"] = service.save_row(STORE, new, CFG)
                    st.session_state["flash"] = f"Signature {new['id']} saved."
                    st.rerun()
            elif pick != "(choose)":
                row = STORE.get_row(pick)
                new = row_editor(row, cls_id, f"edit_{pick}", None, is_new=False)
                if new:
                    st.session_state["changes"] = service.save_row(STORE, new, CFG)
                    st.session_state["flash"] = f"Signature {new['id']} saved."
                    st.rerun()
                if st.checkbox(f"Yes, delete {pick}", key=f"delrow_{pick}") and st.button("Delete row", key=f"delbtn_{pick}"):
                    st.session_state["changes"] = service.delete_row(STORE, pick, CFG)
                    st.session_state["flash"] = f"Signature {pick} deleted."
                    st.rerun()


# =============================================================================
# page: import / export
# =============================================================================
def page_io() -> None:
    st.header("Import / export the matrix (.xlsx)")
    show_changes()
    rows = STORE.list_rows()
    st.subheader("Export")
    st.write(f"{len(rows)} signature(s) in the matrix. One sheet per machine class, same fields as the in-app editor.")
    st.download_button("Download signature_matrix.xlsx", data=matrix_io.export_matrix(rows, SIGNALS),
                       file_name="signature_matrix.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    st.subheader("Import")
    st.write("Use the same layout as the export (export first to get a template). The whole file is checked "
             "before anything is changed.")
    mode = st.radio("How to import", ["Merge: add new rows, update rows with the same ID",
                                      "Replace: the file becomes the whole matrix"])
    merge = mode.startswith("Merge")
    upload = st.file_uploader("Choose an .xlsx file", type=["xlsx"])
    if upload is None:
        return
    new_rows, errors = matrix_io.import_matrix(upload.getvalue(), SIGNALS, OPTIONS,
                                               existing_ids={r["id"] for r in rows} if merge else set(),
                                               case_ids=STORE.case_ids())
    if errors:
        st.error(f"The file was rejected. Nothing was imported. {len(errors)} problem(s):")
        for e in errors:
            st.write("- " + e)
        return
    n_ref = sum(1 for r in new_rows if r["source"] == "reference")
    st.success(f"The file is valid: {len(new_rows)} row(s); {n_ref} without a stored case will be marked 'reference'.")
    if st.button(f"Import {len(new_rows)} row(s)", type="primary"):
        if merge:
            for r in new_rows:
                STORE.upsert_row(r)
        else:
            STORE.replace_matrix(new_rows)
        st.session_state["changes"] = service.rescore_all(STORE, CFG)
        st.session_state["flash"] = f"Imported {len(new_rows)} row(s)."
        st.rerun()


# =============================================================================
# page: help
# =============================================================================
def page_help() -> None:
    st.header("Help")
    st.markdown("""
**Demo script**

1. *New case* - pick `heavy_duty_nozzle_restriction_v1.csv`, confirm the dropdowns and the mapping, press **Analyse and store the case**.
2. The result is **Unknown** (the matrix is empty). Look at the findings and plots.
3. Open **Build a signature row from this case**. Name it, set the main cell to *strong*, set the signal groups that should stay still to *flat*, fill in action and separating check, save.
4. *New case* - pick `heavy_duty_nozzle_restriction_v2.csv` (different probes, size and time). It is now recognised.
5. Try another fault's file: it stays **Unknown** until you build its row.
6. **Close case** to record the confirmed cause. *Signature matrix* shows the table; *Import / export* writes it to Excel.

**Scoring**

- Weights: strong 3, normal 2, sometimes 1, flat 2 (config.yaml).
- matched = the finding agrees with the cell. contradicted = opposite direction, movement where the cell says flat, or a different named pattern in place of the expected one. A *sometimes* cell is never contradicted.
- A signal with no data is left out of both sums.
- score = (matched - contradicted) / observable weight, never below 0. coverage = observable weight / total row weight.
- Score is 0 if a *ruled out by* condition is met, if a *strong* cell is contradicted, or if none of the row's expected symptoms is present.
- Confidence *high* needs score >= 0.7 and coverage >= 0.6; provisional rows are capped at *medium*.
""")
    st.markdown("**Named patterns**")
    st.dataframe(pd.DataFrame([{"Pattern": k, "Meaning": v} for k, v in C.PATTERN_HELP.items()]), hide_index=True)
    st.markdown("**Start again** - deletes all cases, the whole matrix and the remembered mappings.")
    if st.checkbox("Yes, delete everything") and st.button("Delete all cases and signatures"):
        for c in STORE.list_cases():
            STORE.delete_case(c["id"])
        STORE.replace_matrix([])
        STORE.db.execute("DELETE FROM tag_mappings")
        STORE.db.commit()
        st.session_state["flash"] = "Everything was deleted. The matrix is empty again."
        goto("Signature matrix")


# =============================================================================
# main
# =============================================================================
if "_goto" in st.session_state:
    st.session_state["page"] = st.session_state.pop("_goto")

with st.sidebar:
    st.title("Gas turbine fault signatures")
    page = st.radio("Go to", PAGES, key="page")
    st.divider()
    n_rows, n_cases = len(STORE.list_rows()), len(STORE.list_cases())
    st.caption(f"Matrix: {n_rows} signature(s)  \nCases: {n_cases}")
    if CFG["llm"].get("enabled"):
        ok, label = llm_status(json.dumps(CFG["llm"], sort_keys=True))
        (st.success if ok else st.warning)(label)
        if st.button("Check LLM again"):
            llm_status.clear()
            cached_narrative.clear()
            st.rerun()
    else:
        st.caption("LLM: not available (switched off in config.yaml). The app works fully without it.")
    st.caption("Local only: runs on 127.0.0.1, no cloud services, no telemetry. Demo, not for operational decisions.")

{"New case": page_new_case, "Cases": page_cases, "Signature matrix": page_matrix,
 "Import / export": page_io, "Help": page_help}[page]()
