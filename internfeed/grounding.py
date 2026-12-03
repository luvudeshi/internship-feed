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


def quote_context(quote: Optional[str], text: str) -> str:
    """The quote widened to the full sentence(s) it sits in, in normalised text.

    Scope checks (negation, customer visits, company policy) read this, so a quote clipped to
    "You will go onsite" is still judged with the "... to meet customers" that follows it.
    Returns "" when the quote is not in the text.
    """
    if not quote_in_text(quote, text):
        return ""
    q, t = norm(quote).strip(" .…\"'"), norm(text)
    parts = [x.strip() for x in re.split(r"\.\.\.|…", q) if x.strip()] if q not in t else [q]
    start = t.find(parts[0])
    end, pos = start, start
    for part in parts:
        pos = t.find(part, pos)
        end = pos + len(part)
        pos = end
    lo = max(t.rfind(c, 0, start) for c in ".;!?") + 1
    his = [i for i in (t.find(c, end) for c in ".;!?") if i != -1]
    return t[lo:(min(his) + 1) if his else len(t)].strip()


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


# Work-mode cues. Each must be a phrase about WHERE someone works, not just a word:
#   "hybrid climate models" is not hybrid; "remote sensing" is not remote; "go onsite to customers" is
#   travel, not an onsite role; "This role is not remote" negates its cue.
MODE_CUES = {
    "remote": r"\bremote\b(?![- ](?:sensing|control|access|desktop|procedures?|monitoring|management|"
              r"servers?|operations?|vehicles?|teams?\b))|\bwork(?:ing)? from (?:home|anywhere)\b|\bwfh\b"
              r"|\bfully distributed\b",
    "hybrid": r"\bhybrid (?:role|position|schedule|work(?:ing)?|arrangement|basis|environment|setup|"
              r"policy|model of work|internship|opportunity|location)\b|\bon a hybrid\b|\(\s*hybrid\s*\)"
              r"|[-–|:]\s*hybrid\b|\bhybrid\s*[-–|,(]|^\s*hybrid\s*$"
              r"|\bhybrid\b(?=[^.;]{0,40}\b(?:offices?|remote|on-?site|in[- ]person|days?)\b)",
    "onsite": r"\b(?:in|at|from|to|into) (?:the |our |an? |one of our )?(?:[a-z]+ ){0,3}offices?\b"
              r"|\boffice[- ]based\b|\bin[- ]office\b|\bon-?site\b|\bin[- ]person\b|\bpresent at\b"
              r"|\bon location\b",
}
_NEG_WORDS = {"not", "no", "non", "never", "isn't", "isnt", "aren't", "cannot", "can't", "won't",
              "without", "nor"}
_VISIT_WHO = r"(?:customers?|clients?|partners?|vendors?|users?)'?"
_VISIT_BEFORE = re.compile(r"\b(?:go|goes|going|went|travel(?:s|ling|ing)?|visit(?:s|ing)?|trips?)\s+(?:to\s+)?$")
_VISIT_AFTER = re.compile(r"^\s*(?:to|with|at|for)\b[^.;,]{0,30}\b" + _VISIT_WHO)


def _is_visit(q: str, m) -> bool:
    """The onsite cue is a customer visit or travel ("go onsite to meet customers", "travel to client
    offices"), not where the role is based. Only the cue's own phrase counts, so "present at HQ, with
    weekly visits to stores" stays onsite."""
    before = q[max(0, m.start() - 25):m.start()]
    return bool(re.search(r"\b" + _VISIT_WHO + r"\b", m.group(0)) or _VISIT_BEFORE.search(before)
                or _VISIT_AFTER.search(q[m.end():m.end() + 50]))


def _location_only(q: str, m) -> bool:
    """"based in our New York office" names a location, not an onsite/hybrid/remote arrangement."""
    return bool(re.search(r"\b(?:based|located|headquartered|sits?)\s+(?:in|at|out of)?\s*$",
                          q[max(0, m.start() - 20):m.start()]))
# a quote about company policy or the workforce at large, not about this role
_COMPANY = re.compile(r"\b(?:our|the) (?:company|employees|staff|teams|people|workforce)\b|\beveryone\b"
                      r"|\b(?:all|many|most) (?:of our )?(?:employees|teams|staff|engineers)\b|\bemployees\b"
                      r"|\b(?:remote|office|hybrid)[- ]first\b|\bwe encourage\b|\bacross the company\b"
                      r"|\bcompany[- ]wide\b")
_ROLE = re.compile(r"\b(?:this|the) (?:role|position|internship|job|opportunity|intern|program(?:me)?)\b"
                   r"|\binterns?\b|\byou(?:'ll|'re| will| must| would| can| are| should)?\b"
                   r"|\b(?:successful )?candidates?\b")


def _clause(q: str, start: int, end: int) -> str:
    """The clause (between . ; ! ? or newline) containing q[start:end]."""
    lo = max(q.rfind(c, 0, start) for c in ".;!?\n") + 1
    his = [i for i in (q.find(c, end) for c in ".;!?\n") if i != -1]
    return q[lo:min(his) if his else len(q)]


def _negated(q: str, start: int) -> bool:
    """A negation word among the three words before the cue, inside the same clause ("is not remote",
    "non-remote", "no remote work")."""
    before = q[max(q.rfind(c, 0, start) for c in ".;!?,\n") + 1:start]
    words = re.findall(r"[a-z']+", before.replace("-", " "))[-3:]
    return any(w in _NEG_WORDS for w in words)


