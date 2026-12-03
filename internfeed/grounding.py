"""Grounding: a value is kept only if the posting text (or the board's own structured data) supports it.

These rules don't depend on any particular company or listing:

pay
  1. The model must return `pay_evidence`, a verbatim quote from the description.
  2. The quote must occur in the description (after normalising whitespace, dashes and quotes).
  3. Every extracted number (pay_min, pay_max) must occur inside that quote, in any common
     written form (10500, 10,500, 10.5k, 10k).
  If any check fails, all pay fields are cleared and `pay_source` says why.
  If the model returns no pay but the deterministic regex finds a "$/USD a-b per unit" range,
  that range is used (`pay_source = "regex"`); the regex reads only the text, so it is grounded.

work_mode
  1. If the job board publishes a structured work-mode field (Lever `workplaceType`, Workday
     `remoteType`), that value is used (`work_mode_source = "board"`).
  2. Otherwise the model's value is kept only if it returned `work_mode_evidence`, a verbatim
     quote that occurs in the description (`work_mode_source = "text"`).
  3. Otherwise work_mode is empty.

Nothing is ever inferred from the company name, location or other postings.
"""
from __future__ import annotations

import re
from typing import Optional

PAY_FIELDS = ("pay_min", "pay_max", "pay_currency", "pay_unit")
MIN_QUOTE = 6


def norm(s: str) -> str:
    s = s or ""
    s = s.replace("–", "-").replace("—", "-").replace("−", "-")
    s = s.replace("‘", "'").replace("’", "'").replace("“", '"').replace("”", '"')
    s = s.replace("\xa0", " ")
    return re.sub(r"\s+", " ", s).strip().lower()


def quote_in_text(quote: Optional[str], text: str) -> bool:
    """True if `quote` is a real (non-trivial) excerpt of `text`."""
    q = norm(quote or "").strip(" .…\"'")
    if len(q) < MIN_QUOTE:
        return False
    if q in norm(text):
        return True
    # tolerate an elided middle ("... salary is ... $6,700/month"): every fragment must occur in order
    parts = [x.strip() for x in re.split(r"\.\.\.|…", q) if len(x.strip()) >= MIN_QUOTE]
    if len(parts) < 2:
        return False
    t, pos = norm(text), 0
    for part in parts:
        pos = t.find(part, pos)
        if pos < 0:
            return False
        pos += len(part)
    return True


def number_forms(x: float) -> list:
    """Ways a number can be written in a posting."""
    n = int(round(x))
    forms = {f"{n:,}", str(n)}
    if abs(x - n) > 1e-9:
        forms.add(f"{x:.2f}".rstrip("0").rstrip("."))
    if n >= 1000 and n % 100 == 0:
        forms.add(f"{n / 1000:g}k")
    return sorted(forms, key=len, reverse=True)


def number_in(x: float, text: str) -> bool:
    t = norm(text)
    return any(re.search(r"(?<![\d,.])" + re.escape(f.lower()) + r"(?![\d]|[.,]\d)", t) for f in number_forms(x))


BOARD_MODES = {"onsite": "onsite", "on-site": "onsite", "on site": "onsite", "in office": "onsite",
               "hybrid": "hybrid", "remote": "remote", "flexible": None, "unspecified": None}


def board_work_mode(extra: dict) -> Optional[str]:
    """Structured work-mode value published by the job board, if any."""
    for key in ("workplaceType", "remoteType"):
        v = (extra or {}).get(key)
        if not v:
            continue
        v = str(v).strip().lower()
        if v in BOARD_MODES:
            return BOARD_MODES[v]
        for word, mode in (("remote", "remote"), ("hybrid", "hybrid"), ("site", "onsite"), ("office", "onsite")):
            if word in v:
                return mode
    return None



