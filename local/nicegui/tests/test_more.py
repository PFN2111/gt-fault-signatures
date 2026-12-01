"""Further checks: scoring rules, re-scoring, import validation, mapping memory, housekeeping."""
import io

import pytest
from openpyxl import load_workbook

from conftest import CFG, SIGNALS, analysed, diagnose, engineer_row
from gtdiag import mapping, matrix, matrix_io, service, synth
from gtdiag.scoring import score_row

SC = CFG["scoring"]


def _f(direction="flat", patterns=(), onset=None):
    return {"direction": direction, "patterns": list(patterns), "onset": onset}


def _row(cells, **kw):
    row = matrix.new_row("heavy_duty", "R-1", "r")
    row["cells"] = cells
    row.update(kw)
    return row


def test_scoring_formula_and_weights():
    row = _row({"a": {"expect": "up", "strength": "strong"},       # 3 matched
                "b": {"expect": "down", "strength": "normal"},     # 2 contradicted
                "c": {"expect": "up", "strength": "sometimes"},    # 1 would be contradicted -> never
                "d": {"expect": "flat", "strength": "normal"},     # 2 matched
                "e": {"expect": "up", "strength": "normal"}})      # 2 missing
    r = score_row(row, {"a": _f("up"), "b": _f("up"), "c": _f("down"), "d": _f()}, SC)
    assert (r["matched_weight"], r["contradicted_weight"], r["observable_weight"], r["total_weight"]) == (5, 2, 8, 10)
    assert r["score"] == pytest.approx(3 / 8)
    assert r["coverage"] == pytest.approx(0.8)
    statuses = {c["signal"]: c["status"] for c in r["cells"]}
    assert statuses == {"a": "matched", "b": "contradicted", "c": "not seen", "d": "matched", "e": "missing"}


def test_score_floor_strong_contradiction_and_ruled_out():
    cells = {"a": {"expect": "up", "strength": "normal"}, "b": {"expect": "flat", "strength": "normal"},
             "c": {"expect": "flat", "strength": "normal"}}
    assert score_row(_row(cells), {"a": _f("up"), "b": _f("up"), "c": _f("down")}, SC)["score"] == 0.0   # floor
    strong = {"a": {"expect": "up", "strength": "strong"}, "b": {"expect": "up", "strength": "strong"},
              "c": {"expect": "up", "strength": "strong"}}
    r = score_row(_row(strong), {"a": _f("up"), "b": _f("up"), "c": _f("down")}, SC)
    assert r["score"] == 0.0 and "strong cell contradicted" in r["zero_reason"]
    ok = {"a": _f("up", onset="step"), "b": _f(), "c": _f()}
    assert score_row(_row(cells), ok, SC)["score"] == 1.0
    assert score_row(_row(cells, ruled_out_by="a:onset:step"), ok, SC)["score"] == 0.0
    assert score_row(_row(cells, ruled_out_by="z:up; b:flat"), ok, SC)["zero_reason"].startswith("ruled out by b:flat")
    assert score_row(_row(cells, ruled_out_by="a:onset:ramp"), ok, SC)["score"] == 1.0


def test_flat_cells_alone_never_make_a_match_and_pattern_cells():
    cells = {"a": {"expect": "pattern:cold_sector_adjacent", "strength": "normal"},
             "b": {"expect": "flat", "strength": "normal"}, "c": {"expect": "flat", "strength": "normal"}}
    nothing = score_row(_row(cells), {"a": _f(), "b": _f(), "c": _f()}, SC)
    assert nothing["score"] == 0.0 and nothing["zero_reason"] == "none of the expected symptoms is present"
    other = score_row(_row(cells), {"a": _f("up", ["cold_scattered_probes"]), "b": _f(), "c": _f()}, SC)
    assert [c["status"] for c in other["cells"]][0] == "contradicted"
    hit = score_row(_row(cells), {"a": _f("up", ["cold_sector_adjacent"]), "b": _f(), "c": _f()}, SC)
    assert hit["score"] == 1.0


def test_applies_to_configuration():
    row = engineer_row("heavy_duty_tc_harness_v1", "T-001")
    row["applies_fuel"] = "liquid"
    f = analysed("heavy_duty_tc_harness_v2")["findings"]
    assert service.diagnose(f, [row], "heavy_duty", "not_specified", "gas", CFG)["not_applicable"] == ["T-001"]
    assert service.diagnose(f, [row], "heavy_duty", "not_specified", "liquid", CFG)["top_id"] == "T-001"
    assert service.diagnose(f, [row], "heavy_duty", "not_specified", "not_specified", CFG)["top_id"] == "T-001"


