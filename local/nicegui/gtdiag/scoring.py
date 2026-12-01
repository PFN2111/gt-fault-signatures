"""Scores findings against signature rows. Pure functions, no I/O.

weights: strong 3, normal 2, sometimes 1, flat 2 (from config.yaml)
matched      = finding agrees with the cell
contradicted = opposite direction, or movement where the cell says flat,
               or (pattern cells) a different named pattern in place of the expected one.
               A "sometimes" cell is never contradicted.
missing      = signal not in the data: left out of both sums
score        = (matched - contradicted) / observable weight, floor 0
coverage     = observable weight / total row weight
score is set to 0 when: a "ruled out by" condition is met, a strong cell is
contradicted, or none of the row's expected symptoms (non-flat cells) is present.
"""
from __future__ import annotations


def cell_weight(cell: dict, weights: dict) -> float:
    if cell["expect"] == "flat":
        return float(weights["flat"])
    return float(weights[cell.get("strength", "normal")])


def cell_status(cell: dict, finding: dict | None) -> str:
    """matched / contradicted / not seen / missing for one cell."""
    if finding is None:
        return "missing"
    expect, strength = cell["expect"], cell.get("strength", "normal")
    direction = finding["direction"]
    if expect == "flat":
        status = "matched" if direction == "flat" else "contradicted"
    elif expect in ("up", "down"):
        if direction == expect:
            status = "matched"
        elif direction == "flat":
            status = "not seen"
        else:
            status = "contradicted"
    elif expect.startswith("pattern:"):
        name = expect.split(":", 1)[1]
        patterns = finding.get("patterns", [])
        if name in patterns:
            status = "matched"
        elif patterns:
            status = "contradicted"
        else:
            status = "not seen"
    else:
        status = "not seen"
    if status == "contradicted" and strength == "sometimes":
        status = "not seen"
    return status


def describe_finding(finding: dict | None) -> str:
    if finding is None:
        return "no data"
    if finding["direction"] == "flat":
        return "flat"
    txt = finding["direction"]
    if finding.get("patterns"):
        txt += " [" + ", ".join(finding["patterns"]) + "]"
    if finding.get("onset"):
        txt += f" ({finding['onset']})"
    return txt


def parse_ruled_out(text: str) -> list[tuple[str, str]]:
    """'trip:up; exhaust_spread:onset:step' -> [(signal, condition), ...]"""
    terms = []
    for part in (text or "").replace("\n", ";").split(";"):
        part = part.strip()
        if not part:
            continue
        if ":" not in part:
            raise ValueError(f"'{part}' is not of the form signal:condition")
        sig, cond = part.split(":", 1)
        terms.append((sig.strip(), cond.strip()))
    return terms


def ruled_out_hit(cond: str, finding: dict | None) -> bool:
    if finding is None:
        return False
    if cond in ("up", "down", "flat"):
        return finding["direction"] == cond
    if cond.startswith("pattern:"):
        return cond.split(":", 1)[1] in finding.get("patterns", [])
    if cond.startswith("onset:"):
        return finding["direction"] != "flat" and finding.get("onset") == cond.split(":", 1)[1]
    return False


def applies(row: dict, combustor: str, fuel: str) -> bool:
    """A row applies unless the case's known configuration is outside the row's list."""
    for field, value in (("applies_combustor", combustor), ("applies_fuel", fuel)):
        allowed = [a.strip() for a in (row.get(field) or "any").split(",") if a.strip()]
        if "any" in allowed or not allowed or value in ("not_specified", "", None):
            continue
        if value not in allowed:
            return False
    return True


def score_row(row: dict, findings: dict, scoring_cfg: dict) -> dict:
    weights = scoring_cfg["weights"]
    cells_out = []
    matched = contradicted = observable = total = 0.0
    strong_contradicted, positive_matched = [], False
    for signal, cell in row["cells"].items():
        w = cell_weight(cell, weights)
        finding = findings.get(signal)
        status = cell_status(cell, finding)
        total += w
        if status != "missing":
            observable += w
            if status == "matched":
                matched += w
                if cell["expect"] != "flat":
                    positive_matched = True
            elif status == "contradicted":
                contradicted += w
                if cell.get("strength", "normal") == "strong":
                    strong_contradicted.append(signal)
        cells_out.append({"signal": signal, "expect": cell["expect"], "strength": cell.get("strength", "normal"),
                          "weight": w, "status": status, "found": describe_finding(finding)})

    score = max(0.0, (matched - contradicted) / observable) if observable > 0 else 0.0
    coverage = observable / total if total > 0 else 0.0

    hits = []
    try:
        terms = parse_ruled_out(row.get("ruled_out_by", ""))
    except ValueError:
        terms = []
    for sig, cond in terms:
        if ruled_out_hit(cond, findings.get(sig)):
            hits.append(f"{sig}:{cond}")

    zero_reason = ""
    if hits:
        zero_reason = "ruled out by " + ", ".join(hits)
    elif strong_contradicted:
        zero_reason = "strong cell contradicted: " + ", ".join(strong_contradicted)
    elif not positive_matched:
        zero_reason = "none of the expected symptoms is present"
    if zero_reason:
        score = 0.0

    threshold = scoring_cfg["unknown_threshold"]
    if score < threshold:
        confidence = "none"
    elif score >= scoring_cfg["high_score"] and coverage >= scoring_cfg["high_coverage"]:
        confidence = "medium" if row.get("status") == "provisional" else "high"
    else:
        confidence = "medium"

    return {"id": row["id"], "name": row["name"], "status": row.get("status", "provisional"),
            "score": score, "coverage": coverage, "confidence": confidence,
            "matched_weight": matched, "contradicted_weight": contradicted,
            "observable_weight": observable, "total_weight": total,
            "zero_reason": zero_reason, "ruled_out_hits": hits, "cells": cells_out}


def diagnose(findings: dict, rows: list[dict], machine_class: str, combustor: str, fuel: str,
             scoring_cfg: dict) -> dict:
    """Rank all applicable rows of this class.

    outcome: "no_fault" (nothing moved), "match" (top row at or above the
    threshold) or "unknown".
    """
    ranking, not_applicable = [], []
    for row in rows:
        if row["machine_class"] != machine_class:
            continue
        if not applies(row, combustor, fuel):
            not_applicable.append(row["id"])
            continue
        ranking.append(score_row(row, findings, scoring_cfg))
    ranking.sort(key=lambda r: (-r["score"], -r["coverage"], r["id"]))
    anything_moved = any(f["direction"] != "flat" for f in findings.values())
    threshold = scoring_cfg["unknown_threshold"]
    if not anything_moved:
        outcome, top = "no_fault", None
    elif ranking and ranking[0]["score"] >= threshold:
        outcome, top = "match", ranking[0]["id"]
    else:
        outcome, top = "unknown", None
    return {"outcome": outcome, "top_id": top, "threshold": threshold,
            "ranking": ranking, "not_applicable": not_applicable}


def outcome_label(result: dict) -> str:
    if result["outcome"] == "no_fault":
        return "No fault found"
    if result["outcome"] == "unknown":
        return "Unknown"
    top = result["ranking"][0]
    return f"{top['id']} {top['name']}"