# --- money amounts: a number only counts as pay if a currency marker is attached to it ----------
_CUR_PREFIX = r"(?P<pre>US\$|USD\s?|C\$|CA\$|CAD\s?|S\$|SGD\s?|A\$|AUD\s?|€|EUR\s?|£|GBP\s?|\$)"
_AMT = r"(?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)\s?(?P<k>[kK]\b)?"
_CUR_SUFFIX = r"\s?(?P<suf>USD|CAD|SGD|AUD|EUR|GBP)\b"
_AMT2 = _AMT.replace("?P<num>", "?P<num2>").replace("?P<k>", "?P<k2>")
_MONEY = re.compile(rf"{_CUR_PREFIX}\s?{_AMT}|{_AMT2}{_CUR_SUFFIX}")
_RANGE_TAIL = re.compile(r"\s*(?:-|to)\s*(?:US\$|C\$|S\$|A\$|\$|€|£)?\s?(?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)\s?(?P<k>[kK]\b)?")
_CODES = {"US$": "USD", "USD": "USD", "C$": "CAD", "CA$": "CAD", "CAD": "CAD", "S$": "SGD", "SGD": "SGD",
          "A$": "AUD", "AUD": "AUD", "€": "EUR", "EUR": "EUR", "£": "GBP", "GBP": "GBP", "$": "$"}
_DOLLARS = {"USD", "CAD", "SGD", "AUD", "NZD", "HKD"}
UNIT_WORDS = {
    "hour": r"\bhour|\bhr\b|\bhourly\b|/\s?h\b",
    "week": r"\bweek|\bwk\b|\bweekly\b",
    "month": r"\bmonth|\bmo\b|\bmonthly\b",
    "year": r"\byear|\byr\b|\bannual|\bannum\b|\bannually\b|\bannualized\b",
}


def _val(num: str, k: Optional[str]) -> float:
    v = float(num.replace(",", ""))
    return v * 1000 if k else v


# A unit is bound to an amount only by the words right next to it:
#   after  : "$150,000 per year", "$45/hr", "€2,450 monthly", "20 USD - 71 USD an hour"
#   before : "the monthly salary is €2,450", "expected hourly rate ... is 20 USD - 71 USD"
#            (same clause only: no ".", ";" or other amount in between, at most 60 characters)
_UNIT_KEY = {"hour": "hour", "hr": "hour", "h": "hour", "hourly": "hour",
             "week": "week", "wk": "week", "weekly": "week",
             "month": "month", "mo": "month", "monthly": "month",
             "year": "year", "yr": "year", "annum": "year", "annual": "year", "annually": "year",
             "yearly": "year", "annualized": "year", "annualised": "year"}
_UNIT_AFTER = re.compile(
    r"\s*(?:USD|CAD|SGD|AUD|EUR|GBP)?\s*(?:(?:/|per|an?|each)\s*(hour|hr|h|week|wk|month|mo|year|yr|annum)\b"
    r"|(hourly|weekly|monthly|annually|yearly|annualized|annualised)\b)", re.I)
_UNIT_BEFORE = re.compile(r"\b(hourly|weekly|monthly|annual|annualized|annualised|yearly)\b|"
                          r"\bper (hour|week|month|year|annum)\b", re.I)


def _unit_after(q: str, pos: int):
    m = _UNIT_AFTER.match(q, pos)
    return _UNIT_KEY[(m.group(1) or m.group(2)).lower()] if m else None


def _unit_before(q: str, start: int, floor: int):
    lo = max(floor, start - 60)
    clause = re.split(r"[.;]", q[lo:start])[-1]
    hits = list(_UNIT_BEFORE.finditer(clause))
    if not hits:
        return None
    h = hits[-1]
    return _UNIT_KEY[(h.group(1) or h.group(2)).lower()]


def bound_amounts(quote: str) -> list:
    """[(value, currency code or "$", bound unit or None)] for every currency-marked amount."""
    q = (quote or "").replace("\u2013", "-").replace("\u2014", "-")
    out, prev_end = [], 0
    for m in _MONEY.finditer(q):
        if m.start() < prev_end:      # the second half of a range already read
            continue
        marker = (m.group("pre") or m.group("suf") or "").strip()
        code = _CODES.get(marker if marker in ("€", "£") else marker.upper(), "$")
        num, k = (m.group("num"), m.group("k")) if m.group("pre") else (m.group("num2"), m.group("k2"))
        vals, end = [_val(num, k)], m.end()
        tail = _RANGE_TAIL.match(q, m.end())
        if tail:
            vals.append(_val(tail.group("num"), tail.group("k") or k))
            end = tail.end()
            # "20 USD - 71 USD": the second marker is part of the range
            suf = re.match(r"\s?(?:USD|CAD|SGD|AUD|EUR|GBP)\b", q[end:])
            end += suf.end() if suf else 0
        unit = _unit_after(q, end) or _unit_before(q, m.start(), prev_end)
        out.extend((v, code, unit) for v in vals)
        prev_end = end
    return out


