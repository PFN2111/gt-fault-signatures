"""SQLite storage for the signature matrix, cases and remembered tag mappings."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS signatures (
    id TEXT PRIMARY KEY,
    machine_class TEXT NOT NULL,
    name TEXT NOT NULL,
    applies_combustor TEXT NOT NULL DEFAULT 'any',
    applies_fuel TEXT NOT NULL DEFAULT 'any',
    onset TEXT NOT NULL DEFAULT 'any',
    ruled_out_by TEXT NOT NULL DEFAULT '',
    rivals TEXT NOT NULL DEFAULT '',
    separating_check TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'reference',
    source_case_id INTEGER,
    status TEXT NOT NULL DEFAULT 'provisional',
    confirmed_cases INTEGER NOT NULL DEFAULT 0,
    cells TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS cases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    created TEXT NOT NULL,
    machine_class TEXT NOT NULL,
    combustor TEXT NOT NULL,
    fuel TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    notes_structured TEXT NOT NULL DEFAULT '{}',
    mapping TEXT NOT NULL DEFAULT '{}',
    findings TEXT NOT NULL,
    meta TEXT NOT NULL DEFAULT '{}',
    result TEXT NOT NULL,
    top_label TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    confirmed_cause TEXT NOT NULL DEFAULT '',
    confirmed_signature_id TEXT,
    csv_file TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS tag_mappings (
    machine_class TEXT NOT NULL,
    column_name TEXT NOT NULL,
    target TEXT NOT NULL,
    PRIMARY KEY (machine_class, column_name)
);
"""

ROW_COLS = ["id", "machine_class", "name", "applies_combustor", "applies_fuel", "onset", "ruled_out_by",
            "rivals", "separating_check", "action", "source", "source_case_id", "status", "confirmed_cases"]
CASE_JSON = ["notes_structured", "mapping", "findings", "meta", "result"]


class Store:
    def __init__(self, path: str | Path):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.db.commit()

    # ---------------- signature rows
    @staticmethod
    def _row(rec) -> dict:
        d = {k: rec[k] for k in ROW_COLS}
        d["cells"] = json.loads(rec["cells"])
        return d

    def list_rows(self, machine_class: str | None = None) -> list[dict]:
        if machine_class:
            cur = self.db.execute("SELECT * FROM signatures WHERE machine_class=? ORDER BY id", (machine_class,))
        else:
            cur = self.db.execute("SELECT * FROM signatures ORDER BY machine_class, id")
        return [self._row(r) for r in cur.fetchall()]

    def get_row(self, row_id: str) -> dict | None:
        rec = self.db.execute("SELECT * FROM signatures WHERE id=?", (row_id,)).fetchone()
        return self._row(rec) if rec else None

    def upsert_row(self, row: dict, commit: bool = True) -> None:
        vals = [row.get(k) for k in ROW_COLS] + [json.dumps(row["cells"], sort_keys=True)]
        self.db.execute(
            f"INSERT OR REPLACE INTO signatures ({', '.join(ROW_COLS)}, cells) "
            f"VALUES ({', '.join('?' * (len(ROW_COLS) + 1))})", vals)
        if commit:
            self.db.commit()

    def delete_row(self, row_id: str) -> None:
        self.db.execute("DELETE FROM signatures WHERE id=?", (row_id,))
        self.db.commit()

    def replace_matrix(self, rows: list[dict]) -> None:
        self.db.execute("DELETE FROM signatures")
        for r in rows:
            self.upsert_row(r, commit=False)
        self.db.commit()

    # ---------------- cases
    @staticmethod
    def _case(rec) -> dict:
        d = dict(rec)
        for k in CASE_JSON:
            d[k] = json.loads(d[k])
        return d

    def add_case(self, name, machine_class, combustor, fuel, notes, notes_structured, mapping,
                 findings, meta, result, top_label, csv_file="") -> int:
        cur = self.db.execute(
            "INSERT INTO cases (name, created, machine_class, combustor, fuel, notes, notes_structured, mapping, "
            "findings, meta, result, top_label, csv_file) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (name, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), machine_class, combustor, fuel, notes or "",
             json.dumps(notes_structured or {}), json.dumps(mapping or {}), json.dumps(findings),
             json.dumps(meta or {}), json.dumps(result), top_label, csv_file))
        self.db.commit()
        return int(cur.lastrowid)

    def set_case_csv(self, case_id: int, csv_file: str) -> None:
        self.db.execute("UPDATE cases SET csv_file=? WHERE id=?", (csv_file, case_id))
        self.db.commit()

    def list_cases(self) -> list[dict]:
        return [self._case(r) for r in self.db.execute("SELECT * FROM cases ORDER BY id").fetchall()]

    def get_case(self, case_id: int) -> dict | None:
        rec = self.db.execute("SELECT * FROM cases WHERE id=?", (case_id,)).fetchone()
        return self._case(rec) if rec else None

    def case_ids(self) -> set[int]:
        return {r[0] for r in self.db.execute("SELECT id FROM cases").fetchall()}

    def update_case_result(self, case_id: int, result: dict, top_label: str) -> None:
        self.db.execute("UPDATE cases SET result=?, top_label=? WHERE id=?",
                        (json.dumps(result), top_label, case_id))
        self.db.commit()

    def close_case(self, case_id: int, confirmed_cause: str, signature_id: str | None) -> None:
        self.db.execute("UPDATE cases SET status='closed', confirmed_cause=?, confirmed_signature_id=? WHERE id=?",
                        (confirmed_cause, signature_id, case_id))
        self.db.commit()

    def delete_case(self, case_id: int) -> None:
        self.db.execute("DELETE FROM cases WHERE id=?", (case_id,))
        self.db.commit()

    # ---------------- tag mappings (remembered by column name, per class)
    def save_mapping(self, machine_class: str, mapping: dict) -> None:
        for col, target in mapping.items():
            self.db.execute("INSERT OR REPLACE INTO tag_mappings VALUES (?,?,?)", (machine_class, col, target))
        self.db.commit()

    def load_mapping(self, machine_class: str) -> dict:
        cur = self.db.execute("SELECT column_name, target FROM tag_mappings WHERE machine_class=?", (machine_class,))
        return {r[0]: r[1] for r in cur.fetchall()}
