"""Signature rows: drafting from findings, validation, housekeeping checks.

A row is a plain dict:
  id, machine_class, name, applies_combustor, applies_fuel, onset,
  ruled_out_by, rivals, separating_check, action, source, source_case_id,
  status, confirmed_cases, cells {signal: {"expect": ..., "strength": ...}}
"""
from __future__ import annotations

import re

from . import config as C
from .scoring import cell_status, parse_ruled_out

ROW_FIELDS = ["id", "name", "applies_combustor", "applies_fuel", "onset", "ruled_out_by", "rivals",
              "separating_check", "action", "source", "source_case_id", "status", "confirmed_cases"]

CLASS_PREFIX = {"heavy_duty": "HD", "aeroderivative": "AD"}


def new_row(machine_class: str, row_id: str = "", name: str = "") -> dict:
    return {"id": row_id, "machine_class": machine_class, "name": name, "applies_combustor": "any",
            "applies_fuel": "any", "onset": "any", "ruled_out_by": "", "rivals": "", "separating_check": "",
            "action": "", "source": "reference", "source_case_id": None, "status": "provisional",
            "confirmed_cases": 0, "cells": {}}


def next_id(machine_class: str, existing_ids: list[str]) -> str:
    prefix = CLASS_PREFIX.get(machine_class, re.sub(r"[^A-Z]", "", machine_class.upper())[:2] or "X")
    nums = [int(m.group(1)) for i in existing_ids if (m := re.fullmatch(rf"{prefix}-(\d+)", i))]
    return f"{prefix}-{(max(nums) + 1 if nums else 1):03d}"


def draft_row_from_findings(findings: dict, machine_class: str, case_id: int | None = None) -> dict:
    """Pre-fill a draft: one 'normal' cell per signal group that moved.

    Uses the named pattern where there is one, otherwise the direction.
    The engineer edits everything before saving.
    """
    row = new_row(machine_class)
    row["source"] = "from case"
    row["source_case_id"] = case_id
    timed = []
    for signal, f in findings.items():
        if f["direction"] == "flat":
            continue
        expect = f"pattern:{f['patterns'][0]}" if f.get("patterns") else f["direction"]
        row["cells"][signal] = {"expect": expect, "strength": "normal"}
        if f.get("onset") and f.get("onset_time"):
            timed.append((f["onset_time"], f["onset"]))
    if timed:
        row["onset"] = sorted(timed)[0][1]
    return row


def split_ids(text: str) -> list[str]:
    return [t.strip() for t in re.split(r"[,;]", text or "") if t.strip()]


def validate_row(row: dict, class_signals: dict, known_ids: set[str], options: dict | None = None) -> list[str]:
    """Returns a list of problems (empty = fine). known_ids = IDs a rival may refer to."""
    errs = []
    if not str(row.get("id") or "").strip():
        errs.append("ID is empty.")
    if not str(row.get("name") or "").strip():
        errs.append("Name is empty.")
    if row.get("onset") not in C.ONSETS:
        errs.append(f"Onset '{row.get('onset')}' is not one of {', '.join(C.ONSETS)}.")
    if row.get("status") not in C.STATUSES:
        errs.append(f"Status '{row.get('status')}' is not one of {', '.join(C.STATUSES)}.")
    if row.get("source") not in C.SOURCES:
        errs.append(f"Source '{row.get('source')}' is not one of {', '.join(C.SOURCES)}.")
    if options:
        for field, key in (("applies_combustor", "combustor_types"), ("applies_fuel", "fuels")):
            allowed = {o["id"] for o in options[key]} | {"any"}
            for v in split_ids(row.get(field) or "any"):
                if v not in allowed:
                    errs.append(f"{field}: '{v}' is not a known option ({', '.join(sorted(allowed))}).")
    for rid in split_ids(row.get("rivals", "")):
        if rid == row.get("id"):
            errs.append("A row cannot be its own rival.")
        elif rid not in known_ids:
            errs.append(f"Rival ID '{rid}' does not exist.")
    try:
        for sig, cond in parse_ruled_out(row.get("ruled_out_by", "")):
            if sig not in class_signals:
                errs.append(f"Ruled out by: unknown signal '{sig}'.")
            elif not _cond_ok(cond, class_signals[sig]["kind"]):
                errs.append(f"Ruled out by: unknown condition '{cond}' for '{sig}'.")
    except ValueError as exc:
        errs.append(f"Ruled out by: {exc}.")
    if not row.get("cells"):
        errs.append("The row has no cells.")
    for signal, cell in (row.get("cells") or {}).items():
        if signal not in class_signals:
            errs.append(f"Unknown signal column '{signal}'.")
            continue
        if cell.get("expect") not in C.expect_options(class_signals[signal]["kind"]):
            errs.append(f"{signal}: unknown symbol '{cell.get('expect')}'.")
        if cell.get("strength") not in C.STRENGTHS:
            errs.append(f"{signal}: unknown strength '{cell.get('strength')}'.")
    if row.get("cells") and all(c.get("expect") == "flat" for c in row["cells"].values()):
        errs.append("The row needs at least one cell that is not 'flat'.")
    return errs