def money_amounts(quote: str) -> list:
    """[(value, currency code or "$")] for every currency-marked amount in `quote` (incl. "$45-60")."""
    return [(v, c) for v, c, _ in bound_amounts(quote)]


def _same(a: float, b: float) -> bool:
    return abs(a - b) <= 0.005 * max(abs(a), abs(b), 1)


def check_pay(f: dict) -> str:
    """'text' if the pay fields are supported by f['pay_evidence'], else the reason they are not.

    May clear pay_unit / pay_currency (set to None) when the quote doesn't state them.
    """
    ev = f.get("pay_evidence") or ""
    bound = bound_amounts(ev)
    amounts = [(v, c) for v, c, _ in bound]
    lo, hi = f.get("pay_min"), f.get("pay_max")
    if lo is not None and hi is not None and lo > hi:
        return "dropped: pay_min > pay_max"
    for v in (lo, hi):
        if v is not None and not any(_same(v, a) for a, _ in amounts):
            return "dropped: number not a money amount in evidence quote"
    # currency must agree with the marker(s) on the matched amounts
    used = {c for a, c in amounts if any(v is not None and _same(v, a) for v in (lo, hi))}
    cur = (f.get("pay_currency") or "").upper() or None
    if cur:
        ok = cur in used or ("$" in used and cur in _DOLLARS)
        if not ok:
            if used - {"$"}:
                return "dropped: currency contradicts evidence quote"
            f["pay_currency"] = None
    elif used and used != {"$"} and len(used) == 1:
        f["pay_currency"] = next(iter(used))
    # unit must be the one bound to the published amount(s) by the words next to them
    unit = f.get("pay_unit")
    units = {u for v in (lo, hi) if v is not None for a, _, u in bound if _same(v, a)}
    units.discard(None)
    if unit:
        if unit not in units:
            if units:
                return "dropped: unit not bound to the amount in evidence quote"
            f["pay_unit"] = None      # the quote doesn't attach any unit to this amount
    elif len(units) == 1:
        f["pay_unit"] = next(iter(units))
    return "text"


MODE_CUES = {
    "remote": r"\bremote|work from (?:home|anywhere)|\bwfh\b",
    "hybrid": r"\bhybrid\b|\bdays? (?:a|per|each) week\b",
    "onsite": r"\boffice\b|\bon-?site\b|\bin[- ]person\b|\bpresent at\b|\bon location\b",
}


def mode_supported(mode: str, quote: str) -> bool:
    """The label must be one the quote can support (e.g. 'remote' needs a remote cue)."""
    q = norm(quote)
    if mode == "hybrid":
        return bool(re.search(MODE_CUES["hybrid"], q)) or (
            bool(re.search(MODE_CUES["remote"], q)) and bool(re.search(MODE_CUES["onsite"], q)))
    return bool(re.search(MODE_CUES.get(mode, r"$^"), q))


_DAYS = re.compile(r"\b([1-5])\s*(?:-|to)?\s*([1-5])?\s*days?\s*(?:a|per|each)\s*week\b")


def mode_from_days(quote: Optional[str]) -> Optional[str]:
    """Consistent label for "N(-M) days a week [in office]" quotes: 5 days -> onsite, fewer -> hybrid.

    The same sentence must always get the same label, whatever the model said.
    """
    q = norm(quote or "")
    if "remote" in q:
        return None
    m = _DAYS.search(q)
    if not m or not re.search(r"office|on-?site|in person|in-person", q):
        return None
    lo = int(m.group(1))
    return "onsite" if lo >= 5 else "hybrid"


