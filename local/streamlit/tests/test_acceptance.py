"""Acceptance tests from the specification."""
import copy

import pytest

from conftest import CFG, FAULT_CASES, FAULTS, SIGNALS, analysed, case_name, diagnose, engineer_row
from gtdiag import llm, matrix_io, service, synth
from gtdiag.findings import moved
from gtdiag.scoring import outcome_label, score_row

ALL_FAULTS = [(cls, fault) for cls, faults in FAULTS.items() for fault in faults]


# 1 ---------------------------------------------------------------------------
@pytest.mark.parametrize("name", FAULT_CASES)
def test_empty_matrix_returns_unknown_with_findings(name):
    res = analysed(name)
    result = diagnose(name, [])
    assert result["outcome"] == "unknown"
    assert outcome_label(result) == "Unknown"
    assert result["ranking"] == []
    assert moved(res["findings"]), "a fault case must still report what changed"
    for f in res["findings"].values():
        assert f["basis"], "every finding states which baseline was used"


# 2 ---------------------------------------------------------------------------
@pytest.mark.parametrize("cls,fault", ALL_FAULTS)
def test_row_from_variant_1_recognises_variant_2_only(cls, fault):
    row = engineer_row(case_name(cls, fault, 1), "T-001")
    threshold = CFG["scoring"]["unknown_threshold"]

    same = diagnose(case_name(cls, fault, 2), [row])
    assert same["outcome"] == "match"
    assert same["ranking"][0]["id"] == "T-001"
    assert same["ranking"][0]["score"] >= threshold

    for other in FAULTS[cls]:
        if other == fault:
            continue
        for variant in (1, 2):
            r = diagnose(case_name(cls, other, variant), [row])
            assert r["outcome"] == "unknown", f"{other} v{variant} must not match the {fault} row"
            assert r["ranking"][0]["score"] < threshold


@pytest.mark.parametrize("cls", list(FAULTS))
def test_full_demo_script_each_variant_2_ranks_its_own_row_first(cls):
    """All three rows of a class built from the variant-1 cases; each variant 2 picks its own row."""
    rows = [engineer_row(case_name(cls, f, 1), f"T-{i:03d}") for i, f in enumerate(FAULTS[cls], start=1)]
    for i, fault in enumerate(FAULTS[cls], start=1):
        result = diagnose(case_name(cls, fault, 2), rows)
        assert result["outcome"] == "match"
        assert result["top_id"] == f"T-{i:03d}"


def test_rows_of_another_class_are_not_scored():
    row = engineer_row("heavy_duty_nozzle_restriction_v1", "T-001")
    result = diagnose("aero_fuel_nozzle_v2", [row])
    assert result["ranking"] == [] and result["outcome"] == "unknown"


# 3 ---------------------------------------------------------------------------
@pytest.mark.parametrize("name", ["heavy_duty_healthy", "aero_healthy"])
@pytest.mark.parametrize("seed", [None, 101, 202, 303, 404])
def test_healthy_data_returns_no_fault(name, seed):
    cls = synth.CASES[name][0]
    rows = [engineer_row(case_name(cls, f, 1), f"T-{i:03d}") for i, f in enumerate(FAULTS[cls], start=1)]
    findings = analysed(name, seed)["findings"]
    assert moved(findings) == []
    for rows_ in ([], rows):
        result = diagnose(name, rows_, findings)
        assert result["outcome"] == "no_fault"
        assert outcome_label(result) == "No fault found"
        assert all(r["score"] == 0 for r in result["ranking"])


