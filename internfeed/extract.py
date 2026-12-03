"""Field extraction from job descriptions with Claude (structured JSON output) plus a regex pay check.

Each posting's own location (its location field and a " - City, ST" title suffix) is masked as
<LOCATION> before the model sees it, and the cache is keyed on that masked text. Postings that are the
same text in different cities therefore share ONE model answer (consistent fields, fewer calls), and a
re-run over unchanged postings makes zero model calls. Evidence quotes containing <LOCATION> are mapped
back to each posting's own text before grounding.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Optional

from .grounding import ground
from .string_client import ROOT, load_env

MODEL = "claude-haiku-5-5"
PRICE_IN, PRICE_OUT = 0.10 / 1e6, 0.50 / 1e6   # $/token, prompts under 100K tokens
PROMPT_VERSION = "v5"  # v2: categories, term format; v3: grad year != term; v4: verbatim evidence quotes;
                      # v5: model sees location-masked text (one answer per unique text)
CACHE = ROOT / "cache" / "extract"

CATEGORIES = ["backend", "frontend", "full-stack", "mobile", "ML/AI", "data", "infrastructure",
              "security", "quant", "hardware", "other"]
FIELDS = ["category", "term", "season", "year", "pay_min", "pay_max", "pay_currency", "pay_unit",
          "work_mode", "visa_sponsorship", "grad_years", "technical", "pay_evidence", "work_mode_evidence"]


def _nullable(t: dict) -> dict:
    return {"anyOf": [t, {"type": "null"}]}


def _enum(values: list) -> dict:
    return _nullable({"type": "string", "enum": values})


SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": FIELDS,
    "properties": {
        "category": {"type": "string", "enum": CATEGORIES},
        "term": _nullable({"type": "string"}),
        "season": _enum(["summer", "fall", "winter", "spring", "year-round"]),
        "year": _nullable({"type": "integer"}),
        "pay_min": _nullable({"type": "number"}),
        "pay_max": _nullable({"type": "number"}),
        "pay_currency": _nullable({"type": "string"}),
        "pay_unit": _enum(["hour", "week", "month", "year"]),
        "work_mode": _enum(["onsite", "hybrid", "remote"]),
        "visa_sponsorship": _enum(["yes", "no"]),
        "grad_years": {"type": "array", "items": {"type": "integer"}},
        "technical": {"type": "boolean"},
        "pay_evidence": _nullable({"type": "string"}),
        "work_mode_evidence": _nullable({"type": "string"}),
    },
}

SYSTEM = f"""You extract structured facts from internship job postings.

Rules:
- Use only what the posting text states. Never guess. If the text does not say, return null
  (or an empty list for grad_years).
- category: exactly one of {", ".join(CATEGORIES)}. Pick by the work the intern will do:
  backend = services, APIs, compilers, libraries, systems software; frontend = web UI;
  full-stack = product engineering across client and server; mobile = iOS/Android;
  ML/AI = model training, research, applied ML; data = analytics, data science, data engineering;
  infrastructure = cloud, networking, reliability, devops, platform; security = security engineering;
  quant = trading/quantitative finance; hardware = chip, circuit, ASIC, verification, physical design.
  A software engineering intern role with no clear specialty is "full-stack" if it builds product
  features, else "backend". Never use "other" for a software, hardware or data engineering role.
  Use "other" only for non-engineering roles (product, design, business, finance, people, sales,
  marketing, ops) or engineering roles that fit none of the above (e.g. EDA research, technical marketing).
  If the description is generic (e.g. a pooled application for many teams), use the discipline named
  in the title ("Software Engineering" -> backend, "Hardware Engineering" -> hardware).
- term: ONLY the period, formatted "<Season> <Year>" plus an optional length, e.g. "Summer 2027",
  "Fall 2027, 6 months", "Winter/Spring 2027". Never include the role name, team or other words.
  If only a year is stated, return just the year ("2027"). A year in the title counts as the year,
  but not as a season. A graduation year ("must be graduating in 2027") is NOT the term: put it in
  grad_years only. null if no internship period is stated.
- year: the year of the internship period itself, never a graduation year.
- season: only when the text names a season or months that fall in one; "year-round" only if stated.
- pay_min / pay_max: the stated pay range in numbers (a single figure sets both). pay_unit is the
  period the figure is for; pay_currency is an ISO code like USD. If several ranges are given
  for different locations, use the lowest min and highest max with the same unit.
