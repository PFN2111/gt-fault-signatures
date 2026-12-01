"""Optional local LLM. Off by default; the app works fully without it.

- Talks only to an OpenAI-compatible endpoint on this computer (localhost).
- Use 1: turn alert / notes text into structured fields (JSON).
- Use 2: write a short case narrative from the evidence ledger only.
- Verifier: every number in the LLM's text must appear in the ledger (or in
  the notes, for use 1). Otherwise, or on any failure, the fixed template is used.
- The LLM never computes findings, scores or rankings.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from urllib.parse import urlparse

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
NOTE_FIELDS = ["reported_symptom", "time", "already_checked"]


class LLMError(Exception):
    pass


def is_local(url: str) -> bool:
    try:
        return (urlparse(url).hostname or "").lower() in LOCAL_HOSTS
    except ValueError:
        return False


def _request(cfg: dict, path: str, payload: dict | None = None, timeout: float | None = None) -> dict:
    base = str(cfg.get("base_url", "")).rstrip("/")
    if not is_local(base):
        raise LLMError("The LLM address is not on this computer (localhost); refused.")
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(base + path, data=data, headers={"Content-Type": "application/json"},
                                 method="POST" if data else "GET")
    try:
        # no proxies: the request must never leave this machine
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=timeout or cfg.get("timeout_seconds", 60)) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise LLMError(str(exc)) from exc


def status(cfg: dict) -> tuple[bool, str]:
    """(usable, text shown in the app)."""
    if not cfg.get("enabled"):
        return False, "LLM: off"
    if not is_local(str(cfg.get("base_url", ""))):
        return False, "LLM: not available (address is not localhost)"
    try:
        _request(cfg, "/models", timeout=3)
        return True, f"LLM: connected ({cfg.get('model')})"
    except LLMError:
        return False, "LLM: not available"


def chat(cfg: dict, system: str, user: str, want_json: bool = False) -> str:
    payload = {"model": cfg.get("model"), "temperature": 0,
               "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    if want_json:
        payload["response_format"] = {"type": "json_object"}
    out = _request(cfg, "/chat/completions", payload)
    try:
        return out["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError) as exc:
        raise LLMError("unexpected reply from the LLM server") from exc


# --------------------------------------------------------------------------
# number verifier
# --------------------------------------------------------------------------
_NUM = re.compile(r"\d+(?:[.,]\d+)?")


def numbers_in(text: str) -> set[str]:
    """All numbers in a text, normalised ('07' -> '7', '1.50' -> '1.5', '0,85' -> '0.85')."""
    out = set()
    for tok in _NUM.findall(text or ""):
        tok = tok.replace(",", ".")
        if "." in tok:
            tok = tok.rstrip("0").rstrip(".")
        tok = tok.lstrip("0") or "0"
        if tok.startswith("."):
            tok = "0" + tok
        out.add(tok)
    return out


def verify_numbers(text: str, source_text: str) -> list[str]:
    """Numbers in `text` that do not appear in `source_text` (empty list = verified)."""
    return sorted(numbers_in(text) - numbers_in(source_text))


def ledger_text(ledger: dict) -> str:
    return json.dumps(ledger, indent=1, ensure_ascii=False)


# --------------------------------------------------------------------------
# use 1: notes -> structured fields
# --------------------------------------------------------------------------
def parse_notes(cfg: dict, text: str) -> dict:
    text = (text or "").strip()
    plain = {"reported_symptom": text, "time": "", "already_checked": "", "source": "notes as typed (LLM not used)"}
    if not text:
        return {"reported_symptom": "", "time": "", "already_checked": "", "source": "no notes"}
    if not cfg.get("enabled"):
        return plain
    system = ("You extract fields from a gas turbine operator's alert or note. Reply with one JSON object with "
              "exactly these keys: reported_symptom, time, already_checked. Each value is a short string copied "
              "or paraphrased from the note; use an empty string when the note does not say. Do not add facts, "
              "causes or advice.")
    try:
        raw = chat(cfg, system, text, want_json=True)
        obj = json.loads(raw[raw.index("{"): raw.rindex("}") + 1])
        out = {k: str(obj.get(k) or "").strip() for k in NOTE_FIELDS}
    except (LLMError, ValueError, AttributeError):
        plain["source"] = "notes as typed (LLM not available)"
        return plain
    if verify_numbers(" ".join(out.values()), text):
        plain["source"] = "notes as typed (LLM output failed the number check)"
        return plain
    out["source"] = "LLM (numbers checked against the notes)"
    return out


# --------------------------------------------------------------------------
# use 2: narrative
# --------------------------------------------------------------------------
def template_narrative(ledger: dict) -> str:
    c = ledger["case"]
    lines = [f"Case '{c['name']}' ({c['machine_class']}, combustor {c['combustor']}, fuel {c['fuel']}). "
             f"Data window {c['window_start']} to {c['window_end']}."]
    if c.get("trip_time"):
        lines.append(f"A trip is recorded at {c['trip_time']}.")
    sym = (ledger.get("notes") or {}).get("reported_symptom")
    if sym:
        lines.append(f"Reported: {sym}")
    if ledger["changed"]:
        lines.append(f"Signal groups that changed: {ledger['changed_count']}.")
        for f in ledger["changed"]:
            s = f"- {f['signal_group']}: {f['direction']} by {f['size']} {f['unit']}".rstrip()
            if f["onset"]:
                s += f", {f['onset']}" + (f" from {f['onset_time']}" if f["onset_time"] else "")
            if f["named_patterns"]:
                s += "; pattern " + ", ".join(f["named_patterns"])
            if f["detail"]:
                s += f" ({f['detail']})"
            lines.append(s + f". Basis: {f['baseline_used']}.")
    else:
        lines.append("No signal group changed.")
    if ledger["unchanged"]:
        lines.append("Unchanged: " + ", ".join(ledger["unchanged"]) + ".")
    if ledger["no_data"]:
        lines.append("No data for: " + ", ".join(ledger["no_data"]) + ".")
    code = ledger["outcome_code"]
    if code == "no_fault":
        lines.append("Result: no fault found - nothing moved, so no signature was matched.")
    elif code == "unknown":
        lines.append(f"Result: Unknown. Of {ledger['signatures_scored']} signature(s) scored, none reached the "
                     f"threshold of {ledger['threshold']}. If the cause is confirmed, save this case as a new signature.")
    else:
        top = ledger["ranking"][0]
        lines.append(f"Result: best match {top['id']} '{top['name']}' with score {top['score']} and coverage "
                     f"{top['coverage']} (confidence {top['confidence']}; row status {top['row_status']}).")
        lines.append("Matched: " + (", ".join(top["matched"]) or "none") + ". Contradicted: "
                     + (", ".join(top["contradicted"]) or "none") + ".")
        if top["rivals"]:
            lines.append(f"Rivals to consider: {top['rivals']}.")
        if top["separating_check"]:
            lines.append(f"Separating check: {top['separating_check']}")
        if top["action"]:
            lines.append(f"Action: {top['action']}")
    for r in ledger["ranking"][1:] if code == "match" else ledger["ranking"]:
        lines.append(f"Also scored: {r['id']} '{r['name']}' score {r['score']}, coverage {r['coverage']}"
                     + (f" ({r['note']})" if r["note"] else "") + ".")
    return "\n".join(lines)


def narrative(cfg: dict, ledger: dict) -> tuple[str, str]:
    """(text, source). Falls back to the fixed template whenever the LLM is off, fails or invents a number."""
    template = template_narrative(ledger)
    if not cfg.get("enabled"):
        return template, "fixed template (LLM off)"
    source = ledger_text(ledger)
    system = ("You write a short, plain case narrative (at most 150 words) for a gas turbine monitoring engineer. "
              "Use ONLY the evidence ledger given by the user. Do not add causes, mechanisms, numbers or advice "
              "that are not in the ledger. Copy numbers exactly as written in the ledger; do not convert, round "
              "or count anything yourself. State the result, the score and the coverage as given.")
    try:
        text = chat(cfg, system, "Evidence ledger (JSON):\n" + source).strip()
    except LLMError:
        return template, "fixed template (LLM not available)"
    if not text:
        return template, "fixed template (LLM gave no text)"
    bad = verify_numbers(text, source)
    if bad:
        return template, "fixed template (LLM text contained numbers not in the ledger: " + ", ".join(bad[:5]) + ")"
    return text, "LLM (every number checked against the ledger)"