def _store_case(store, name):
    res = analysed(name)
    result = diagnose(name, store.list_rows())
    from gtdiag.scoring import outcome_label
    return store.add_case(name, synth.CASES[name][0], "not_specified", "not_specified", "", {}, {},
                          res["findings"], res["meta"], result, outcome_label(result))


def test_matrix_change_rescoring_lists_cases_whose_top_answer_changed(store):
    ids = {n: _store_case(store, n) for n in ["heavy_duty_nozzle_restriction_v1", "heavy_duty_nozzle_restriction_v2",
                                              "heavy_duty_tc_harness_v2", "heavy_duty_healthy"]}
    assert {c["top_label"] for c in store.list_cases()} == {"Unknown", "No fault found"}

    row = engineer_row("heavy_duty_nozzle_restriction_v1", "HD-001")
    changed = service.save_row(store, row, CFG)
    assert {c["case_id"] for c in changed} == {ids["heavy_duty_nozzle_restriction_v1"], ids["heavy_duty_nozzle_restriction_v2"]}
    assert all(c["before"] == "Unknown" and c["after"].startswith("HD-001") for c in changed)
    assert service.save_row(store, row, CFG) == []            # nothing changes the second time

    changed = service.delete_row(store, "HD-001", CFG)
    assert len(changed) == 2 and all(c["after"] == "Unknown" for c in changed)


def test_close_case_counts_confirmed_cases_and_suggestions(store):
    row = engineer_row("aero_bearing_distress_v1", "AD-001")
    row["cells"]["chip_detector"]["strength"] = "sometimes"
    row["cells"]["vibration"] = {"expect": "up", "strength": "strong"}
    service.save_row(store, row, CFG)
    for i, name in enumerate(["aero_bearing_distress_v1", "aero_bearing_distress_v2", "aero_bearing_distress_v1"]):
        cid = _store_case(store, name)
        service.close_case(store, cid, "bearing replaced", "AD-001")
        assert store.get_row("AD-001")["confirmed_cases"] == i + 1
    service.close_case(store, cid, "something else", None)       # re-closing moves the count
    assert store.get_row("AD-001")["confirmed_cases"] == 2
    service.close_case(store, cid, "bearing replaced", "AD-001")
    sug = {s["signal"]: s for s in service.strength_suggestions(store, CFG)["AD-001"]}
    assert sug["chip_detector"]["suggested"] == "strong"
    assert sug["vibration"]["suggested"] == "sometimes"
    assert sug["sump_scavenge_temps"]["suggested"] == "strong"


def test_near_identical_rows_are_flagged():
    a = engineer_row("heavy_duty_nozzle_restriction_v1", "HD-001")
    b = engineer_row("heavy_duty_nozzle_restriction_v2", "HD-002")
    c = engineer_row("heavy_duty_can_flameout_v1", "HD-003")
    pairs = matrix.near_identical([a, b, c], CFG["matrix"]["near_identical_similarity"])
    assert [(p["a"], p["b"], p["needs_separating_check"]) for p in pairs] == [("HD-001", "HD-002", True)]


def test_mapping_guess_is_complete_and_remembered(store):
    df = synth.make_case("aero_healthy")
    cols = [c for c in df.columns if c != "timestamp"]
    sig = SIGNALS["aeroderivative"]["signals"]
    guess = mapping.guess_mapping(cols, sig)
    assert guess["vsv_demand_pct"] == "vsv_position:demand" and guess["vsv_feedback_pct"] == "vsv_position:feedback"
    assert guess["turbine_inlet_tc_05"] == "turbine_inlet_spread" and guess["chip_detector_flag"] == "chip_detector"
    resolved, problems = mapping.resolve_mapping(guess, sig)
    assert problems == [] and set(resolved) == set(sig)
    guess["vibration_mm_s"] = ""                                   # the user corrects one
    store.save_mapping("aeroderivative", guess)
    again = mapping.guess_mapping(cols, sig, store.load_mapping("aeroderivative"))
    assert again == guess
    assert mapping.detect_class(cols, SIGNALS)[0] == "aeroderivative"
    hd = [c for c in synth.make_case("heavy_duty_healthy").columns if c != "timestamp"]
    assert mapping.detect_class(hd, SIGNALS)[0] == "heavy_duty"
    assert mapping.detect_option(hd, CFG["options"]["fuels"]) == "gas"
    assert mapping.detect_option(hd, CFG["options"]["combustor_types"]) == "lean_premix"
    assert mapping.detect_option(cols, CFG["options"]["combustor_types"]) == "not_specified"


