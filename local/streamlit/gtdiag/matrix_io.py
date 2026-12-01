"""Signature matrix <-> .xlsx. One sheet per machine class, same fields as the in-app editor.

Layout of each sheet (sheet name = class id, e.g. heavy_duty):
  row 1  : headers - the row fields, then one column per signal group id
  row 2+ : one signature per row
  signal cells: "<expect>, <strength>"  e.g.  "up, strong"   "flat, normal"
                "pattern:cold_sector_adjacent, strong".  Blank = ignored.
                Strength may be left out ("up") and then means normal.
A sheet called "Legend" is written on export and ignored on import.
"""
from __future__ import annotations

import io

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from . import config as C
from . import matrix as MX

FIELDS = MX.ROW_FIELDS
LEGEND = "Legend"


def cell_to_text(cell: dict) -> str:
    return f"{cell['expect']}, {cell['strength']}"


def text_to_cell(text: str) -> dict:
    text = str(text).strip()
    if "," in text:
        expect, strength = text.rsplit(",", 1)
        return {"expect": expect.strip(), "strength": strength.strip()}
    return {"expect": text, "strength": "normal"}


def export_matrix(rows: list[dict], signals: dict) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    head_fill = PatternFill("solid", fgColor="DDE6F0")
    sig_fill = PatternFill("solid", fgColor="E8F0DD")
    for cls_id, cls in signals.items():
        ws = wb.create_sheet(cls_id)
        sig_ids = list(cls["signals"])
        for j, h in enumerate(FIELDS + sig_ids, start=1):
            c = ws.cell(row=1, column=j, value=h)
            c.font = Font(bold=True)
            c.fill = head_fill if j <= len(FIELDS) else sig_fill
            c.alignment = Alignment(wrap_text=True, vertical="top")
            ws.column_dimensions[get_column_letter(j)].width = 22 if j > 2 else 16
        ws.freeze_panes = "C2"
        i = 2
        for row in rows:
            if row["machine_class"] != cls_id:
                continue
            for j, f in enumerate(FIELDS, start=1):
                ws.cell(row=i, column=j, value=row.get(f))
            for j, s in enumerate(sig_ids, start=len(FIELDS) + 1):
                if s in row["cells"]:
                    ws.cell(row=i, column=j, value=cell_to_text(row["cells"][s]))
            i += 1
    ws = wb.create_sheet(LEGEND)
    lines = [
        "Signature matrix - one sheet per machine class. This sheet is ignored on import.",
        "",
        "Signal cells: '<expect>, <strength>'. Blank = ignored.",
        "expect: up, down, flat, or pattern:<name>",
        "strength: strong, normal, sometimes (left out = normal)",
        "onset: " + ", ".join(C.ONSETS),
        "status: " + ", ".join(C.STATUSES),
        "source: " + ", ".join(C.SOURCES) + " (rows without an existing case id become 'reference' on import)",
        "applies_combustor / applies_fuel: 'any' or a comma separated list of option ids from config.yaml",
        "rivals: comma separated row IDs",
        "ruled_out_by: 'signal:condition; signal:condition' - condition is up, down, flat, pattern:<name> or onset:<step|ramp|drift>",
        "",
        "Named patterns:",
    ] + [f"  {name}: {text}" for name, text in C.PATTERN_HELP.items()] + ["", "Signal groups:"]
    for cls_id, cls in signals.items():
        for sig_id, sig in cls["signals"].items():
            allowed = ", ".join(C.expect_options(sig["kind"]))
            lines.append(f"  {cls_id} / {sig_id}: {sig['label']} - allowed: {allowed}")
    for i, line in enumerate(lines, start=1):
        ws.cell(row=i, column=1, value=line)
    ws.column_dimensions["A"].width = 140
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _txt(v) -> str:
    return "" if v is None else str(v).strip()


