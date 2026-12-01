"""CSV loading, tag mapping guesses and auto-detection of class / combustor / fuel."""
from __future__ import annotations

import io
import re

import pandas as pd

IGNORE = ""


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(name).lower()).strip("_")


def load_csv(source) -> tuple[pd.DataFrame, list[str]]:
    """Read a CSV into a frame indexed by time. Returns (frame, warnings).

    Accepts a path, bytes or a file-like object. Handles comma or semicolon
    separated files (semicolon files are read with decimal commas).
    """
    warnings: list[str] = []
    if isinstance(source, (bytes, bytearray)):
        raw = bytes(source)
    elif hasattr(source, "read"):
        raw = source.read()
        if isinstance(raw, str):
            raw = raw.encode("utf-8")
    else:
        with open(source, "rb") as fh:
            raw = fh.read()
    text = raw.decode("utf-8-sig", errors="replace")
    first = text.splitlines()[0] if text.strip() else ""
    if first.count(";") > first.count(","):
        df = pd.read_csv(io.StringIO(text), sep=";", decimal=",")
    else:
        df = pd.read_csv(io.StringIO(text))
    if df.empty or len(df.columns) < 2:
        raise ValueError("The CSV needs a time column and at least one signal column.")

    time_col = None
    for c in df.columns:
        if any(w in _norm(c) for w in ("timestamp", "time", "date")):
            time_col = c
            break
    if time_col is None:
        time_col = df.columns[0]
    parsed = pd.to_datetime(df[time_col], errors="coerce")
    if parsed.notna().mean() < 0.9:
        num = pd.to_numeric(df[time_col], errors="coerce")
        if num.notna().mean() >= 0.9:
            parsed = pd.Timestamp("2000-01-01") + pd.to_timedelta(num, unit="s")
            warnings.append(f"Column '{time_col}' was read as seconds from the start of the file.")
        else:
            parsed = pd.Timestamp("2000-01-01") + pd.to_timedelta(range(len(df)), unit="s")
            warnings.append("No readable time column found; 1-second spacing was assumed.")
            time_col = None
    if time_col is not None:
        df = df.drop(columns=[time_col])
    df.index = pd.DatetimeIndex(parsed, name="timestamp")
    df = df[df.index.notna()].sort_index()
    for c in df.columns:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    empty = [c for c in df.columns if df[c].notna().sum() == 0]
    if empty:
        warnings.append("Columns with no numbers were dropped: " + ", ".join(map(str, empty)))
        df = df.drop(columns=empty)
    df = df.ffill().bfill()
    df.columns = [str(c) for c in df.columns]
    if len(df) < 20:
        raise ValueError("The CSV has fewer than 20 usable rows; that is too short to analyse.")
    return df, warnings


def target_options(class_signals: dict) -> list[str]:
    """All choices for the mapping dropdown ('' = ignore)."""
    opts = [IGNORE]
    for sig_id, sig in class_signals.items():
        if sig["kind"] == "ring_median":
            continue
        if sig["kind"] == "pair":
            opts += [f"{sig_id}:demand", f"{sig_id}:feedback"]
        else:
            opts.append(sig_id)
    return opts


def guess_mapping(columns: list[str], class_signals: dict, remembered: dict | None = None) -> dict:
    """column -> target. Remembered choices (by exact column name) win over guesses."""
    remembered = remembered or {}
    valid = set(target_options(class_signals))
    out: dict[str, str] = {}
    for col in columns:
        if col in remembered and remembered[col] in valid:
            out[col] = remembered[col]
            continue
        n = _norm(col)
        best, best_len = IGNORE, 0
        for sig_id, sig in class_signals.items():
            for word in sig.get("match", []) or []:
                w = _norm(word)
                if w and w in n and len(w) > best_len:
                    if sig["kind"] == "pair":
                        role = None
                        if any(_norm(x) in n for x in sig.get("demand_match", [])):
                            role = "demand"
                        elif any(_norm(x) in n for x in sig.get("feedback_match", [])):
                            role = "feedback"
                        if role is None:
                            continue
                        best, best_len = f"{sig_id}:{role}", len(w)
                    else:
                        best, best_len = sig_id, len(w)
        out[col] = best
    return out


def _trailing_number(col: str) -> tuple:
    nums = re.findall(r"\d+", col)
    return (int(nums[-1]) if nums else 0, col)


def resolve_mapping(mapping: dict, class_signals: dict) -> tuple[dict, list[str]]:
    """Turn column->target into signal->columns. Returns (resolved, problems)."""
    resolved: dict[str, dict] = {}
    problems: list[str] = []
    by_target: dict[str, list[str]] = {}
    for col, target in mapping.items():
        if target:
            by_target.setdefault(target, []).append(col)
    for sig_id, sig in class_signals.items():
        kind = sig["kind"]
        if kind == "ring_median":
            continue
        if kind == "pair":
            d, f = by_target.get(f"{sig_id}:demand", []), by_target.get(f"{sig_id}:feedback", [])
            if d or f:
                if len(d) == 1 and len(f) == 1:
                    resolved[sig_id] = {"demand": d[0], "feedback": f[0]}
                else:
                    problems.append(f"{sig['label']}: needs exactly one demand and one feedback column; left out.")
            continue
        cols = by_target.get(sig_id, [])
        if not cols:
            continue
        if kind in ("scalar", "flag"):
            if len(cols) > 1:
                problems.append(f"{sig['label']}: more than one column mapped; using '{cols[0]}'.")
            resolved[sig_id] = {"columns": [cols[0]]}
        elif kind == "ring":
            if len(cols) < 4:
                problems.append(f"{sig['label']}: a ring needs at least 4 probes; left out.")
            else:
                resolved[sig_id] = {"columns": sorted(cols, key=_trailing_number)}
        elif kind == "peers":
            if len(cols) < 2:
                problems.append(f"{sig['label']}: needs at least 2 columns; left out.")
            else:
                if len(cols) == 2:
                    problems.append(f"{sig['label']}: with only 2 members the app cannot tell which one moved.")
                resolved[sig_id] = {"columns": sorted(cols)}
    for sig_id, sig in class_signals.items():
        if sig["kind"] == "ring_median" and sig["of"] in resolved:
            resolved[sig_id] = {"columns": resolved[sig["of"]]["columns"]}
    return resolved, problems


def detect_class(columns: list[str], signals: dict) -> tuple[str, dict]:
    """Pick the class whose signal groups are best covered by the column names."""
    scores = {}
    for cls_id, cls in signals.items():
        mp = guess_mapping(columns, cls["signals"])
        hit = {t.split(":")[0] for t in mp.values() if t}
        mappable = [s for s, d in cls["signals"].items() if d["kind"] != "ring_median"]
        # reward signal groups found, and columns explained
        scores[cls_id] = len(hit) / max(1, len(mappable)) + sum(1 for t in mp.values() if t) / max(1, len(columns))
    best = max(scores, key=scores.get)
    return best, scores


def detect_option(columns: list[str], options: list[dict]) -> str:
    """Pick a combustor type or fuel from words in the column names."""
    names = [_norm(c) for c in columns]
    best, best_hits = options[0]["id"], 0
    for opt in options:
        hits = sum(1 for n in names if any(_norm(w) in n for w in opt.get("detect", []) or []))
        if hits > best_hits:
            best, best_hits = opt["id"], hits
    return best