# 4 ---------------------------------------------------------------------------
@pytest.mark.parametrize("cls,fault", ALL_FAULTS)
def test_removing_a_signal_lowers_coverage_and_never_raises_the_score(cls, fault):
    """Removing data for a signal the row uses lowers coverage. The score of the
    recognised row never goes up; in general, removing any signal that agreed
    with a row can never raise that row's score."""
    row = engineer_row(case_name(cls, fault, 1), "T-001")
    findings = analysed(case_name(cls, fault, 2))["findings"]
    full = score_row(row, findings, CFG["scoring"])
    assert full["coverage"] == 1.0
    for signal in row["cells"]:
        reduced = {k: v for k, v in findings.items() if k != signal}
        part = score_row(row, reduced, CFG["scoring"])
        assert part["coverage"] < full["coverage"]
        assert part["score"] <= full["score"] + 1e-12

    # the general property, across every case of the class
    for name in [n for n in FAULT_CASES if synth.CASES[n][0] == cls]:
        fnd = analysed(name)["findings"]
        base = score_row(row, fnd, CFG["scoring"])
        for cell in base["cells"]:
            reduced = {k: v for k, v in fnd.items() if k != cell["signal"]}
            part = score_row(row, reduced, CFG["scoring"])
            assert part["coverage"] < base["coverage"]
            if cell["status"] == "matched":
                assert part["score"] <= base["score"] + 1e-12


# 5 ---------------------------------------------------------------------------
def test_export_then_import_returns_identical_matrix(store):
    rows = []
    for cls, fault in ALL_FAULTS:
        name = case_name(cls, fault, 1)
        res = analysed(name)
        case_id = store.add_case(name, cls, "not_specified", "gas", "", {}, {}, res["findings"], res["meta"],
                                 diagnose(name, []), "Unknown")
        row = engineer_row(name, f"{cls[:2].upper()}-{len(rows) + 1:03d}")
        row.update(source="from case", source_case_id=case_id, separating_check="borescope the sector",
                   action="inspect at next stop", applies_fuel="gas, dual", confirmed_cases=len(rows))
        rows.append(row)
    rows[1]["rivals"] = rows[0]["id"]
    rows[1]["ruled_out_by"] = "trip:flat; exhaust_spread:onset:drift"
    rows[2]["status"] = "shared"
    rows[0]["cells"]["load"] = {"expect": "down", "strength": "sometimes"}
    store.replace_matrix(rows)
    before = store.list_rows()

    data = matrix_io.export_matrix(before, SIGNALS)
    imported, errors = matrix_io.import_matrix(data, SIGNALS, CFG["options"], case_ids=store.case_ids())
    assert errors == []
    store.replace_matrix(imported)
    assert store.list_rows() == before
    assert len(before) == 6


# 6 ---------------------------------------------------------------------------
@pytest.mark.parametrize("name", FAULT_CASES)
def test_every_number_shown_equals_the_scorers_output(name):
    cls = synth.CASES[name][0]
    rows = [engineer_row(case_name(cls, f, 1), f"T-{i:03d}") for i, f in enumerate(FAULTS[cls], start=1)]
    rows[0]["cells"].pop(next(iter(rows[0]["cells"])))          # make the numbers less round
    res = analysed(name)
    result = diagnose(name, rows)
    scorer = {r["id"]: score_row(r, res["findings"], CFG["scoring"]) for r in rows}

    table = service.ranking_table(result)
    assert len(table) == len(rows)
    for shown in table:
        s = scorer[shown["ID"]]
        assert shown["Score"] == f"{s['score']:.2f}"
        assert shown["Coverage"] == f"{s['coverage']:.2f}"
        assert shown["Confidence"] == s["confidence"]
        assert 0.0 <= s["score"] <= 1.0 and 0.0 <= s["coverage"] <= 1.0
        for cell_shown, cell in zip(service.cell_table(s, SIGNALS[cls]["signals"]), s["cells"]):
            assert cell_shown["Weight"] == f"{cell['weight']:.2f}"
            assert cell_shown["Result"] == cell["status"]

    # the ledger and the narrative carry the same numbers and nothing else
    ledger = service.build_ledger({"name": name, "machine_class": cls, "combustor": "x", "fuel": "y"},
                                  res["findings"], res["meta"], result, {r["id"]: r for r in rows})
    for entry in ledger["ranking"]:
        assert entry["score"] == f"{scorer[entry['id']]['score']:.2f}"
        assert entry["coverage"] == f"{scorer[entry['id']]['coverage']:.2f}"
    text = llm.template_narrative(ledger)
    assert llm.verify_numbers(text, llm.ledger_text(ledger)) == []