def import_matrix(data: bytes, signals: dict, options: dict | None = None, existing_ids: set[str] | None = None,
                  case_ids: set[int] | None = None) -> tuple[list[dict], list[str]]:
    """Parse and validate. Returns (rows, errors). Nothing is usable if errors is non-empty.

    existing_ids: IDs already in the app that rivals may also refer to (merge mode).
    case_ids: stored case ids; a row whose source case is not among them becomes 'reference'.
    """
    errors: list[str] = []
    rows: list[dict] = []
    where: dict[str, str] = {}      # row id -> "sheet 'x' row n"
    cellrefs: dict[tuple[str, str], str] = {}
    try:
        wb = load_workbook(io.BytesIO(data), data_only=True)
    except Exception as exc:  # noqa: BLE001
        return [], [f"The file could not be opened as .xlsx ({exc})."]
    case_ids = case_ids or set()

    for ws in wb.worksheets:
        if ws.title == LEGEND:
            continue
        if ws.title not in signals:
            errors.append(f"Sheet '{ws.title}': unknown machine class (expected one of {', '.join(signals)}).")
            continue
        class_signals = signals[ws.title]["signals"]
        headers = [_txt(c.value) for c in ws[1]]
        col_of: dict[str, int] = {}
        for j, h in enumerate(headers, start=1):
            if not h:
                continue
            ref = f"sheet '{ws.title}', cell {get_column_letter(j)}1"
            if h in col_of:
                errors.append(f"{ref}: column '{h}' appears twice.")
            elif h not in FIELDS and h not in class_signals:
                errors.append(f"{ref}: unknown signal column '{h}'.")
            else:
                col_of[h] = j
        for req in ("id", "name"):
            if req not in col_of:
                errors.append(f"Sheet '{ws.title}': column '{req}' is missing.")
        if "id" not in col_of:
            continue

        for i in range(2, ws.max_row + 1):
            get = lambda name: _txt(ws.cell(row=i, column=col_of[name]).value) if name in col_of else ""  # noqa: E731
            if not any(_txt(c.value) for c in ws[i]):
                continue
            ref = lambda name: f"sheet '{ws.title}', cell {get_column_letter(col_of[name])}{i}"  # noqa: E731
            row = MX.new_row(ws.title, get("id"), get("name"))
            if not row["id"]:
                errors.append(f"{ref('id')}: ID is empty.")
                continue
            if row["id"] in where:
                errors.append(f"{ref('id')}: duplicate ID '{row['id']}' (also in {where[row['id']]}).")
                continue
            where[row["id"]] = f"sheet '{ws.title}' row {i}"
            row["applies_combustor"] = get("applies_combustor") or "any"
            row["applies_fuel"] = get("applies_fuel") or "any"
            row["onset"] = get("onset") or "any"
            row["ruled_out_by"] = get("ruled_out_by")
            row["rivals"] = ", ".join(MX.split_ids(get("rivals")))
            row["separating_check"] = get("separating_check")
            row["action"] = get("action")
            row["status"] = get("status") or "provisional"
            source = get("source") or "reference"
            cc = get("confirmed_cases") or "0"
            try:
                row["confirmed_cases"] = int(float(cc))
            except ValueError:
                errors.append(f"{ref('confirmed_cases')}: '{cc}' is not a whole number.")
            sc = get("source_case_id")
            try:
                sc_id = int(float(sc)) if sc else None
            except ValueError:
                errors.append(f"{ref('source_case_id')}: '{sc}' is not a case number.")
                sc_id = None
            if source not in C.SOURCES:
                errors.append(f"{ref('source')}: unknown symbol '{source}' (allowed: {', '.join(C.SOURCES)}).")
            elif source == "from case" and sc_id in case_ids:
                row["source"], row["source_case_id"] = "from case", sc_id
            else:
                row["source"], row["source_case_id"] = "reference", None   # no case behind it
            if row["onset"] not in C.ONSETS:
                errors.append(f"{ref('onset')}: unknown symbol '{row['onset']}' (allowed: {', '.join(C.ONSETS)}).")
            if row["status"] not in C.STATUSES:
                errors.append(f"{ref('status')}: unknown symbol '{row['status']}' (allowed: {', '.join(C.STATUSES)}).")

            for sig_id, sig in class_signals.items():
                if sig_id not in col_of:
                    continue
                raw = _txt(ws.cell(row=i, column=col_of[sig_id]).value)
                if not raw:
                    continue
                cell = text_to_cell(raw)
                allowed = C.expect_options(sig["kind"])
                if cell["expect"] not in allowed:
                    errors.append(f"{ref(sig_id)}: unknown symbol '{cell['expect']}' "
                                  f"(allowed for {sig_id}: {', '.join(allowed)}).")
                elif cell["strength"] not in C.STRENGTHS:
                    errors.append(f"{ref(sig_id)}: unknown strength '{cell['strength']}' "
                                  f"(allowed: {', '.join(C.STRENGTHS)}).")
                else:
                    row["cells"][sig_id] = cell
            for f in FIELDS:
                if f in col_of:
                    cellrefs[(row["id"], f)] = ref(f)
            rows.append(row)

    # checks that need the whole file
    known = set(where) | set(existing_ids or set())
    for row in rows:
        class_signals = signals[row["machine_class"]]["signals"]
        for rid in MX.split_ids(row["rivals"]):
            if rid not in known or rid == row["id"]:
                errors.append(f"{cellrefs.get((row['id'], 'rivals'), row['id'])}: unknown rival ID '{rid}'.")
        for msg in MX.validate_row({**row, "rivals": ""}, class_signals, known, options):
            if "unknown symbol" in msg or "unknown strength" in msg or "Onset" in msg or "Status" in msg:
                continue  # already reported with its cell
            field = ("ruled_out_by" if msg.startswith("Ruled out") else
                     "applies_combustor" if msg.startswith("applies_combustor") else
                     "applies_fuel" if msg.startswith("applies_fuel") else "name" if msg.startswith("Name") else "id")
            errors.append(f"{cellrefs.get((row['id'], field), where[row['id']])} (row {row['id']}): {msg}")
    return rows, errors
