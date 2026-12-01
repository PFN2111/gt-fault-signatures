"""Loads config.yaml and signals.yaml and holds the fixed vocabularies."""
from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent

DIRECTIONS = ["up", "down", "flat"]
STRENGTHS = ["strong", "normal", "sometimes"]
ONSETS = ["any", "step", "ramp", "drift"]
STATUSES = ["provisional", "shared"]
SOURCES = ["from case", "reference"]

# Named patterns the findings engine can report, per kind of signal group.
# These describe the SHAPE of what was seen. They are not failure signatures.
PATTERNS = {
    "ring": [
        "cold_single_probe", "cold_sector_adjacent", "cold_scattered_probes",
        "hot_single_probe", "hot_sector_adjacent", "hot_scattered_probes",
    ],
    "pair": ["feedback_departs_demand"],
    "peers": ["one_high_vs_peers", "one_low_vs_peers", "several_differ_from_peers"],
    "scalar": [],
    "ring_median": [],
    "flag": [],
}

PATTERN_HELP = {
    "cold_single_probe": "exactly one probe is cold against the ring median",
    "cold_sector_adjacent": "two or more neighbouring probes are cold (one sector)",
    "cold_scattered_probes": "cold probes in two or more separate places round the ring",
    "hot_single_probe": "exactly one probe is hot against the ring median",
    "hot_sector_adjacent": "two or more neighbouring probes are hot (one sector)",
    "hot_scattered_probes": "hot probes in two or more separate places round the ring",
    "feedback_departs_demand": "feedback no longer follows demand (either direction)",
    "one_high_vs_peers": "exactly one member is high against the others",
    "one_low_vs_peers": "exactly one member is low against the others",
    "several_differ_from_peers": "more than one member differs from the others",
}


def load_config(path: str | Path | None = None) -> dict:
    with open(path or ROOT / "config.yaml", "r", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def load_signals(path: str | Path | None = None) -> dict:
    with open(path or ROOT / "signals.yaml", "r", encoding="utf-8") as fh:
        signals = yaml.safe_load(fh)
    for cls_id, cls in signals.items():
        for sig_id, sig in cls["signals"].items():
            if sig["kind"] not in PATTERNS:
                raise ValueError(f"signals.yaml: {cls_id}.{sig_id}: unknown kind '{sig['kind']}'")
            if sig["kind"] == "ring_median" and sig.get("of") not in cls["signals"]:
                raise ValueError(f"signals.yaml: {cls_id}.{sig_id}: 'of' must name a ring in the same class")
    return signals


def expect_options(kind: str) -> list[str]:
    """Allowed 'expect' symbols for a cell of a signal group of this kind."""
    return DIRECTIONS + [f"pattern:{p}" for p in PATTERNS.get(kind, [])]


def resolve_path(p: str | Path) -> Path:
    p = Path(p)
    return p if p.is_absolute() else ROOT / p