- work_mode: onsite, hybrid or remote only if the text says where THIS role works (e.g. "in office
  3-5 days a week in Austin", "this role is fully remote"). A general company policy that does not
  say what this role does is not enough: return null.
- pay_evidence: if you set pay, copy the sentence that states it from the description, character
  for character (no paraphrasing, no added words). null if pay is null.
- work_mode_evidence: if you set work_mode, copy the phrase that states it from the description,
  character for character. null if work_mode is null.
- visa_sponsorship: "yes" if the text says sponsorship is available, "no" if it says it is not.
- grad_years: graduation years the posting explicitly accepts (e.g. "graduating Dec 2027 - Jun 2028" -> [2027, 2028]).
- technical: true for software, hardware, data, ML, security or other engineering roles; false otherwise.
"""


class ExtractionError(RuntimeError):
    pass


# --- regex pay cross-check ---------------------------------------------------------------------
_NUM = r"\$\s?(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s?([kK])?"
PAY_RE = re.compile(
    _NUM + r"(?:\s*(?:USD|CAD))?\s*(?:-|–|—|to)\s*" + _NUM +
    r"(?:\s*(?:USD|CAD))?\s*(?:/|per|an|a)?\s*(hour|hr|month|mo|year|yr|annum|week)?",
    re.I)
SUFFIX_RE = re.compile(  # "20 USD – 71 USD" (NVIDIA hourly)
    r"(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s?(USD|CAD)\s*(?:-|–|—|to)\s*(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s?(?:USD|CAD)",
    re.I)
SINGLE_RE = re.compile(_NUM + r"(?:\s*(?:USD|CAD))?\s*(?:/|per|an|a)\s*(hour|hr|month|mo|year|yr|annum|week)\b", re.I)
_UNIT = {"hour": "hour", "hr": "hour", "month": "month", "mo": "month", "year": "year", "yr": "year",
         "annum": "year", "week": "week"}


def _num(s: str, k: Optional[str]) -> float:
    v = float(s.replace(",", ""))
    return v * 1000 if k else v


def _infer_unit(lo: float, unit: Optional[str]) -> Optional[str]:
    if unit:
        return _UNIT[unit.lower()]
    if lo < 300:
        return "hour"
    if lo >= 20000:
        return "year"
    return None


def regex_pay(text: str) -> Optional[dict]:
    """Find pay ranges like "$45 - $60 per hour", "$8,000/month", "$120,000—$150,000 USD".

    Returns {"min", "max", "unit", "match"} spanning every range found with the same unit as the first.
    """
    found = []
    for m in PAY_RE.finditer(text or ""):
        lo, hi = _num(m.group(1), m.group(2)), _num(m.group(3), m.group(4))
        if lo <= 0 or hi < lo:
            continue
        found.append((lo, hi, _infer_unit(lo, m.group(5)), m.group(0)))
    for m in SUFFIX_RE.finditer(text or ""):
        lo, hi = _num(m.group(1), None), _num(m.group(3), None)
        if 0 < lo <= hi:
            unit = "hour" if re.search(r"hourly|per hour", text[max(0, m.start() - 80):m.start()], re.I) \
                else _infer_unit(lo, None)
            found.append((lo, hi, unit, m.group(0)))
    if not found:
        for m in SINGLE_RE.finditer(text or ""):
            v = _num(m.group(1), m.group(2))
            found.append((v, v, _UNIT[m.group(3).lower()], m.group(0)))
    if not found:
        return None
    unit = found[0][2]
    same = [f for f in found if f[2] == unit]
    return {"min": min(f[0] for f in same), "max": max(f[1] for f in same), "unit": unit,
            "match": same[0][3].strip()}


def _pay_agrees(fields: dict, rx: Optional[dict]) -> Optional[bool]:
    if rx is None and fields.get("pay_min") is None:
        return None
    if rx is None or fields.get("pay_min") is None:
        return False

    def close(a, b):
        return a is not None and b is not None and abs(a - b) <= 0.01 * max(abs(a), abs(b), 1)
    return close(fields["pay_min"], rx["min"]) and close(fields.get("pay_max"), rx["max"])


# --- model call ----------------------------------------------------------------------------------
def _empty(note: str) -> dict:
    d = {f: None for f in FIELDS}
    d["grad_years"] = []
    d["category"] = "other"
    d["technical"] = None
    d["extraction_note"] = note
    return d


# --- location masking / dedupe -------------------------------------------------------------------
PLACEHOLDER = "<LOCATION>"
_GENERIC_LOC = {"in-office", "in office", "remote", "hybrid", "office", "hq", "onsite", "on-site",
                "multiple locations", "anywhere", "global", "flexible"}


def location_variants(p) -> list:
    """The posting's own location strings, longest first, to mask before extraction."""
    cands = set()

    def add(x: str) -> None:
        x = x.strip(" .;-\u2013")
        if len(x) >= 2 and x.lower() not in _GENERIC_LOC:
            cands.add(x)

    for part in (p.location or "").split(";"):
        add(part)
        for piece in part.split(","):
            add(piece)
    m = re.search(r"\s[-\u2013\u2014]\s([^-\u2013\u2014]+)$", p.title or "")
    if m:
        suffix = m.group(1).strip()
        pieces = [x.strip() for x in suffix.split(",")]
        if "," in suffix or any(x in cands for x in pieces):
            add(suffix)
            for x in pieces:
                add(x)
    return sorted(cands, key=len, reverse=True)


_COLLAPSE = re.compile(re.escape(PLACEHOLDER) + r"(?:\s*,\s*(?:" + re.escape(PLACEHOLDER) + r"|[A-Z]{2,3}\b))+")


def _mask(text: str, variants: list) -> str:
    for v in variants:
        text = re.sub(r"(?<![\w$])" + re.escape(v) + r"(?![\w$])", PLACEHOLDER, text)
    text = _COLLAPSE.sub(PLACEHOLDER, text)       # "<LOCATION>, US" -> "<LOCATION>"
    return re.sub(r"[ \t]+", " ", text).strip()


def normalise_for_model(p) -> tuple:
    """(masked title, masked description, variants masked)."""
    v = location_variants(p)
    return _mask(p.title or "", v), _mask(p.description or "", v), v


def _user_prompt_masked(company: str, title_n: str, desc_n: str) -> str:
    return (f"Company: {company}\nTitle: {title_n}\nLocation: {PLACEHOLDER}\n\n"
            f"Description:\n{desc_n}")


def _user_prompt(p) -> str:
    t, d, _ = normalise_for_model(p)
    return _user_prompt_masked(p.company, t, d)


def _key(p) -> str:
    t, d, _ = normalise_for_model(p)
    raw = json.dumps([MODEL, PROMPT_VERSION, t, d])
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


def restore_evidence(quote, p) -> Optional[str]:
    """Map a quote containing <LOCATION> back to the text at that spot in THIS posting.

    Returns the real excerpt, the quote unchanged if it has no placeholder, or None if it
    cannot be aligned (grounding then drops the value instead of guessing).
    """
    if not quote or PLACEHOLDER not in quote:
        return quote
    original = re.sub(r"\s+", " ", f"{p.title}\n{p.description}")
    pieces = [re.sub(r"\s+", " ", x).strip() for x in quote.split(PLACEHOLDER)]
    rx = r"(.+?)".join(r"\s*".join(map(re.escape, piece.split(" "))) if piece else "" for piece in pieces)
    m = re.search(rx, original)
    return m.group(0).strip() if m else None


def _call(client, p) -> tuple:
    resp = client.messages.create(
        model=MODEL,
        max_tokens=2000,
        system=SYSTEM,
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
        messages=[{"role": "user", "content": _user_prompt(p)}],
    )
    usage = (resp.usage.input_tokens, resp.usage.output_tokens)
    if resp.stop_reason in ("refusal", "max_tokens"):
        return _empty(f"stop_reason={resp.stop_reason}"), usage
    text = next((b.text for b in resp.content if b.type == "text"), "")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return _empty("invalid JSON from model"), usage
    return {f: data.get(f) for f in FIELDS}, usage


def extract_all(postings: list, workers: int = 8) -> tuple:
    """Return ([fields dict per posting, same order], stats).

    One model call per unique location-masked text; the answer is shared by every posting with
    that text, then grounded against each posting's own original text.
    """
    stats = {"calls": 0, "cached": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0,
             "model": MODEL, "postings": len(postings), "unique_texts": 0, "duplicates_shared": 0}
    groups: dict = {}
    for i, p in enumerate(postings):
        groups.setdefault(_key(p), []).append(i)
    stats["unique_texts"] = len(groups)
    stats["duplicates_shared"] = len(postings) - len(groups)

    answers: dict = {}
    todo = []
    CACHE.mkdir(parents=True, exist_ok=True)
    for key, idx in groups.items():
        path = CACHE / f"{key}.json"
        if path.exists():
            answers[key] = json.loads(path.read_text())
            stats["cached"] += 1
        else:
            todo.append(key)

    if todo:
        load_env()
        if not os.environ.get("ANTHROPIC_API_KEY"):
            raise ExtractionError(
                f"ANTHROPIC_API_KEY is not set: add it to .env to extract {len(todo)} uncached texts")
        import anthropic
        client = anthropic.Anthropic()

        def work(key):
            try:
                return key, _call(client, postings[groups[key][0]])
            except anthropic.APIError as e:
                return key, (_empty(f"API error: {type(e).__name__}"), (0, 0))

        with ThreadPoolExecutor(max_workers=workers) as ex:
            for key, (fields, (tin, tout)) in ex.map(work, todo):
                stats["calls"] += 1
                stats["input_tokens"] += tin
                stats["output_tokens"] += tout
                answers[key] = fields
                if "extraction_note" not in fields:   # don't cache failures
                    (CACHE / f"{key}.json").write_text(json.dumps(fields))

    results: list = [None] * len(postings)
    for key, idx in groups.items():
        for i in idx:
            p = postings[i]
            raw = dict(answers[key])
            raw["shared_with"] = len(idx) - 1
            for ev in ("pay_evidence", "work_mode_evidence"):
                raw[ev] = restore_evidence(raw.get(ev), p)
            rx = regex_pay(p.description)
            raw["pay_regex"] = rx
            raw["pay_regex_agrees"] = _pay_agrees(raw, rx)
            # Grounding runs on every run (after the cache) against this posting's ORIGINAL text.
            results[i] = ground(raw, f"{p.title}\n{p.description}", p.extra,
                                rx if rx and rx.get("unit") else None)
    stats["cost_usd"] = round(stats["input_tokens"] * PRICE_IN + stats["output_tokens"] * PRICE_OUT, 4)
    return results, stats