def ground(fields: dict, description: str, extra: Optional[dict] = None,
           regex_pay: Optional[dict] = None) -> dict:
    """Return a copy of `fields` with ungrounded pay/work-mode values cleared and sources recorded."""
    f = dict(fields)

    # --- pay
    nums = [v for v in (f.get("pay_min"), f.get("pay_max")) if v is not None]
    ev = f.get("pay_evidence")
    if nums:
        if not quote_in_text(ev, description):
            reason = "dropped: no verbatim evidence quote" if not ev else "dropped: evidence quote not in text"
        else:
            reason = check_pay(f)
        if reason != "text":
            f["pay_dropped"] = {k: f.get(k) for k in PAY_FIELDS}
            for k in PAY_FIELDS:
                f[k] = None
            f["pay_evidence"] = None
        f["pay_source"] = reason
    elif regex_pay and regex_pay.get("match"):
        cand = dict(f, pay_min=regex_pay["min"], pay_max=regex_pay["max"], pay_unit=regex_pay["unit"],
                    pay_currency=None, pay_evidence=regex_pay["match"])
        if regex_pay["min"] == regex_pay["max"] or check_pay(cand) != "text" or not cand.get("pay_unit"):
            # single-figure or unit-less regex hits are too ambiguous to publish without the model
            f["pay_source"], f["pay_evidence"] = None, None
        else:
            f.update({k: cand[k] for k in PAY_FIELDS}, pay_source="regex", pay_evidence=cand["pay_evidence"])
    else:
        f["pay_source"] = None
        f["pay_evidence"] = None

    # --- work mode
    board = board_work_mode(extra or {})
    mev = f.get("work_mode_evidence")
    if board:
        if f.get("work_mode") and f["work_mode"] != board:
            f["work_mode_model"] = f["work_mode"]
        f["work_mode"], f["work_mode_source"] = board, "board"
    elif f.get("work_mode"):
        if quote_in_text(mev, description) and not mode_supported(f["work_mode"], mev) \
                and not mode_from_days(mev):
            f["work_mode_dropped"] = f["work_mode"]
            f["work_mode"], f["work_mode_evidence"] = None, None
            f["work_mode_source"] = "dropped: label not supported by evidence quote"
        elif quote_in_text(mev, description):
            f["work_mode_source"] = "text"
            by_days = mode_from_days(mev)
            if by_days and by_days != f["work_mode"]:
                f["work_mode_model"], f["work_mode"] = f["work_mode"], by_days
        else:
            f["work_mode_dropped"] = f["work_mode"]
            f["work_mode"], f["work_mode_evidence"] = None, None
            f["work_mode_source"] = "dropped: no verbatim evidence quote" if not mev else "dropped: evidence quote not in text"
    else:
        f["work_mode_source"], f["work_mode_evidence"] = None, None
    return f


def audit(postings: list, fields: list) -> dict:
    """Independently re-check every published pay / work-mode value. Run on every CLI run.

    Returns counts per source, values dropped as ungrounded, and `failures`: published values that
    do not pass re-verification (must be 0; the CLI exits non-zero otherwise).
    """
    out = {"pay": {}, "work_mode": {}, "dropped": 0, "failures": []}
    for p, f in zip(postings, fields):
        if not f:
            continue
        text = f"{p.title}\n{p.description}"
        label = f"{p.company}:{p.source_id}"
        nums = [v for v in (f.get("pay_min"), f.get("pay_max")) if v is not None]
        if nums:
            src = f.get("pay_source")
            out["pay"][src] = out["pay"].get(src, 0) + 1
            ev = f.get("pay_evidence") or ""
            bound = bound_amounts(ev)
            ok = src in ("text", "regex") and quote_in_text(ev, text) and \
                all(any(_same(v, a) for a, _, _ in bound) for v in nums) and \
                (not f.get("pay_unit") or f["pay_unit"] in {u for v in nums for a, _, u in bound if _same(v, a)})
            if not ok:
                out["failures"].append((label, "pay", nums, ev))
        mode = f.get("work_mode")
        if mode:
            src = f.get("work_mode_source")
            out["work_mode"][src] = out["work_mode"].get(src, 0) + 1
            ev = f.get("work_mode_evidence")
            ok = (src == "board" and board_work_mode(p.extra) == mode) or (
                src == "text" and quote_in_text(ev, text)
                and (mode_supported(mode, ev) or mode_from_days(ev) == mode))
            if not ok:
                out["failures"].append((label, "work_mode", mode, ev))
        out["dropped"] += bool(f.get("pay_dropped")) + bool(f.get("work_mode_dropped"))
    return out