def _cue_hits(mode: str, q: str) -> tuple:
    """(usable, negated, company-scoped) cue matches for one mode in a normalised quote.

    Each cue is judged by its own clause, so a role word in a neighbouring sentence cannot rescue a
    company-policy sentence.
    """
    good, neg, company = [], [], []
    for m in re.finditer(MODE_CUES[mode], q):
        clause = _clause(q, m.start(), m.end())
        if _negated(q, m.start()):
            neg.append(m.group(0))
        elif company_only(clause):
            company.append(m.group(0))
        elif mode == "onsite" and (_is_visit(q, m) or _location_only(q, m)):
            continue                    # travel to customers / a location name, not where the role works
        else:
            good.append(m.group(0))
    return good, neg, company


def company_only(quote: Optional[str]) -> bool:
    """True when the quote talks about the company or its employees and never about this role."""
    q = norm(quote or "")
    return bool(_COMPANY.search(q)) and not _ROLE.search(q)


def mode_supported(mode: str, quote: str) -> bool:
    """The label must be one the quote supports with a non-negated, role-level cue."""
    q = norm(quote or "")
    if mode not in MODE_CUES:
        return False
    if mode == "hybrid":
        return bool(_cue_hits("hybrid", q)[0]) or (bool(_cue_hits("remote", q)[0]) and bool(_cue_hits("onsite", q)[0]))
    return bool(_cue_hits(mode, q)[0])


def check_mode_in(mode: Optional[str], quote: Optional[str], text: str) -> tuple:
    """check_mode on the quote, then re-checked on the full sentence(s) around it in `text`.

    The label comes from the quote alone; the wider sentence can only veto it (a negation, customer
    visit or company-policy wording that the clipped quote left out), never supply a different one.
    """
    if not quote_in_text(quote, text):
        return None, "dropped: no verbatim evidence quote" if not quote else "dropped: evidence quote not in text"
    m, why = check_mode(mode, quote)
    if not m:
        return None, why
    m2, why2 = check_mode(m, quote_context(quote, text))
    if m2 != m:
        return None, why2 if not m2 else "dropped: full sentence gives a different label"
    return m, "text"


def check_mode(mode: Optional[str], quote: Optional[str]) -> tuple:
    """Validate a text-derived work mode against its quote. Returns (mode or None, reason).

    reason is "text" when kept, otherwise a "dropped: ..." string. A days-per-week sentence decides
    the label itself (5 days -> onsite, fewer -> hybrid) so the same sentence always gets the same label.
    """
    q = norm(quote or "")
    by_days = mode_from_days(q)
    if by_days:
        return by_days, "text"
    if mode_supported(mode, q):
        return mode, "text"
    hits = [_cue_hits(m, q) for m in MODE_CUES]
    if mode in MODE_CUES and _cue_hits(mode, q)[1]:
        return None, "dropped: label negated in evidence quote"
    if any(h[2] for h in hits) or company_only(q):
        return None, "dropped: evidence quote is about the company, not this role"
    return None, "dropped: label not supported by evidence quote"


_DAYS = re.compile(r"\b([1-5])\s*(?:-|to)?\s*([1-5])?\s*days?\s*(?:a|per|each)\s*week\b")


def mode_from_days(quote: Optional[str]) -> Optional[str]:
    """Consistent label for "N(-M) days a week [in office]" quotes: 5 days -> onsite, fewer -> hybrid.

    The same sentence must always get the same label, whatever the model said.
    """
    q = norm(quote or "")
    if "remote" in q:
        return None
    m = _DAYS.search(q)
    if m and (_negated(q, m.start()) or company_only(_clause(q, m.start(), m.end()))):
        return None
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
    mev, said = f.get("work_mode_evidence"), f.get("work_mode")
    text_mode, reason = None, None
    if said:
        text_mode, reason = check_mode_in(said, mev, description)
    f.pop("work_mode_conflict", None)
    if board:
        # the board's structured field wins, but a grounded text value that disagrees is flagged, not hidden
        if said and said != board:
            f["work_mode_model"] = said
        if text_mode and text_mode != board:
            f["work_mode_conflict"] = {"board": board, "text": text_mode, "evidence": mev}
        f["work_mode"], f["work_mode_source"] = board, "board"
        if not text_mode:
            f["work_mode_evidence"] = None
    elif said:
        if text_mode:
            if text_mode != said:
                f["work_mode_model"] = said
            f["work_mode"], f["work_mode_source"] = text_mode, "text"
        else:
            f["work_mode_dropped"] = said
            f["work_mode"], f["work_mode_evidence"], f["work_mode_source"] = None, None, reason
    else:
        f["work_mode_source"], f["work_mode_evidence"] = None, None
    return f


def audit(postings: list, fields: list) -> dict:
    """Independently re-check every published pay / work-mode value. Run on every CLI run.

    Returns counts per source, values dropped as ungrounded, and `failures`: published values that
    do not pass re-verification (must be 0; the CLI exits non-zero otherwise).
    """
    out = {"pay": {}, "work_mode": {}, "dropped": 0, "conflicts": [], "failures": []}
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
                src == "text" and check_mode_in(mode, ev, text) == (mode, "text"))
            if not ok:
                out["failures"].append((label, "work_mode", mode, ev))
        if f.get("work_mode_conflict"):
            out["conflicts"].append((label, f["work_mode_conflict"]))
        out["dropped"] += bool(f.get("pay_dropped")) + bool(f.get("work_mode_dropped"))
    return out