def _cond_ok(cond: str, kind: str) -> bool:
    if cond in C.expect_options(kind):
        return True
    return cond.startswith("onset:") and cond.split(":", 1)[1] in ("step", "ramp", "drift")


def near_identical(rows: list[dict], threshold: float) -> list[dict]:
    """Pairs of rows in the same class whose cells are (nearly) the same."""
    out = []
    for i, a in enumerate(rows):
        for b in rows[i + 1:]:
            if a["machine_class"] != b["machine_class"]:
                continue
            union = set(a["cells"]) | set(b["cells"])
            if not union:
                continue
            same = sum(1 for s in union
                       if s in a["cells"] and s in b["cells"] and a["cells"][s]["expect"] == b["cells"][s]["expect"])
            sim = same / len(union)
            if sim >= threshold:
                out.append({"a": a["id"], "b": b["id"], "similarity": sim,
                            "needs_separating_check": not (a.get("separating_check") and b.get("separating_check"))})
    return out


def suggest_strengths(row: dict, confirmed_findings: list[dict], min_cases: int) -> list[dict]:
    """After several confirmed cases, suggest strength changes from how often each symptom appeared.

    confirmed_findings: the stored findings of every closed case confirmed as this row.
    Suggestions only - nothing is changed automatically.
    """
    n_cases = len(confirmed_findings)
    if n_cases < min_cases:
        return []
    out = []
    for signal, cell in row["cells"].items():
        statuses = [cell_status({**cell, "strength": "normal"}, f.get(signal)) for f in confirmed_findings]
        seen = [s for s in statuses if s != "missing"]
        if not seen:
            continue
        freq = sum(1 for s in seen if s == "matched") / len(seen)
        if cell["expect"] == "flat":
            if freq < 0.5:
                out.append({"signal": signal, "current": "flat", "suggested": "remove cell",
                            "why": f"stayed flat in only {sum(1 for s in seen if s == 'matched')} of {len(seen)} confirmed cases"})
            continue
        suggested = "strong" if freq >= 0.9 else "normal" if freq >= 0.5 else "sometimes"
        if suggested != cell["strength"]:
            out.append({"signal": signal, "current": cell["strength"], "suggested": suggested,
                        "why": f"seen in {sum(1 for s in seen if s == 'matched')} of {len(seen)} confirmed cases"})
    all_signals = set().union(*[set(f) for f in confirmed_findings]) - set(row["cells"])
    for signal in sorted(all_signals):
        have = [f[signal] for f in confirmed_findings if signal in f]
        movers = [f for f in have if f["direction"] != "flat"]
        if have and len(movers) / len(have) >= 0.9:
            out.append({"signal": signal, "current": "(blank)", "suggested": "add cell",
                        "why": f"moved in {len(movers)} of {len(have)} confirmed cases but is not in the row"})
    return out
