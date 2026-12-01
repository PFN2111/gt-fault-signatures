"""Gas turbine fault signature demo - NiceGUI interface. Local only."""
from __future__ import annotations

import sys
from pathlib import Path

import plotly.graph_objects as go
from nicegui import run, ui

from gtdiag import config as C
from gtdiag import llm
from gtdiag import mapping as M
from gtdiag import matrix as MX
from gtdiag import matrix_io, service
from gtdiag.scoring import outcome_label
from gtdiag.store import Store

CFG = C.load_config()
SIGNALS = C.load_signals()
OPTIONS = CFG["options"]
CLASS_IDS = list(SIGNALS)
STORE = Store(C.resolve_path(CFG["app"]["db_path"]))
BLANK = "(blank)"
IGNORE = "(ignore)"
NONE = "(none)"
PAGES = ["New case", "Cases", "Signature matrix", "Import / export", "Help"]
TITLE = "Gas turbine fault signatures"


# =============================================================================
# small helpers
# =============================================================================
def class_label(cls_id: str) -> str:
    return SIGNALS[cls_id]["label"] if cls_id in SIGNALS else cls_id


def opt_label(kind: str, opt_id: str) -> str:
    return next((o["label"] for o in OPTIONS[kind] if o["id"] == opt_id), opt_id)


def table(rows: list[dict], wrap: bool = True, wide: tuple = ()) -> None:
    """A plain read-only table from a list of dicts.

    wrap=False keeps every cell on one line (the table then scrolls sideways);
    columns named in 'wide' still wrap, at a fixed width, for long texts.
    """
    if not rows:
        return
    columns = [{"name": k, "label": k, "field": k, "align": "left",
                **({"style": "white-space: normal; min-width: 280px"} if k in wide else {})} for k in rows[0]]
    data = [dict(r, _id=i) for i, r in enumerate(rows)]
    ui.table(columns=columns, rows=data, row_key="_id", pagination=0) \
        .props("dense flat bordered hide-pagination" + (" wrap-cells" if wrap else "")).classes("w-full")


def h2(text: str) -> None:
    ui.label(text).classes("text-h5 q-mt-md")


def h3(text: str) -> None:
    ui.label(text).classes("text-h6 q-mt-md")


def caption(text: str) -> None:
    ui.label(text).classes("text-caption text-grey-8")


def banner(text: str, kind: str) -> None:
    colours = {"ok": "bg-green-1 text-green-10", "warn": "bg-orange-1 text-orange-10",
               "info": "bg-blue-1 text-blue-10", "bad": "bg-red-1 text-red-10"}
    ui.label(text).classes(f"w-full q-pa-md rounded-borders text-body1 {colours[kind]}").style("white-space: pre-wrap")


def confirm(question: str, on_yes) -> None:
    with ui.dialog() as dialog, ui.card():
        ui.label(question)
        with ui.row():
            ui.button("Yes", color="negative", on_click=lambda: (dialog.close(), on_yes()))
            ui.button("No", on_click=dialog.close).props("flat")
    dialog.open()


def _vline(fig, when: str | None, colour: str) -> None:
    if when:
        fig.add_shape(type="line", x0=when, x1=when, yref="paper", y0=0, y1=1,
                      line=dict(color=colour, width=1.5, dash="dash"))


def plot_signal(df, sig_id: str, sig: dict, resolved: dict, finding: dict, trip_time: str | None):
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
        fig.add_scatter(x=df.index, y=df[col], name=col,
                        line=dict(color="#1f77b4", shape="hv" if kind == "flag" else "linear"))
    _vline(fig, finding.get("onset_time"), "#d62728")
    if trip_time and kind != "flag":
        _vline(fig, trip_time, "#000")
    fig.update_layout(height=320, margin=dict(l=10, r=10, t=40, b=10), legend=dict(orientation="h", y=-0.2),
                      title=dict(text=f"{sig['label']} [{sig.get('unit', '')}]", font=dict(size=14)))
    return fig


def found_text(f: dict | None) -> str:
    if f is None:
        return "no data"
    if f["direction"] == "flat":
        return "flat"
    return f"{f['direction']} {f['size']:+.1f} {f['unit']}" + (f" [{', '.join(f['patterns'])}]" if f["patterns"] else "")