def test_semicolon_decimal_comma_csv_is_read():
    df = synth.make_case("aero_healthy").head(200)
    text = df.to_csv(index=False, sep=";", decimal=",")
    back, _ = mapping.load_csv(text.encode("utf-8"))
    assert back["shaft_power_mw"].iloc[0] == pytest.approx(df["shaft_power_mw"].iloc[0])


# ---- import validation ------------------------------------------------------
def _workbook_bytes(edit):
    rows = [engineer_row("heavy_duty_nozzle_restriction_v1", "HD-001"),
            engineer_row("heavy_duty_can_flameout_v1", "HD-002"),
            engineer_row("aero_bearing_distress_v1", "AD-001")]
    wb = load_workbook(io.BytesIO(matrix_io.export_matrix(rows, SIGNALS)))
    edit(wb)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _col(ws, header):
    return next(c.column for c in ws[1] if c.value == header)


def test_import_marks_rows_without_a_case_as_reference():
    rows, errors = matrix_io.import_matrix(_workbook_bytes(lambda wb: None), SIGNALS, CFG["options"])
    assert errors == [] and len(rows) == 3
    assert all(r["source"] == "reference" and r["source_case_id"] is None for r in rows)


def test_import_rejects_unknown_symbol_naming_the_cell():
    def edit(wb):
        ws = wb["heavy_duty"]
        ws.cell(row=2, column=_col(ws, "exhaust_spread"), value="upwards, strong")
        ws.cell(row=3, column=_col(ws, "load"), value="down, very")
        ws.cell(row=3, column=_col(ws, "trip"), value="pattern:cold_sector_adjacent")
    rows, errors = matrix_io.import_matrix(_workbook_bytes(edit), SIGNALS, CFG["options"])
    from openpyxl.utils import get_column_letter as L
    ws = load_workbook(io.BytesIO(_workbook_bytes(lambda wb: None)))["heavy_duty"]
    assert any(f"cell {L(_col(ws, 'exhaust_spread'))}2" in e and "unknown symbol 'upwards'" in e for e in errors)
    assert any(f"cell {L(_col(ws, 'load'))}3" in e and "unknown strength 'very'" in e for e in errors)
    assert any(f"cell {L(_col(ws, 'trip'))}3" in e and "unknown symbol" in e for e in errors)


def test_import_rejects_duplicate_ids_unknown_rivals_and_unknown_signal_columns():
    def edit(wb):
        hd, ad = wb["heavy_duty"], wb["aeroderivative"]
        ad.cell(row=2, column=_col(ad, "id"), value="HD-001")                 # duplicate across sheets
        hd.cell(row=3, column=_col(hd, "rivals"), value="HD-001, HD-999")     # unknown rival
        hd.cell(row=1, column=hd.max_column + 1, value="made_up_signal")      # unknown signal column
        hd.cell(row=2, column=_col(hd, "ruled_out_by"), value="nonsense:up")
    rows, errors = matrix_io.import_matrix(_workbook_bytes(edit), SIGNALS, CFG["options"])
    text = "\n".join(errors)
    assert "duplicate ID 'HD-001'" in text and "sheet 'aeroderivative', cell A2" in text
    assert "unknown rival ID 'HD-999'" in text and "unknown rival ID 'HD-001'" not in text
    assert "unknown signal column 'made_up_signal'" in text
    assert "unknown signal 'nonsense'" in text


def test_import_then_rescore(store):
    cid = _store_case(store, "aero_bearing_distress_v2")
    data = matrix_io.export_matrix([engineer_row("aero_bearing_distress_v1", "AD-001")], SIGNALS)
    rows, errors = matrix_io.import_matrix(data, SIGNALS, CFG["options"], case_ids=store.case_ids())
    assert errors == []
    store.replace_matrix(rows)
    changed = service.rescore_all(store, CFG)
    assert changed == [{"case_id": cid, "name": "aero_bearing_distress_v2", "before": "Unknown",
                        "after": "AD-001 aero_bearing_distress_v1"}]
