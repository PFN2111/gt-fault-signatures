"""Synthetic demo data. Invented numbers - NOT real machine behaviour.

Healthy data for each class plus two variants (different location, size,
timing) of six faults. Column names are neutral and plainly labelled.
10-second samples over 4 hours.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

N = 1440          # samples
DT = 10           # seconds
START = "2026-01-05 08:00:00"


def _idx(minutes: float) -> int:
    return int(round(minutes * 60 / DT))


def _noise(rng, sd: float, ar: float = 0.0) -> np.ndarray:
    e = rng.normal(0.0, sd, N)
    if ar <= 0:
        return e
    out = np.zeros(N)
    scale = np.sqrt(1 - ar * ar)
    out[0] = e[0]
    for i in range(1, N):
        out[i] = ar * out[i - 1] + scale * e[i]
    return out


def _ramp(start_min: float, duration_min: float, size: float) -> np.ndarray:
    a, d = _idx(start_min), max(1, _idx(duration_min))
    return size * np.clip((np.arange(N) - a) / d, 0.0, 1.0)


def _step(at_min: float, size: float) -> np.ndarray:
    out = np.zeros(N)
    out[_idx(at_min):] = size
    return out


def _decay(x: np.ndarray, k: int, target: float, tau_s: float) -> None:
    """From sample k on, x decays exponentially from its value at k towards target."""
    t = np.arange(N - k) * DT
    x[k:] = target + (x[k - 1] - target) * np.exp(-t / tau_s) + (x[k:] - x[k:].mean()) * 0.2


# --------------------------------------------------------------------------
def heavy_duty(fault: str = "healthy", variant: int = 1, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(1000 + seed)
    unit = np.random.default_rng(77)          # fixed probe-to-probe offsets of "the unit"
    cols: dict[str, np.ndarray] = {}
    cols["power_mw"] = 150.0 + _noise(rng, 0.25) + _noise(rng, 0.15, 0.8)
    cols["fuel_gas_flow_kg_s"] = 9.50 + _noise(rng, 0.015) + _noise(rng, 0.01, 0.8)
    cols["compressor_discharge_pressure_bar"] = 15.20 + _noise(rng, 0.015) + _noise(rng, 0.01, 0.8)
    common = _noise(rng, 0.8, 0.9)
    offsets = unit.uniform(-8, 8, 18)
    tc = np.stack([590.0 + offsets[i] + common + _noise(rng, 1.0) for i in range(18)], axis=1)
    cols["combustor_pilot_split_pct"] = 12.0 + _noise(rng, 0.05)
    cols["bearing_vibration_mm_s"] = 3.0 + _noise(rng, 0.06) + _noise(rng, 0.04, 0.8)
    trip = np.zeros(N)

    def probes(spec: dict, shape) -> None:
        for probe, size in spec.items():
            tc[:, probe - 1] += shape(size)

    if fault == "nozzle_restriction":
        # adjacent cold sector, ramp
        if variant == 1:
            probes({6: -25, 7: -45, 8: -20}, lambda s: _ramp(70, 60, s))
        else:
            probes({13: -60, 14: -35}, lambda s: _ramp(120, 40, s))
    elif fault == "can_flameout":
        # adjacent sector goes cold in a step, spread trip shortly after
        if variant == 1:
            at, trip_delay_s = 90.0, 80
            probes({3: -180, 4: -120}, lambda s: _step(at, s))
        else:
            at, trip_delay_s = 165.0, 60
            probes({10: -90, 11: -220, 12: -110}, lambda s: _step(at, s))
        k = _idx(at) + trip_delay_s // DT
        trip[k:] = 1
        cols["power_mw"][k:] = np.clip(cols["power_mw"][k - 1] * (1 - (np.arange(N - k) + 1) / 3.0), 0, None) \
            + np.abs(rng.normal(0, 0.02, N - k))
        cols["fuel_gas_flow_kg_s"][k:] = np.abs(rng.normal(0, 0.003, N - k))
        _decay(cols["compressor_discharge_pressure_bar"], k, 1.0, 60)
        _decay(cols["bearing_vibration_mm_s"], k, 0.3, 300)
        end_level = tc[k - 1].mean()
        for i in range(18):
            t = np.arange(N - k) * DT
            tc[k:, i] = 250 + offsets[i] * 0.3 + (end_level - 250) * np.exp(-t / 120.0) + rng.normal(0, 1.0, N - k)
    elif fault == "tc_harness":
        # several probes step at the same moment, in separate fixed positions
        if variant == 1:
            probes({2: -70, 9: -110, 15: -55}, lambda s: _step(50, s))
        else:
            probes({4: -90, 8: -60, 13: -130, 17: -75}, lambda s: _step(140, s))
    elif fault != "healthy":
        raise ValueError(fault)

    for i in range(18):
        cols[f"exhaust_tc_{i + 1:02d}"] = tc[:, i]
    cols["trip_flag"] = trip
    return _frame(cols)


def aeroderivative(fault: str = "healthy", variant: int = 1, seed: int = 0) -> pd.DataFrame:
    rng = np.random.default_rng(2000 + seed)
    unit = np.random.default_rng(88)
    cols: dict[str, np.ndarray] = {}
    cols["shaft_power_mw"] = 28.0 + _noise(rng, 0.06) + _noise(rng, 0.04, 0.8)
    cols["fuel_gas_flow_kg_s"] = 1.700 + _noise(rng, 0.004) + _noise(rng, 0.003, 0.8)
    cols["gas_generator_speed_rpm"] = 9500.0 + _noise(rng, 3.0) + _noise(rng, 2.0, 0.8)
    cols["compressor_discharge_pressure_bar"] = 18.50 + _noise(rng, 0.02) + _noise(rng, 0.012, 0.8)
    common = _noise(rng, 0.8, 0.9)
    offsets = unit.uniform(-10, 10, 8)
    tc = np.stack([820.0 + offsets[i] + common + _noise(rng, 1.5) for i in range(8)], axis=1)
    demand = 62.0 + _noise(rng, 0.05) + _noise(rng, 0.1, 0.95)
    feedback = demand + _noise(rng, 0.08)
    sump_common = _noise(rng, 0.3, 0.9)
    sumps = {s: lvl + sump_common + _noise(rng, 0.4) for s, lvl in (("a", 85.0), ("b", 96.0), ("c", 104.0))}
    chip = np.zeros(N)
    cols["vibration_mm_s"] = 4.0 + _noise(rng, 0.08) + _noise(rng, 0.05, 0.8)

    if fault == "fuel_nozzle":
        # turbine inlet temperature spread
        if variant == 1:
            tc[:, 2] += _ramp(80, 30, 55)
        else:
            tc[:, 6] += _ramp(45, 50, 80)
    elif fault == "vsv_off_schedule":
        # feedback departs from schedule
        if variant == 1:
            feedback = feedback + _ramp(130, 20, -3.5)
        else:
            feedback = feedback + _step(65, 5.0)
    elif fault == "bearing_distress":
        # one sump scavenge temperature rises against the others, chip detector flag
        if variant == 1:
            sumps["b"] = sumps["b"] + _ramp(60, 70, 18)
            chip[_idx(150):] = 1
        else:
            sumps["c"] = sumps["c"] + _ramp(120, 45, 30)
            chip[_idx(170):] = 1
    elif fault != "healthy":
        raise ValueError(fault)

    for i in range(8):
        cols[f"turbine_inlet_tc_{i + 1:02d}"] = tc[:, i]
    cols["vsv_demand_pct"] = demand
    cols["vsv_feedback_pct"] = feedback
    for s, v in sumps.items():
        cols[f"sump_{s}_scavenge_temp_c"] = v
    cols["chip_detector_flag"] = chip
    cols["trip_flag"] = np.zeros(N)
    return _frame(cols)


def _frame(cols: dict) -> pd.DataFrame:
    df = pd.DataFrame(cols)
    for c in df.columns:
        df[c] = df[c].round(0).astype(int) if c.endswith("_flag") else df[c].round(3)
    df.insert(0, "timestamp", pd.date_range(START, periods=N, freq=f"{DT}s"))
    return df


# name -> (class, builder, fault, variant)
CASES = {
    "heavy_duty_healthy": ("heavy_duty", heavy_duty, "healthy", 1),
    "heavy_duty_nozzle_restriction_v1": ("heavy_duty", heavy_duty, "nozzle_restriction", 1),
    "heavy_duty_nozzle_restriction_v2": ("heavy_duty", heavy_duty, "nozzle_restriction", 2),
    "heavy_duty_can_flameout_v1": ("heavy_duty", heavy_duty, "can_flameout", 1),
    "heavy_duty_can_flameout_v2": ("heavy_duty", heavy_duty, "can_flameout", 2),
    "heavy_duty_tc_harness_v1": ("heavy_duty", heavy_duty, "tc_harness", 1),
    "heavy_duty_tc_harness_v2": ("heavy_duty", heavy_duty, "tc_harness", 2),
    "aero_healthy": ("aeroderivative", aeroderivative, "healthy", 1),
    "aero_fuel_nozzle_v1": ("aeroderivative", aeroderivative, "fuel_nozzle", 1),
    "aero_fuel_nozzle_v2": ("aeroderivative", aeroderivative, "fuel_nozzle", 2),
    "aero_vsv_off_schedule_v1": ("aeroderivative", aeroderivative, "vsv_off_schedule", 1),
    "aero_vsv_off_schedule_v2": ("aeroderivative", aeroderivative, "vsv_off_schedule", 2),
    "aero_bearing_distress_v1": ("aeroderivative", aeroderivative, "bearing_distress", 1),
    "aero_bearing_distress_v2": ("aeroderivative", aeroderivative, "bearing_distress", 2),
}


def make_case(name: str, seed: int | None = None) -> pd.DataFrame:
    cls, builder, fault, variant = CASES[name]
    if seed is None:
        seed = list(CASES).index(name)
    return builder(fault, variant, seed)


def write_all(folder: str | Path) -> list[Path]:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for name in CASES:
        p = folder / f"{name}.csv"
        make_case(name).to_csv(p, index=False)
        paths.append(p)
    return paths