# =============================================================================
# the page
# =============================================================================
@ui.page("/")
def index() -> None:
    state: dict = {"page": "New case", "case_id": None, "file": None, "flash": None, "changes": None,
                   "edit": {}, "import": None, "import_mode": "merge"}

    def go(page: str, **kw) -> None:
        state.update(page=page, **kw)
        content.refresh()
        sidebar.refresh()

    def reload() -> None:
        content.refresh()
        sidebar.refresh()

    # ---------------- left side
    with ui.left_drawer(value=True, bordered=True).classes("bg-grey-2"):
        ui.label(TITLE).classes("text-h6")
        for p in PAGES:
            ui.button(p, on_click=lambda p=p: go(p)).props("flat align=left no-caps").classes("w-full")
        ui.separator()

        @ui.refreshable
        def sidebar() -> None:
            caption(f"Matrix: {len(STORE.list_rows())} signature(s)")
            caption(f"Cases: {len(STORE.list_cases())}")
            if CFG["llm"].get("enabled"):
                status = ui.label("LLM: checking ...").classes("text-caption")

                async def check() -> None:
                    ok, text = await run.io_bound(llm.status, CFG["llm"])
                    status.set_text(text)
                    status.classes(replace="text-caption " + ("text-green-9" if ok else "text-orange-9"))
                ui.timer(0.1, check, once=True)
                ui.button("Check LLM again", on_click=sidebar.refresh).props("flat dense no-caps")
            else:
                caption("LLM: not available (switched off in config.yaml). The app works fully without it.")
            caption("Local only: runs on 127.0.0.1, no cloud services, no telemetry. "
                    "Demo, not for operational decisions.")
        sidebar()

    def show_changes() -> None:
        """After any matrix change: which stored cases now have a different top answer."""
        if state["flash"]:
            banner(state["flash"], "ok")
            state["flash"] = None
        changes, state["changes"] = state["changes"], None
        if changes is None:
            return
        if not changes:
            banner("All stored cases were re-scored. No case changed its top answer.", "info")
        else:
            banner(f"All stored cases were re-scored. {len(changes)} case(s) changed their top answer:", "warn")
            table([{"Case": c["case_id"], "Name": c["name"], "Before": c["before"], "After": c["after"]} for c in changes])

    # =========================================================================
    # signature row editor
    # =========================================================================
    def row_editor(row: dict, cls_id: str, findings: dict | None, is_new: bool, on_saved) -> None:
        class_signals = SIGNALS[cls_id]["signals"]
        other_ids = [r["id"] for r in STORE.list_rows(cls_id) if r["id"] != row["id"]]
        with ui.card().classes("w-full"):
            with ui.row().classes("w-full items-end"):
                w_id = ui.input("ID", value=row["id"]).classes("w-32")
                if not is_new:
                    w_id.disable()
                w_name = ui.input("Name of the failure mechanism", value=row["name"]).classes("grow")
                w_status = ui.select(C.STATUSES, label="Status", value=row["status"]).classes("w-40")
            ui.label("Cells - one line per signal group. Set Expect to (blank) to delete a cell (for example a "
                     "coincidental change). Set it to flat to add an 'expected flat' cell.").classes("text-body2 q-mt-sm")
            cell_widgets: dict[str, tuple] = {}
            with ui.grid(columns="max-content minmax(110px, 1fr) minmax(160px, 1fr) 220px 110px").classes("w-full items-center gap-x-3 gap-y-0"):
                for head in ("Signal group", "Description", "Found in this case" if findings is not None else "",
                             "Expect", "Strength"):
                    ui.label(head).classes("text-bold")
                for sig_id, sig in class_signals.items():
                    cell = row["cells"].get(sig_id)
                    ui.label(sig_id)
                    ui.label(sig["label"])
                    ui.label(found_text(findings.get(sig_id)) if findings is not None else "")
                    w_exp = ui.select([BLANK] + C.expect_options(sig["kind"]),
                                      value=cell["expect"] if cell else BLANK).props("dense options-dense")
                    w_str = ui.select(C.STRENGTHS, value=cell["strength"] if cell else "normal").props("dense options-dense")
                    cell_widgets[sig_id] = (w_exp, w_str)

            comb = {o["id"]: o["label"] for o in OPTIONS["combustor_types"] if o["id"] != "not_specified"}
            fuel = {o["id"]: o["label"] for o in OPTIONS["fuels"] if o["id"] != "not_specified"}
            with ui.row().classes("w-full items-end q-mt-sm"):
                w_comb = ui.select(comb, label="Applies to combustor types (empty = any)", multiple=True,
                                   value=[v for v in MX.split_ids(row["applies_combustor"]) if v in comb]).classes("w-80").props("use-chips")
                w_fuel = ui.select(fuel, label="Applies to fuels (empty = any)", multiple=True,
                                   value=[v for v in MX.split_ids(row["applies_fuel"]) if v in fuel]).classes("w-80").props("use-chips")
                w_onset = ui.select(C.ONSETS, label="Onset", value=row["onset"]).classes("w-40")
                caption(f"Machine class: {class_label(cls_id)}")
            w_ruled = ui.input("Ruled out by (score becomes 0 if any of these is seen)", value=row["ruled_out_by"]).classes("w-full")
            caption("Write signal:condition; signal:condition - condition is up, down, flat, pattern:<name> or "
                    "onset:step / onset:ramp / onset:drift. Example:  trip:up; exhaust_spread:onset:step")
            w_rivals = ui.select(other_ids, label="Rivals (other rows that look similar)", multiple=True,
                                 value=[r for r in MX.split_ids(row["rivals"]) if r in other_ids]).classes("w-full").props("use-chips")
            with ui.row().classes("w-full"):
                w_sep = ui.textarea("Separating check (how to tell it from its rivals)", value=row["separating_check"]).classes("grow").props("autogrow outlined")
                w_action = ui.textarea("Action", value=row["action"]).classes("grow").props("autogrow outlined")
            errors_box = ui.column().classes("w-full")

            def save() -> None:
                out = dict(row)
                out.update(id=(w_id.value or "").strip(), name=(w_name.value or "").strip(), status=w_status.value,
                           onset=w_onset.value, ruled_out_by=(w_ruled.value or "").strip(),
                           rivals=", ".join(w_rivals.value or []), separating_check=(w_sep.value or "").strip(),
                           action=(w_action.value or "").strip(),
                           applies_combustor=", ".join(w_comb.value or []) or "any",
                           applies_fuel=", ".join(w_fuel.value or []) or "any", machine_class=cls_id)
                out["cells"] = {s: {"expect": e.value, "strength": st.value or "normal"}
                                for s, (e, st) in cell_widgets.items() if e.value and e.value != BLANK}
                errors = MX.validate_row(out, class_signals, {r["id"] for r in STORE.list_rows()}, OPTIONS)
                if is_new and out["id"] and STORE.get_row(out["id"]):
                    errors.append(f"ID '{out['id']}' already exists.")
                errors_box.clear()
                if errors:
                    with errors_box:
                        for e in errors:
                            banner(e, "bad")
                    return
                state["changes"] = service.save_row(STORE, out, CFG)
                state["flash"] = f"Signature {out['id']} '{out['name']}' saved."
                on_saved()

            ui.button("Save signature", on_click=save).props("color=primary")

    # =========================================================================
    # page: new case
    # =========================================================================
    def page_new_case() -> None:
        h2("New case")
        caption("Upload one CSV of time series data for one gas turbine. Nothing leaves this computer.")
        demo_dir = C.resolve_path(CFG["app"]["demo_data_dir"])
        demo_files = sorted(p.name for p in demo_dir.glob("*.csv")) if demo_dir.exists() else []

        async def uploaded(e) -> None:
            data = await e.file.read()
            state["file"] = (getattr(e.file, "name", None) or "upload.csv", data)
            intake.refresh()

        def picked(e) -> None:
            if e.value and e.value != NONE:
                state["file"] = (e.value, (demo_dir / e.value).read_bytes())
                intake.refresh()

        with ui.row().classes("w-full items-start"):
            ui.upload(label="1. Upload a CSV file", auto_upload=True, on_upload=uploaded) \
                .props("accept=.csv,.txt flat bordered").classes("w-96")
            current = state["file"][0] if state["file"] and state["file"][0] in demo_files else NONE
            ui.select([NONE] + demo_files, label="... or pick a synthetic demo file", value=current,
                      on_change=picked).classes("w-96")

        @ui.refreshable
        def intake() -> None:
            if not state["file"]:
                banner("Choose a file to start.", "info")
                return
            file_name, data = state["file"]
            try:
                df, warnings = M.load_csv(data)
            except Exception as exc:  # noqa: BLE001
                banner(f"Could not read this CSV: {exc}", "bad")
                return
            for w in warnings:
                banner(w, "warn")
            columns = list(df.columns)
            caption(f"{file_name}: {len(df)} rows, {len(columns)} signal columns, {df.index[0]} to {df.index[-1]}")

            h3("2. Machine and configuration")
            caption("Pre-filled from the column names. Please confirm or correct.")
            det_cls, _ = M.detect_class(columns, SIGNALS)
            with ui.row().classes("w-full items-end"):
                w_cls = ui.select({c: class_label(c) for c in CLASS_IDS}, label="Machine class", value=det_cls,
                                  on_change=lambda: mapping_part.refresh()).classes("w-64")
                w_comb = ui.select({o["id"]: o["label"] for o in OPTIONS["combustor_types"]}, label="Combustor type",
                                   value=M.detect_option(columns, OPTIONS["combustor_types"])).classes("w-72")
                w_fuel = ui.select({o["id"]: o["label"] for o in OPTIONS["fuels"]}, label="Fuel",
                                   value=M.detect_option(columns, OPTIONS["fuels"])).classes("w-64")
            with ui.row().classes("w-full items-start"):
                w_name = ui.input("Case name", value=Path(file_name).stem).classes("w-96")
                w_notes = ui.textarea("Alert text or notes (optional)").classes("grow").props("autogrow outlined")

            h3("3. Tag mapping")
            selects: dict[str, ui.select] = {}

            @ui.refreshable
            def mapping_part() -> None:
                selects.clear()
                class_signals = SIGNALS[w_cls.value]["signals"]
                remembered = STORE.load_mapping(w_cls.value)
                guess = M.guess_mapping(columns, class_signals, remembered)
                n_mem = sum(1 for c in columns if c in remembered)
                caption("Which column belongs to which signal group. Guessed from the column names"
                        + (f"; {n_mem} column(s) taken from mappings you saved before" if n_mem else "")
                        + ". Correct it where needed - your choice is remembered by column name.")
                targets = [IGNORE] + [t for t in M.target_options(class_signals) if t]
                with ui.scroll_area().classes("w-full border rounded-borders").style("height: 340px"):
                    with ui.grid(columns="auto 340px").classes("items-center gap-x-6 gap-y-0 q-pa-sm"):
                        ui.label("CSV column").classes("text-bold")
                        ui.label("Signal group").classes("text-bold")
                        for col in columns:
                            ui.label(col)
                            selects[col] = ui.select(targets, value=guess[col] or IGNORE).props("dense options-dense")
                with ui.expansion("What the signal groups mean").classes("w-full"):
                    table([{"Signal group": s, "Description": d["label"], "Kind": d["kind"], "Unit": d.get("unit", "")}
                           for s, d in class_signals.items()])
            mapping_part()

            problems_box = ui.column().classes("w-full")

            async def analyse() -> None:
                cls_id = w_cls.value
                class_signals = SIGNALS[cls_id]["signals"]
                mapping = {c: ("" if s.value == IGNORE else s.value) for c, s in selects.items()}
                resolved, problems = M.resolve_mapping(mapping, class_signals)
                problems_box.clear()
                with problems_box:
                    for p in problems:
                        banner(p, "warn")
                if not resolved:
                    with problems_box:
                        banner("No column is mapped to a signal group, so there is nothing to analyse.", "bad")
                    return
                STORE.save_mapping(cls_id, mapping)
                res = service.analyse_frame(df, mapping, cls_id, SIGNALS, CFG)
                result = service.diagnose(res["findings"], STORE.list_rows(), cls_id, w_comb.value, w_fuel.value, CFG)
                structured = await run.io_bound(llm.parse_notes, CFG["llm"], w_notes.value or "")
                case_id = STORE.add_case((w_name.value or "").strip() or file_name, cls_id, w_comb.value, w_fuel.value,
                                         w_notes.value or "", structured, mapping, res["findings"], res["meta"],
                                         result, outcome_label(result))
                csv_dir = C.resolve_path(CFG["app"]["case_csv_dir"])
                csv_dir.mkdir(parents=True, exist_ok=True)
                (csv_dir / f"case_{case_id}.csv").write_bytes(data)
                STORE.set_case_csv(case_id, f"case_{case_id}.csv")
                state["file"] = None
                go("Cases", case_id=case_id)

            ui.button("4. Analyse and store the case", on_click=analyse).props("color=primary").classes("q-mt-md")
        intake()

    # =========================================================================
    # page: cases
    # =========================================================================
    def page_cases() -> None:
        h2("Cases")
        show_changes()
        cases = STORE.list_cases()
        if not cases:
            banner("No cases stored yet. Go to 'New case'.", "info")
            return
        table([{"Case": c["id"], "Name": c["name"], "Class": class_label(c["machine_class"]), "Result": c["top_label"],
                "Status": c["status"], "Confirmed cause": c["confirmed_cause"], "Stored": c["created"]} for c in cases])
        by_id = {c["id"]: c for c in cases}
        if state["case_id"] not in by_id:
            state["case_id"] = cases[-1]["id"]
        ui.select({i: f"{i} - {c['name']} ({c['top_label']})" for i, c in by_id.items()}, label="Open case",
                  value=state["case_id"], on_change=lambda e: go("Cases", case_id=e.value)).classes("w-full")
        ui.separator()
        render_case(by_id[state["case_id"]])

    def render_case(case: dict) -> None:
        cls_id = case["machine_class"]
        if cls_id not in SIGNALS:
            banner(f"Machine class '{cls_id}' is no longer in signals.yaml.", "bad")
            return
        class_signals = SIGNALS[cls_id]["signals"]
        findings, meta = case["findings"], case["meta"]
        rows = STORE.list_rows()
        # always computed fresh by the scorer, so what is shown is the scorer's output
        result = service.diagnose(findings, rows, cls_id, case["combustor"], case["fuel"], CFG)

        h3(f"Case {case['id']}: {case['name']}")
        caption(f"{class_label(cls_id)} | combustor: {opt_label('combustor_types', case['combustor'])} | "
                f"fuel: {opt_label('fuels', case['fuel'])} | data {meta.get('start')} to {meta.get('end')} | "
                f"status: {case['status']}"
                + (f" | confirmed cause: {case['confirmed_cause']}" if case["status"] == "closed" else ""))
        if result["outcome"] == "match":
            top = result["ranking"][0]
            banner(f"Diagnosis: {top['id']} {top['name']} - score {service.fmt(top['score'])}, "
                   f"coverage {service.fmt(top['coverage'])}, confidence {top['confidence']}"
                   + (" (row is provisional, so confidence is capped at medium)" if top["status"] == "provisional" else ""), "ok")
        elif result["outcome"] == "unknown":
            banner(f"Diagnosis: Unknown - something changed, but no signature scores at or above "
                   f"{service.fmt(result['threshold'])}. When the cause is known, save it below as a new signature.", "warn")
        else:
            banner("No fault found - no signal group moved.", "info")

        ns = case.get("notes_structured") or {}
        if case["notes"]:
            with ui.expansion("Alert / notes").classes("w-full"):
                ui.label(case["notes"]).style("white-space: pre-wrap")
                table([{"Reported symptom": ns.get("reported_symptom", ""), "Time": ns.get("time", ""),
                        "Already checked": ns.get("already_checked", "")}])
                caption(f"Structured by: {ns.get('source', '')}")

        # ---------------- findings
        h3("Findings (what changed)")
        caption("Baselines: " + meta.get("method", "")
                + (f" Trip recorded at {meta['trip_time']}." if meta.get("trip_time") else ""))
        table(service.findings_table(findings))
        if meta.get("missing"):
            caption("No data for: " + "; ".join(class_signals[s]["label"] for s in meta["missing"] if s in class_signals))

        csv_path = C.resolve_path(CFG["app"]["case_csv_dir"]) / case["csv_file"] if case["csv_file"] else None
        if csv_path and csv_path.exists():
            df, _ = M.load_csv(csv_path.read_bytes())
            resolved, _ = M.resolve_mapping(case["mapping"], class_signals)
            moved_ids = [s for s, f in findings.items() if f["direction"] != "flat"]
            flat_ids = [s for s in findings if s not in moved_ids]
            caption("Red dashed line = onset. Black dashed line = trip. Grey lines = members that did not move.")
            with ui.grid(columns=2 if len(moved_ids) > 1 else 1).classes("w-full"):
                for sig_id in moved_ids:
                    fig = plot_signal(df, sig_id, class_signals[sig_id], resolved, findings[sig_id], meta.get("trip_time"))
                    if fig is not None:
                        ui.plotly(fig).classes("w-full")
            if flat_ids:
                with ui.expansion("Plots of signal groups that did not move").classes("w-full"):
                    def show_flat(e) -> None:
                        holder.clear()
                        fig = plot_signal(df, e.value, class_signals[e.value], resolved, findings[e.value], meta.get("trip_time"))
                        if fig is not None:
                            with holder:
                                ui.plotly(fig).classes("w-full")
                    ui.select({s: class_signals[s]["label"] for s in flat_ids}, label="Signal group",
                              on_change=show_flat).classes("w-96")
                    holder = ui.column().classes("w-full")
            members = [dict(m, group=class_signals[s]["label"]) for s in moved_ids for m in findings[s].get("members", [])]
            if members:
                with ui.expansion("Probe-by-probe detail").classes("w-full"):
                    table([{"Group": m["group"], "Column": m["column"], "Direction": m["direction"],
                            "Change": f"{m['size']:+.1f}" if m["direction"] != "flat" else "",
                            "Against group median now": f"{m['vs_group_median']:+.1f}",
                            "Against neighbours now": f"{m['vs_neighbours']:+.1f}" if "vs_neighbours" in m else "",
                            "Onset": m["onset"] or "", "Time": m["onset_time"] or "", "Flagged by": m["basis"]}
                           for m in members])
        else:
            caption("The CSV copy for this case is not available, so no plots are shown.")

        # ---------------- scoring
        h3("Scoring against the signature matrix")
        if not result["ranking"]:
            ui.label(f"The matrix has no applicable signatures for {class_label(cls_id)} yet.")
        else:
            table(service.ranking_table(result))
            caption("score = (matched - contradicted) / observable weight, floor 0. coverage = observable weight / "
                    "total row weight. Weights: " + ", ".join(f"{k} {v}" for k, v in CFG["scoring"]["weights"].items())
                    + f". Below {service.fmt(result['threshold'])} = no match.")
            for r in result["ranking"]:
                title = (f"{r['id']} {r['name']} - score {service.fmt(r['score'])}, coverage {service.fmt(r['coverage'])}"
                         + (f" - {r['zero_reason']}" if r["zero_reason"] else ""))
                with ui.expansion(title).classes("w-full"):
                    table(service.cell_table(r, class_signals))
                    caption(f"matched weight {service.fmt(r['matched_weight'])}, contradicted weight "
                            f"{service.fmt(r['contradicted_weight'])}, observable weight "
                            f"{service.fmt(r['observable_weight'])}, total row weight {service.fmt(r['total_weight'])}")
                    full = STORE.get_row(r["id"]) or {}
                    for label, key in (("Rivals", "rivals"), ("Separating check", "separating_check"),
                                       ("Action", "action"), ("Ruled out by", "ruled_out_by")):
                        if full.get(key):
                            ui.label(f"{label}: {full[key]}")
        if result["not_applicable"]:
            caption("Not scored because they do not apply to this combustor / fuel: " + ", ".join(result["not_applicable"]))

        # ---------------- narrative
        h3("Case narrative")
        ledger = service.build_ledger(case, findings, meta, result, {r["id"]: r for r in rows}, ns)
        text = ui.label(llm.template_narrative(ledger)).style("white-space: pre-wrap").classes("w-full")
        source = ui.label("Written by: fixed template (LLM off)").classes("text-caption text-grey-8")
        if CFG["llm"].get("enabled"):
            source.set_text("Written by: fixed template - asking the local LLM ...")

            async def ask() -> None:
                t, s = await run.io_bound(llm.narrative, CFG["llm"], ledger)
                text.set_text(t)
                source.set_text(f"Written by: {s}")
            ui.timer(0.2, ask, once=True)
        with ui.expansion("Evidence ledger (everything the narrative is allowed to use)").classes("w-full"):
            ui.label(llm.ledger_text(ledger)).style("white-space: pre-wrap; font-family: monospace; font-size: 12px")

        # ---------------- save as new signature
        h3("Save as new signature")
        with ui.expansion("Build a signature row from this case", value=result["outcome"] == "unknown").classes("w-full"):
            if not any(f["direction"] != "flat" for f in findings.values()):
                ui.label("Nothing moved in this case, so there is nothing to build a signature from.")
            else:
                ui.label("The draft below is pre-filled from the findings of this case. You decide what the signature "
                         "is: name it, set each cell's strength, delete coincidental cells, add 'expected flat' cells, "
                         "rivals, the separating check and the action.")
                draft = MX.draft_row_from_findings(findings, cls_id, case["id"])
                draft["id"] = MX.next_id(cls_id, [r["id"] for r in rows])
                row_editor(draft, cls_id, findings, True, reload)

        # ---------------- close case
        h3("Close case")
        with ui.expansion("Record the confirmed cause").classes("w-full"):
            class_rows = {r["id"]: f"{r['id']} {r['name']}" for r in rows if r["machine_class"] == cls_id}
            choices = {NONE: "(none of the stored signatures)", **class_rows}
            default = case.get("confirmed_signature_id") or (result["top_id"] if result["outcome"] == "match" else None)
            w_sig = ui.select(choices, label="Confirmed signature", value=default if default in choices else NONE).classes("w-96")
            w_cause = ui.textarea("Confirmed cause (what was actually found)", value=case["confirmed_cause"]) \
                .classes("w-full").props("autogrow outlined")

            def close() -> None:
                if not (w_cause.value or "").strip():
                    ui.notify("Please write the confirmed cause.", type="negative")
                    return
                service.close_case(STORE, case["id"], w_cause.value.strip(), None if w_sig.value == NONE else w_sig.value)
                state["flash"] = f"Case {case['id']} closed. It is stored with its findings."
                reload()
            ui.button("Close case", on_click=close).props("color=primary")

        def delete() -> None:
            STORE.delete_case(case["id"])
            state["case_id"] = None
            reload()
        ui.button("Delete this case", on_click=lambda: confirm(f"Delete case {case['id']}?", delete)) \
            .props("flat color=negative no-caps").classes("q-mt-md")

    # =========================================================================
    # page: matrix
    # =========================================================================
    def page_matrix() -> None:
        h2("Signature matrix")
        caption("One table per machine class. Rows come only from what you save from cases, type in here, or import.")
        show_changes()
        all_rows = STORE.list_rows()
        suggestions = service.strength_suggestions(STORE, CFG)
        with ui.tabs().props("align=left no-caps") as tabs:
            tab_of = {c: ui.tab(c, label=f"{class_label(c)} ({sum(1 for r in all_rows if r['machine_class'] == c)})")
                      for c in CLASS_IDS}
        current = state.get("matrix_tab") if state.get("matrix_tab") in CLASS_IDS else CLASS_IDS[0]
        with ui.tab_panels(tabs, value=tab_of[current], on_change=lambda e: state.update(matrix_tab=e.value)).classes("w-full"):
            for cls_id in CLASS_IDS:
                with ui.tab_panel(tab_of[cls_id]):
                    class_signals = SIGNALS[cls_id]["signals"]
                    rows = [r for r in all_rows if r["machine_class"] == cls_id]
                    if not rows:
                        banner("This table is empty. Analyse a case, then use 'Save as new signature'.", "info")
                    else:
                        lines = []
                        for r in rows:
                            line = {"ID": r["id"], "Name": r["name"], "Status": r["status"], "Source": r["source"],
                                    "Confirmed cases": r["confirmed_cases"], "Onset": r["onset"],
                                    "Applies to": f"combustor {r['applies_combustor']}; fuel {r['applies_fuel']}"}
                            for s in class_signals:
                                line[s] = matrix_io.cell_to_text(r["cells"][s]) if s in r["cells"] else ""
                            line.update({"Ruled out by": r["ruled_out_by"], "Rivals": r["rivals"],
                                         "Separating check": r["separating_check"], "Action": r["action"]})
                            lines.append(line)
                        table(lines, wrap=False, wide=("Separating check", "Action"))
                        caption("Scroll the table sideways to see every signal group and the text fields.")
                        for pair in MX.near_identical(rows, CFG["matrix"]["near_identical_similarity"]):
                            banner(f"Rows {pair['a']} and {pair['b']} have near-identical cells "
                                   f"({service.fmt(pair['similarity'])} the same). "
                                   + ("Please add a separating check to both, or a cell that tells them apart."
                                      if pair["needs_separating_check"] else "Both have a separating check."), "warn")
                        for rid, sug in suggestions.items():
                            if any(r["id"] == rid for r in rows):
                                banner(f"Suggested strength changes for {rid}, from its confirmed cases "
                                       "(nothing is changed automatically):", "info")
                                table([{"Signal group": s["signal"], "Now": s["current"], "Suggested": s["suggested"],
                                        "Why": s["why"]} for s in sug])

                    new_key = "(new blank row)"
                    choices = ["(choose)", new_key] + [r["id"] for r in rows]
                    pick = state["edit"].get(cls_id, "(choose)")
                    if pick not in choices:
                        pick = "(choose)"

                    def picked(e, cls_id=cls_id) -> None:
                        state["edit"][cls_id] = e.value
                        state["matrix_tab"] = cls_id
                        content.refresh()

                    def saved(cls_id=cls_id) -> None:
                        state["edit"][cls_id] = "(choose)"
                        state["matrix_tab"] = cls_id
                        reload()
                    ui.select(choices, label="Edit a row", value=pick, on_change=picked).classes("w-72")
                    if pick == new_key:
                        row_editor(MX.new_row(cls_id, MX.next_id(cls_id, [r["id"] for r in all_rows])), cls_id, None, True, saved)
                    elif pick != "(choose)":
                        row_editor(STORE.get_row(pick), cls_id, None, False, saved)

                        def delete(pick=pick, cls_id=cls_id) -> None:
                            state["changes"] = service.delete_row(STORE, pick, CFG)
                            state["flash"] = f"Signature {pick} deleted."
                            saved(cls_id)
                        ui.button(f"Delete row {pick}", on_click=lambda pick=pick, delete=delete:
                                  confirm(f"Delete signature {pick}?", delete)).props("flat color=negative no-caps")

    # =========================================================================
    # page: import / export
    # =========================================================================
    def page_io() -> None:
        h2("Import / export the matrix (.xlsx)")
        show_changes()
        rows = STORE.list_rows()
        h3("Export")
        ui.label(f"{len(rows)} signature(s) in the matrix. One sheet per machine class, same fields as the in-app editor.")
        ui.button("Download signature_matrix.xlsx", icon="download",
                  on_click=lambda: ui.download(matrix_io.export_matrix(STORE.list_rows(), SIGNALS), "signature_matrix.xlsx")) \
            .props("color=primary no-caps")

        h3("Import")
        ui.label("Use the same layout as the export (export first to get a template). The whole file is checked "
                 "before anything is changed.")

        def mode_changed(e) -> None:
            state["import_mode"] = e.value
            checked.refresh()
        ui.radio({"merge": "Merge: add new rows, update rows with the same ID",
                  "replace": "Replace: the file becomes the whole matrix"},
                 value=state["import_mode"], on_change=mode_changed)

        async def uploaded(e) -> None:
            state["import"] = await e.file.read()
            checked.refresh()
        ui.upload(label="Choose an .xlsx file", auto_upload=True, on_upload=uploaded) \
            .props("accept=.xlsx flat bordered").classes("w-96")

        @ui.refreshable
        def checked() -> None:
            if not state["import"]:
                return
            merge = state["import_mode"] == "merge"
            new_rows, errors = matrix_io.import_matrix(
                state["import"], SIGNALS, OPTIONS,
                existing_ids={r["id"] for r in STORE.list_rows()} if merge else set(), case_ids=STORE.case_ids())
            if errors:
                banner(f"The file was rejected. Nothing was imported. {len(errors)} problem(s):", "bad")
                for e in errors:
                    ui.label("- " + e)
                return
            n_ref = sum(1 for r in new_rows if r["source"] == "reference")
            banner(f"The file is valid: {len(new_rows)} row(s); {n_ref} without a stored case will be marked 'reference'.", "ok")

            def do_import() -> None:
                if merge:
                    for r in new_rows:
                        STORE.upsert_row(r)
                else:
                    STORE.replace_matrix(new_rows)
                state["changes"] = service.rescore_all(STORE, CFG)
                state["flash"] = f"Imported {len(new_rows)} row(s)."
                state["import"] = None
                reload()
            ui.button(f"Import {len(new_rows)} row(s)", on_click=do_import).props("color=primary no-caps")
        checked()

    # =========================================================================
    # page: help
    # =========================================================================
    def page_help() -> None:
        h2("Help")
        h3("Demo script")
        for line in [
            "1. New case - pick heavy_duty_nozzle_restriction_v1.csv, confirm the dropdowns and the mapping, press 'Analyse and store the case'.",
            "2. The result is Unknown (the matrix is empty). Look at the findings and plots.",
            "3. Under 'Build a signature row from this case': name it, set the main cell to strong, set the signal groups that should stay still (for example trip and load) to flat, fill in action and separating check, save.",
            "4. New case - pick heavy_duty_nozzle_restriction_v2.csv (different probes, size and time). It is now recognised.",
            "5. Try another fault's file: it stays Unknown until you build its row.",
            "6. 'Close case' records the confirmed cause. 'Signature matrix' shows the table; 'Import / export' writes it to Excel.",
        ]:
            ui.label(line)
        h3("Scoring")
        for line in [
            "Weights: strong 3, normal 2, sometimes 1, flat 2 (config.yaml).",
            "matched = the finding agrees with the cell. contradicted = opposite direction, movement where the cell says flat, or a different named pattern in place of the expected one. A 'sometimes' cell is never contradicted.",
            "A signal with no data is left out of both sums.",
            "score = (matched - contradicted) / observable weight, never below 0. coverage = observable weight / total row weight.",
            "Score is 0 if a 'ruled out by' condition is met, if a strong cell is contradicted, or if none of the row's expected symptoms is present.",
            "Confidence high needs score >= 0.7 and coverage >= 0.6; provisional rows are capped at medium.",
        ]:
            ui.label("- " + line)
        h3("Named patterns")
        table([{"Pattern": k, "Meaning": v} for k, v in C.PATTERN_HELP.items()])
        h3("Start again")
        ui.label("Deletes all cases, the whole matrix and the remembered mappings.")

        def wipe() -> None:
            for c in STORE.list_cases():
                STORE.delete_case(c["id"])
            STORE.replace_matrix([])
            STORE.db.execute("DELETE FROM tag_mappings")
            STORE.db.commit()
            state["flash"] = "Everything was deleted. The matrix is empty again."
            go("Signature matrix")
        ui.button("Delete all cases and signatures", on_click=lambda: confirm("Delete everything?", wipe)) \
            .props("color=negative no-caps")

    # ---------------- main area
    @ui.refreshable
    def content() -> None:
        with ui.column().classes("w-full q-pa-md").style("max-width: 1500px; margin: 0 auto"):
            {"New case": page_new_case, "Cases": page_cases, "Signature matrix": page_matrix,
             "Import / export": page_io, "Help": page_help}[state["page"]]()
    content()


if __name__ in {"__main__", "__mp_main__"}:
    ui.run(host="127.0.0.1", port=int(CFG["app"].get("port", 8080)), title=TITLE, reload=False,
           show="--no-browser" not in sys.argv)
