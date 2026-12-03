"""Normalise postings into records, save run snapshots, and diff two runs."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "data" / "runs"

FIELD_KEYS = ["category", "term", "season", "year", "pay_min", "pay_max", "pay_currency", "pay_unit",
              "work_mode", "visa_sponsorship", "grad_years", "technical",
              # grounding: where each value came from and the verbatim text that supports it
              "pay_source", "pay_evidence", "work_mode_source", "work_mode_evidence",
              "work_mode_conflict"]
DIFF_KEYS = ["role", "location", "pay_min", "pay_max", "pay_unit", "work_mode", "term", "apply_url",
             "date_posted"]


def normalise(posting, fields: Optional[dict]) -> dict:
    f = fields or {}
    rec = {
        "company": posting.company,
        "role": posting.title,
        "location": posting.location,
        "date_posted": posting.date_posted,
        "apply_url": posting.apply_url,
        "source": posting.source,
        "source_id": posting.source_id,
    }
    for k in FIELD_KEYS:
        rec[k] = f.get(k)
    rec["intern_reason"] = (posting.extra or {}).get("intern_reason")
    # Correction found by eval: the model often leaves `year` null even when the term or title
    # says "Summer 2027". Fill it deterministically from term, then title (never the description,
    # which can carry stale template years such as "2021 internship").
    # Guard: a bare-year term that equals an accepted graduation year, and is not in the title,
    # is the graduation year ("must be graduating in 2027"), not the internship term.
    t = (rec.get("term") or "").strip()
    if re.fullmatch(r"20\d\d", t) and int(t) in (rec.get("grad_years") or []) and t not in posting.title:
        rec["term_raw"], rec["term"] = t, None
        if rec.get("year") == int(t):
            rec["year"] = None
    if rec.get("year") is None:
        m = re.search(r"\b(20[2-3]\d)\b", f"{rec.get('term') or ''} {posting.title}")
        if m:
            rec["year"] = int(m.group(1))
    # Guard: the term must only describe the period. If the model put role words in it
    # (e.g. "PhD Research Internship Summer 2027"), rebuild it from season + year.
    term = rec.get("term")
    if term and not _clean_term(term):
        rec["term_raw"] = term
        rec["term"] = " ".join(x for x in [(rec.get("season") or "").title(), str(rec.get("year") or "")] if x) or None
    return rec


_TERM_WORDS = {
    "summer", "fall", "autumn", "winter", "spring", "year-round", "or", "and", "to", "through",
    "january", "february", "march", "april", "may", "june", "july", "august", "september",
    "october", "november", "december", "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep",
    "sept", "oct", "nov", "dec", "months", "month", "weeks", "week", "co-op", "coop",
    "internship", "term", "semester", "quarter",
}


def _clean_term(term: str) -> bool:
    """True if every word in `term` is a season, month, number or duration word."""
    words = re.findall(r"[A-Za-z][A-Za-z-]*", term)
    return all(w.lower() in _TERM_WORDS for w in words)


def key(rec: dict) -> str:
    return f"{rec['company']}:{rec['source_id']}"


def save_snapshot(records: list, runs_dir: Path = RUNS) -> Path:
    runs_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    path = runs_dir / f"{ts}.json"
    path.write_text(json.dumps(records, indent=1))
    return path


def latest_snapshot(exclude: Optional[Path] = None, runs_dir: Path = RUNS) -> Optional[Path]:
    if not runs_dir.exists():
        return None
    files = sorted(p for p in runs_dir.glob("*.json") if exclude is None or p.resolve() != Path(exclude).resolve())
    return files[-1] if files else None


def load(path: Path) -> list:
    return json.loads(Path(path).read_text())


def diff(prev: list, cur: list) -> dict:
    p = {key(r): r for r in prev}
    c = {key(r): r for r in cur}
    new = [c[k] for k in c if k not in p]
    closed = [p[k] for k in p if k not in c]
    changed = []
    for k in c:
        if k in p:
            fields = {f: [p[k].get(f), c[k].get(f)] for f in DIFF_KEYS if p[k].get(f) != c[k].get(f)}
            if fields:
                changed.append({"key": k, "role": c[k]["role"], "fields": fields})
    return {"new": new, "closed": closed, "changed": changed}
