import sys
from functools import lru_cache
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from gtdiag import config, matrix, service, synth  # noqa: E402
from gtdiag.mapping import load_csv  # noqa: E402
from gtdiag.store import Store  # noqa: E402

CFG = config.load_config()
SIGNALS = config.load_signals()

FAULTS = {
    "heavy_duty": ["nozzle_restriction", "can_flameout", "tc_harness"],
    "aeroderivative": ["fuel_nozzle", "vsv_off_schedule", "bearing_distress"],
}
PREFIX = {"heavy_duty": "heavy_duty", "aeroderivative": "aero"}
FAULT_CASES = [n for n in synth.CASES if "healthy" not in n]


def case_name(cls: str, fault: str, variant: int) -> str:
    return f"{PREFIX[cls]}_{fault}_v{variant}"


@lru_cache(maxsize=None)
def analysed(name: str, seed: int | None = None) -> dict:
    """Findings for a synthetic case, going through the same CSV reader as the app."""
    df, _ = load_csv(synth.make_case(name, seed).to_csv(index=False).encode("utf-8"))
    return service.auto_analyse(df, synth.CASES[name][0], SIGNALS, CFG)


def engineer_row(name: str, row_id: str) -> dict:
    """What the demo script has the engineer do with variant 1:
    keep the pre-filled cells and add 'expected flat' for every signal group that did not move."""
    cls = synth.CASES[name][0]
    findings = analysed(name)["findings"]
    row = matrix.draft_row_from_findings(findings, cls)
    row["id"], row["name"] = row_id, name
    for sig, f in findings.items():
        if f["direction"] == "flat":
            row["cells"][sig] = {"expect": "flat", "strength": "normal"}
    assert not matrix.validate_row(row, SIGNALS[cls]["signals"], set(), CFG["options"])
    return row


def diagnose(name: str, rows: list[dict], findings: dict | None = None) -> dict:
    cls = synth.CASES[name][0]
    return service.diagnose(findings if findings is not None else analysed(name)["findings"],
                            rows, cls, "not_specified", "not_specified", CFG)


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "test.sqlite")
