"""Findings engine: what changed, in which direction, how much, how and when.

Needs no signature matrix and no per-unit history. Two kinds of evidence:

a. Relative checks that need no baseline: each ring probe against the ring
   median and its neighbours, feedback against demand, one peer against the
   others, and step / ramp detection inside the window.
b. Self-baseline: the earliest stable part of the same CSV. A signal has moved
   when it deviates more than k residual standard deviations for a sustained
   time (k and duration are in config.yaml).

Every finding carries a "basis" text saying which of these was used.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


# --------------------------------------------------------------------------
# single series
# --------------------------------------------------------------------------
def _robust_sigma(seg: np.ndarray) -> float:
    med = np.median(seg)
    mad = np.median(np.abs(seg - med))
    sigma = 1.4826 * mad
    if sigma <= 0:
        sigma = float(np.std(seg))
    return float(sigma)


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """(start, end_inclusive) of each run of True."""
    if not mask.any():
        return []
    d = np.diff(mask.astype(np.int8))
    starts = list(np.where(d == 1)[0] + 1)
    ends = list(np.where(d == -1)[0])
    if mask[0]:
        starts.insert(0, 0)
    if mask[-1]:
        ends.append(len(mask) - 1)
    return list(zip(starts, ends))


def _fmt_time(ts) -> str:
    return pd.Timestamp(ts).strftime("%Y-%m-%d %H:%M:%S")


def analyse_series(times: pd.DatetimeIndex, x: np.ndarray, det: dict, dt_s: float,
                   min_change: float = 0.0, total_n: int | None = None) -> dict:
    """Self-baseline change detection on one series.

    Returns a dict: moved, direction, size, onset, onset_time, sigma,
    baseline_start, baseline_end, baseline_stable, note.
    """
    x = np.asarray(x, dtype=float)
    n = len(x)
    total_n = total_n or n
    out = {"moved": False, "direction": "flat", "size": 0.0, "onset": None, "onset_time": None,
           "sigma": 0.0, "baseline_start": None, "baseline_end": None, "baseline_stable": True, "note": ""}
    if n < 10:
        out["note"] = "too few samples"
        return out

    # ---- choose the earliest stable baseline window
    B = max(int(det["baseline_min_samples"]), int(det["baseline_fraction"] * total_n))
    B = max(5, min(B, n // 2))
    step = max(1, B // 2)
    chosen, stable = 0, False
    for s in range(0, max(1, n // 2 - B + 1), step):
        seg = x[s:s + B]
        sig = _robust_sigma(seg)
        half = B // 2
        trend = abs(np.median(seg[half:]) - np.median(seg[:half]))
        if trend <= det["baseline_stable_sigmas"] * max(sig, 1e-12):
            chosen, stable = s, True
            break
    seg = x[chosen:chosen + B]
    base = float(np.median(seg))
    sigma = max(_robust_sigma(seg), 1e-9, 1e-6 * abs(base))
    out.update(sigma=sigma, baseline_start=_fmt_time(times[chosen]),
               baseline_end=_fmt_time(times[min(n - 1, chosen + B - 1)]), baseline_stable=stable)

    dev = x - base
    w = max(1, int(det["smooth_samples"]))
    sm = pd.Series(dev).rolling(w, center=True, min_periods=1).median().to_numpy()
    thr = det["k_sigma"] * sigma
    sustain = max(2, int(round(det["sustain_minutes"] * 60.0 / dt_s)))
    end_min = max(1, int(det["end_run_min_samples"]))

    # ---- sustained excursions beyond k sigma
    candidates = []
    for sign in (1, -1):
        for a, b in _runs(sign * sm > thr):
            length = b - a + 1
            reaches_end = b == n - 1
            if length >= sustain or (reaches_end and length >= end_min):
                if reaches_end:
                    tail = dev[max(a, b - sustain + 1): b + 1]
                    level = float(np.median(tail))
                else:
                    level = float(sign * np.max(sign * sm[a:b + 1]))
                candidates.append({"a": a, "b": b, "sign": sign, "level": level, "reaches_end": reaches_end})
    if not candidates:
        return out
    best = max(candidates, key=lambda c: abs(c["level"]))
    if abs(best["level"]) < min_change:
        out["note"] = "change below the configured deadband"
        return out
    sign, L = best["sign"], abs(best["level"])
    first = min((c for c in candidates if c["sign"] == sign), key=lambda c: c["a"])

    # ---- time the onset on the smoothed series (25 % and 75 % of the final level)
    s = sign * sm
    after = np.where(s[first["a"]:best["b"] + 1] >= 0.75 * L)[0]
    i75 = first["a"] + int(after[0]) if len(after) else best["b"]
    before = np.where(s[:i75] <= 0.25 * L)[0]
    i25 = int(before[-1]) if len(before) else 0
    rise = max(1, (i75 - i25) * 2)
    step_max = max(int(round(det["step_max_minutes"] * 60.0 / dt_s)), w + 1)
    if rise <= step_max:
        onset, onset_idx = "step", min(n - 1, i25 + 1)
    else:
        onset_idx = max(0, int(round(i25 - (i75 - i25) / 2.0)))
        whole_file = rise >= det["drift_min_fraction"] * total_n
        onset = "drift" if (whole_file or not stable) else "ramp"
    out.update(moved=True, direction="up" if sign > 0 else "down", size=float(sign * L),
               onset=onset, onset_time=_fmt_time(times[onset_idx]))
    if not best["reaches_end"]:
        out["note"] = "transient: returned towards baseline before the end of the window"
    if not stable:
        out["note"] = (out["note"] + "; " if out["note"] else "") + "no stable baseline found, first part of file used"
    return out


def _baseline_text(res: dict) -> str:
    if not res.get("baseline_start"):
        return "self-baseline not available"
    txt = f"self-baseline {res['baseline_start'][11:16]}-{res['baseline_end'][11:16]}"
    return txt if res.get("baseline_stable", True) else txt + " (not stable)"


def _blank(sig_id: str, sig: dict) -> dict:
    return {"signal": sig_id, "label": sig["label"], "kind": sig["kind"], "unit": sig.get("unit", ""),
            "direction": "flat", "size": 0.0, "onset": None, "onset_time": None, "patterns": [],
            "basis": "", "detail": "", "members": []}


def _sign_word(v: float, up: str = "up", down: str = "down") -> str:
    return up if v > 0 else down


# --------------------------------------------------------------------------
# kinds
# --------------------------------------------------------------------------
def _scalar(sig_id, sig, times, x, det, dt_s) -> dict:
    f = _blank(sig_id, sig)
    res = analyse_series(times, x, det, dt_s, sig.get("min_change", 0.0))
    f["basis"] = _baseline_text(res)
    if res["moved"]:
        f.update(direction=res["direction"], size=res["size"], onset=res["onset"], onset_time=res["onset_time"])
    f["detail"] = res["note"]
    return f


def _flag(sig_id, sig, times, x) -> dict:
    f = _blank(sig_id, sig)
    f["basis"] = "relative: flag state inside the window (no baseline needed)"
    on = np.asarray(x) > 0.5
    if on.any():
        first = int(np.argmax(on))
        f.update(direction="up", size=1.0)
        if first == 0:
            f["detail"] = "flag already set at the start of the file"
        else:
            f.update(onset="step", onset_time=_fmt_time(times[first]))
            f["detail"] = "flag set"
    return f


def _group_members(columns, X, times, det, dt_s, sig, total_n, ring: bool) -> list[dict]:
    """Per-member analysis shared by rings and peers."""
    n, p = X.shape
    b0 = max(5, min(n // 2, max(int(det["baseline_min_samples"]), int(det["baseline_fraction"] * total_n))))
    d = X - np.median(X[:b0], axis=0)            # remove each member's own offset
    r = d - np.median(d, axis=1, keepdims=True)  # remove what the whole group did together
    tail = max(2, min(n, int(round(det["sustain_minutes"] * 60.0 / dt_s))))
    s_end = np.median((X - np.median(X, axis=1, keepdims=True))[-tail:], axis=0)
    members = []
    for i, col in enumerate(columns):
        res = analyse_series(times, r[:, i], det, dt_s, sig.get("min_change", 0.0), total_n)
        m = {"column": col, "position": i + 1, "direction": "flat", "size": 0.0, "onset": None,
             "onset_time": None, "vs_group_median": float(s_end[i]), "basis": "", "_res": res}
        if ring:
            nb = X[:, i] - (X[:, (i - 1) % p] + X[:, (i + 1) % p]) / 2.0
            m["vs_neighbours"] = float(np.median(nb[-tail:]))
        bases = []
        if res["moved"]:
            m.update(direction=res["direction"], size=res["size"], onset=res["onset"], onset_time=res["onset_time"])
            bases.append("self-baseline")
        lim = sig.get("rel_limit")
        if lim is not None and abs(s_end[i]) > lim:
            bases.append("relative")
            if not res["moved"]:
                m.update(direction=_sign_word(s_end[i]), size=float(s_end[i]))
        m["basis"] = " + ".join(bases)
        members.append(m)
    return members


def _clusters(positions: list[int], p: int) -> int:
    """Number of separate arcs formed by 1-based positions on a ring of p."""
    if not positions:
        return 0
    pos = set(positions)
    if len(pos) == p:
        return 1
    return sum(1 for q in pos if ((q - 2) % p) + 1 not in pos)


def _ring(sig_id, sig, times, X, columns, det, dt_s, total_n, window_note) -> dict:
    f = _blank(sig_id, sig)
    members = _group_members(columns, X, times, det, dt_s, sig, total_n, ring=True)
    spread = X.max(axis=1) - X.min(axis=1)
    sres = analyse_series(times, spread, det, dt_s, sig.get("min_change", 0.0), total_n)
    flagged = [m for m in members if m["direction"] != "flat"]
    cold = [m["position"] for m in flagged if m["direction"] == "down"]
    hot = [m["position"] for m in flagged if m["direction"] == "up"]
    p = len(columns)
    for name, pos in (("cold", cold), ("hot", hot)):
        if len(pos) == 1:
            f["patterns"].append(f"{name}_single_probe")
        elif len(pos) > 1:
            f["patterns"].append(f"{name}_sector_adjacent" if _clusters(pos, p) == 1 else f"{name}_scattered_probes")
    if sres["moved"]:
        f.update(direction=sres["direction"], size=sres["size"], onset=sres["onset"], onset_time=sres["onset_time"])
    elif flagged:
        f.update(direction="up", size=float(max(abs(m["size"]) for m in flagged)))
    timed = [m for m in flagged if m["onset"]]
    if timed:
        lead = max(timed, key=lambda m: abs(m["size"]))
        f.update(onset=lead["onset"], onset_time=lead["onset_time"])
    f["basis"] = ("relative: each probe against the ring median and its neighbours; "
                  + _baseline_text(sres) + window_note)
    if flagged:
        parts = [f"{m['column']} {_sign_word(m['size'], 'hot', 'cold')} {m['size']:+.1f}" for m in flagged]
        f["detail"] = f"spread change {f['size']:+.1f}; probes: " + ", ".join(parts)
    else:
        f["detail"] = sres["note"]
    for m in members:
        m.pop("_res", None)
    f["members"] = members
    return f


def _peers(sig_id, sig, times, X, columns, det, dt_s, total_n, window_note) -> dict:
    f = _blank(sig_id, sig)
    members = _group_members(columns, X, times, det, dt_s, sig, total_n, ring=False)
    flagged = [m for m in members if m["direction"] != "flat"]
    base_txt = _baseline_text(members[0]["_res"]) if members else ""
    if len(flagged) == 1:
        f["patterns"].append("one_high_vs_peers" if flagged[0]["direction"] == "up" else "one_low_vs_peers")
    elif len(flagged) > 1:
        f["patterns"].append("several_differ_from_peers")
    if flagged:
        lead = max(flagged, key=lambda m: abs(m["size"]))
        f.update(direction=lead["direction"], size=lead["size"], onset=lead["onset"], onset_time=lead["onset_time"])
        f["detail"] = ", ".join(f"{m['column']} {m['size']:+.1f} against the others" for m in flagged)
    f["basis"] = "relative: each member against the others; " + base_txt + window_note
    for m in members:
        m.pop("_res", None)
    f["members"] = members
    return f


def _pair(sig_id, sig, times, demand, feedback, det, dt_s, total_n, window_note) -> dict:
    f = _blank(sig_id, sig)
    err = np.asarray(feedback, dtype=float) - np.asarray(demand, dtype=float)
    res = analyse_series(times, err, det, dt_s, sig.get("min_change", 0.0), total_n)
    tail = max(2, min(len(err), int(round(det["sustain_minutes"] * 60.0 / dt_s))))
    end_err = float(np.median(err[-tail:]))
    bases = []
    if res["moved"]:
        f.update(direction=res["direction"], size=res["size"], onset=res["onset"], onset_time=res["onset_time"])
        bases.append(_baseline_text(res))
    lim = sig.get("rel_limit")
    if lim is not None and abs(end_err) > lim:
        bases.insert(0, "relative: feedback against demand")
        if not res["moved"]:
            f.update(direction=_sign_word(end_err), size=end_err)
    if f["direction"] != "flat":
        f["patterns"].append("feedback_departs_demand")
        f["detail"] = f"feedback minus demand = {f['size']:+.2f} {sig.get('unit', '')}".strip()
    else:
        bases = ["relative: feedback against demand", _baseline_text(res)]
        f["detail"] = res["note"]
    f["basis"] = "; ".join(bases) + window_note
    return f


# --------------------------------------------------------------------------
# whole case
# --------------------------------------------------------------------------
def analyse(df: pd.DataFrame, resolved: dict, class_signals: dict, det: dict) -> dict:
    """Run every mapped signal group. Returns {"findings": {...}, "meta": {...}}.

    `resolved` comes from mapping.resolve_mapping. Signal groups that are not
    mapped are simply absent from the findings ("missing" for the scorer).
    """
    times = df.index
    n = len(df)
    dts = np.diff(times.values).astype("timedelta64[ms]").astype(float) / 1000.0
    dt_s = float(np.median(dts)) if len(dts) else 1.0
    if not np.isfinite(dt_s) or dt_s <= 0:
        dt_s = 1.0

    # trip: rings, pairs and peers are analysed only up to the trip
    trip_idx, trip_time = None, None
    for sig_id, sig in class_signals.items():
        if sig["kind"] == "flag" and sig.get("role") == "trip" and sig_id in resolved:
            on = df[resolved[sig_id]["columns"][0]].to_numpy() > 0.5
            if on.any():
                idx = int(np.argmax(on))
                if trip_idx is None or idx < trip_idx:
                    trip_idx = idx
    n_end, window_note = n, ""
    if trip_idx is not None:
        trip_time = _fmt_time(times[trip_idx])
        if trip_idx >= max(20, int(det["baseline_min_samples"])):
            n_end = trip_idx
            window_note = f"; analysed up to the trip at {trip_time[11:19]}"
        else:
            window_note = "; trip is too close to the start of the file to analyse the part before it"

    findings: dict[str, dict] = {}
    for sig_id, sig in class_signals.items():
        if sig_id not in resolved:
            continue
        r, kind = resolved[sig_id], sig["kind"]
        if kind == "scalar":
            f = _scalar(sig_id, sig, times, df[r["columns"][0]].to_numpy(), det, dt_s)
        elif kind == "flag":
            f = _flag(sig_id, sig, times, df[r["columns"][0]].to_numpy())
        elif kind == "ring_median":
            f = _scalar(sig_id, sig, times, np.median(df[r["columns"]].to_numpy(dtype=float), axis=1), det, dt_s)
        elif kind == "ring":
            f = _ring(sig_id, sig, times[:n_end], df[r["columns"]].to_numpy(dtype=float)[:n_end],
                      r["columns"], det, dt_s, n, window_note)
        elif kind == "peers":
            f = _peers(sig_id, sig, times[:n_end], df[r["columns"]].to_numpy(dtype=float)[:n_end],
                       r["columns"], det, dt_s, n, window_note)
        elif kind == "pair":
            f = _pair(sig_id, sig, times[:n_end], df[r["demand"]].to_numpy()[:n_end],
                      df[r["feedback"]].to_numpy()[:n_end], det, dt_s, n, window_note)
        else:
            continue
        f["size"] = float(round(f["size"], 4))
        findings[sig_id] = f

    meta = {"start": _fmt_time(times[0]), "end": _fmt_time(times[-1]), "samples": n, "interval_s": dt_s,
            "trip_time": trip_time,
            "method": ("Relative checks first (ring median and neighbours, feedback against demand, peers, "
                       "step/ramp detection); then self-baseline = earliest stable part of this file "
                       f"(k = {det['k_sigma']} sigma for {det['sustain_minutes']} min). "
                       "No fleet or class baseline is used.")}
    return {"findings": findings, "meta": meta}


def moved(findings: dict) -> list[str]:
    return [s for s, f in findings.items() if f["direction"] != "flat"]
