"""Ties the pieces together: analyse a CSV, score it, build display tables and
the evidence ledger, re-score stored cases after a matrix change."""
from __future__ import annotations

from . import findings as F
from . import mapping as M
from . import matrix as MX
from . import scoring as S


def fmt(x: float) -> str:
    """The one place numbers shown for scores and coverage are formatted."""
    return f"{x:.2f}"


def analyse_frame(df, mapping: dict, machine_class: str, signals: dict, cfg: dict) -> dict:
    """Findings for one CSV. Returns {"findings", "meta", "problems"}."""
    class_signals = signals[machine_class]["signals"]
    resolved, problems = M.resolve_mapping(mapping, class_signals)
    res = F.analyse(df, resolved, class_signals, cfg["detection"])
    res["problems"] = problems
    res["meta"]["missing"] = [s for s in class_signals if s not in res["findings"]]
    return res


def auto_analyse(df, machine_class: str, signals: dict, cfg: dict, remembered: dict | None = None) -> dict:
    """Analyse using the guessed mapping (used by tests and the demo)."""
    mp = M.guess_mapping(list(df.columns), signals[machine_class]["signals"], remembered)
    return analyse_frame(df, mp, machine_class, signals, cfg)


def diagnose(findings: dict, rows: list[dict], machine_class: str, combustor: str, fuel: str, cfg: dict) -> dict:
    return S.diagnose(findings, rows, machine_class, combustor, fuel, cfg["scoring"])


# --------------------------------------------------------------------------
# display tables (the UI shows exactly these)
# --------------------------------------------------------------------------
def findings_table(findings: dict) -> list[dict]:
    rows = []
    for f in findings.values():
        moved = f["direction"] != "flat"
        rows.append({
            "Signal group": f["label"],
            "Direction": f["direction"],
            "Size": f"{f['size']:+.2f} {f['unit']}".strip() if moved else "",
            "Onset": f["onset"] or "",
            "Time": f["onset_time"] or "",
            "Named patterns": ", ".join(f["patterns"]),
            "Baseline used": f["basis"],
            "Detail": f["detail"],
        })
    return rows


def ranking_table(result: dict) -> list[dict]:
    rows = []
    for r in result["ranking"]:
        rows.append({
            "ID": r["id"],
            "Signature": r["name"],
            "Score": fmt(r["score"]),
            "Coverage": fmt(r["coverage"]),
            "Confidence": r["confidence"],
            "Status": r["status"],
            "Matched": ", ".join(c["signal"] for c in r["cells"] if c["status"] == "matched"),
            "Contradicted": ", ".join(c["signal"] for c in r["cells"] if c["status"] == "contradicted"),
            "Note": r["zero_reason"],
        })
    return rows


def cell_table(row_score: dict, class_signals: dict) -> list[dict]:
    return [{
        "Signal group": class_signals.get(c["signal"], {}).get("label", c["signal"]),
        "Row expects": c["expect"],
        "Strength": c["strength"],
        "Weight": fmt(c["weight"]),
        "Found in this case": c["found"],
        "Result": c["status"],
    } for c in row_score["cells"]]


# --------------------------------------------------------------------------
# evidence ledger (the only thing the optional LLM is given)
# --------------------------------------------------------------------------
def build_ledger(case: dict, findings: dict, meta: dict, result: dict, rows_by_id: dict,
                 notes_structured: dict | None = None) -> dict:
    changed, unchanged = [], []
    for f in findings.values():
        if f["direction"] == "flat":
            unchanged.append(f["label"])
        else:
            changed.append({"signal_group": f["label"], "direction": f["direction"],
                            "size": f"{f['size']:+.2f}", "unit": f["unit"], "onset": f["onset"],
                            "onset_time": f["onset_time"], "named_patterns": f["patterns"],
                            "baseline_used": f["basis"], "detail": f["detail"]})
    ranking = []
    for r in result["ranking"][:3]:
        row = rows_by_id.get(r["id"], {})
        ranking.append({"id": r["id"], "name": r["name"], "row_status": r["status"],
                        "score": fmt(r["score"]), "coverage": fmt(r["coverage"]), "confidence": r["confidence"],
                        "matched": [c["signal"] for c in r["cells"] if c["status"] == "matched"],
                        "contradicted": [c["signal"] for c in r["cells"] if c["status"] == "contradicted"],
                        "not_seen": [c["signal"] for c in r["cells"] if c["status"] == "not seen"],
                        "no_data": [c["signal"] for c in r["cells"] if c["status"] == "missing"],
                        "note": r["zero_reason"],
                        "rivals": row.get("rivals", ""), "separating_check": row.get("separating_check", ""),
                        "action": row.get("action", "")})
    return {
        "case": {"name": case.get("name", ""), "machine_class": case.get("machine_class", ""),
                 "combustor": case.get("combustor", ""), "fuel": case.get("fuel", ""),
                 "window_start": meta.get("start"), "window_end": meta.get("end"),
                 "trip_time": meta.get("trip_time")},
        "notes": notes_structured or {},
        "changed_count": len(changed),
        "changed": changed,
        "unchanged": unchanged,
        "no_data": meta.get("missing", []),
        "outcome": S.outcome_label(result),
        "outcome_code": result["outcome"],
        "threshold": fmt(result["threshold"]),
        "signatures_scored": len(result["ranking"]),
        "ranking": ranking,
    }


# --------------------------------------------------------------------------
# matrix changes
# --------------------------------------------------------------------------
def rescore_all(store, cfg: dict) -> list[dict]:
    """Re-score every stored case against the current matrix.

    Returns the cases whose top answer changed: [{case_id, name, before, after}].
    """
    rows = store.list_rows()
    changed = []
    for case in store.list_cases():
        result = diagnose(case["findings"], rows, case["machine_class"], case["combustor"], case["fuel"], cfg)
        before, after = case["top_label"], S.outcome_label(result)
        store.update_case_result(case["id"], result, after)
        if before != after:
            changed.append({"case_id": case["id"], "name": case["name"], "before": before, "after": after})
    return changed


def save_row(store, row: dict, cfg: dict) -> list[dict]:
    store.upsert_row(row)
    return rescore_all(store, cfg)


def delete_row(store, row_id: str, cfg: dict) -> list[dict]:
    store.delete_row(row_id)
    for other in store.list_rows():
        ids = MX.split_ids(other.get("rivals", ""))
        if row_id in ids:
            other["rivals"] = ", ".join(i for i in ids if i != row_id)
            store.upsert_row(other)
    return rescore_all(store, cfg)


def close_case(store, case_id: int, confirmed_cause: str, signature_id: str | None) -> None:
    """Record the confirmed cause; count it on the signature if one is named."""
    case = store.get_case(case_id)
    previous = case.get("confirmed_signature_id") if case["status"] == "closed" else None
    store.close_case(case_id, confirmed_cause, signature_id)
    for rid, delta in ((previous, -1), (signature_id, +1)):
        if rid:
            row = store.get_row(rid)
            if row:
                row["confirmed_cases"] = max(0, int(row["confirmed_cases"]) + delta)
                store.upsert_row(row)


def strength_suggestions(store, cfg: dict) -> dict:
    """{row_id: [suggestions]} for rows with enough confirmed cases."""
    out = {}
    cases = [c for c in store.list_cases() if c["status"] == "closed" and c.get("confirmed_signature_id")]
    for row in store.list_rows():
        confirmed = [c["findings"] for c in cases if c["confirmed_signature_id"] == row["id"]]
        sug = MX.suggest_strengths(row, confirmed, cfg["matrix"]["suggest_min_cases"])
        if sug:
            out[row["id"]] = sug
    return out