def test_confidence_rules():
    row = engineer_row("aero_bearing_distress_v1", "T-001")
    findings = analysed("aero_bearing_distress_v2")["findings"]
    r = score_row(row, findings, CFG["scoring"])
    assert r["score"] >= 0.7 and r["coverage"] >= 0.6
    assert r["confidence"] == "medium"                      # provisional rows are capped at medium
    shared = {**row, "status": "shared"}
    assert score_row(shared, findings, CFG["scoring"])["confidence"] == "high"


# 7 ---------------------------------------------------------------------------
def test_everything_works_with_llm_off_or_unreachable(store):
    name = "heavy_duty_can_flameout_v2"
    res = analysed(name)
    rows = [engineer_row("heavy_duty_can_flameout_v1", "T-001")]
    result = diagnose(name, rows)
    ledger = service.build_ledger({"name": name, "machine_class": "heavy_duty", "combustor": "x", "fuel": "y"},
                                  res["findings"], res["meta"], result, {r["id"]: r for r in rows})

    off = {"enabled": False, "base_url": "http://127.0.0.1:11434/v1", "model": "m", "timeout_seconds": 2}
    assert llm.status(off) == (False, "LLM: off")
    text, source = llm.narrative(off, ledger)
    assert "T-001" in text and "template" in source
    assert llm.parse_notes(off, "High spread alarm at 10:45")["reported_symptom"] == "High spread alarm at 10:45"

    # switched on, but nothing is listening on this port
    dead = {"enabled": True, "base_url": "http://127.0.0.1:9/v1", "model": "m", "timeout_seconds": 2}
    ok, label = llm.status(dead)
    assert not ok and label == "LLM: not available"
    text2, source2 = llm.narrative(dead, ledger)
    assert text2 == text and "template" in source2
    notes = llm.parse_notes(dead, "High spread alarm at 10:45")
    assert notes["reported_symptom"] == "High spread alarm at 10:45"

    # a non-local address is refused outright
    remote = {"enabled": True, "base_url": "http://example.com/v1", "model": "m", "timeout_seconds": 2}
    assert llm.status(remote)[0] is False
    with pytest.raises(llm.LLMError):
        llm.chat(remote, "s", "u")
    assert llm.narrative(remote, ledger)[0] == text


def test_verifier_rejects_numbers_not_in_the_ledger(monkeypatch):
    name = "aero_vsv_off_schedule_v2"
    res = analysed(name)
    rows = [engineer_row("aero_vsv_off_schedule_v1", "T-001")]
    result = diagnose(name, rows)
    ledger = service.build_ledger({"name": name, "machine_class": "aeroderivative", "combustor": "x", "fuel": "y"},
                                  res["findings"], res["meta"], result, {r["id"]: r for r in rows})
    on = {"enabled": True, "base_url": "http://127.0.0.1:11434/v1", "model": "m", "timeout_seconds": 2}
    score = ledger["ranking"][0]["score"]

    monkeypatch.setattr(llm, "chat", lambda *a, **k: f"Best match T-001 with score {score}.")
    text, source = llm.narrative(on, ledger)
    assert text.startswith("Best match") and source.startswith("LLM")

    monkeypatch.setattr(llm, "chat", lambda *a, **k: f"Best match T-001 with score {score}, about 93 percent sure.")
    text, source = llm.narrative(on, ledger)
    assert text == llm.template_narrative(ledger) and "93" in source

    monkeypatch.setattr(llm, "chat", lambda *a, **k: '{"reported_symptom": "spread alarm", "time": "10:45", "already_checked": "3 probes"}')
    assert "notes as typed" in llm.parse_notes(on, "Spread alarm at 10:45")["source"]
    monkeypatch.setattr(llm, "chat", lambda *a, **k: '{"reported_symptom": "spread alarm", "time": "10:45", "already_checked": ""}')
    parsed = llm.parse_notes(on, "Spread alarm at 10:45")
    assert parsed["time"] == "10:45" and parsed["source"].startswith("LLM")
