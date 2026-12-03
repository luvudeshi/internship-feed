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
    return any(re.search(r"(?<![\d,.])" + re.escape(f.lower()) + r"(?![\d])", t) for f in number_forms(x))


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
        elif not all(number_in(v, ev) for v in nums):
            reason = "dropped: number not in evidence quote"
        else:
            reason = "text"
        if reason != "text":
            f["pay_dropped"] = {k: f.get(k) for k in PAY_FIELDS}
            for k in PAY_FIELDS:
                f[k] = None
            f["pay_evidence"] = None
        f["pay_source"] = reason
    elif regex_pay:
        f.update(pay_min=regex_pay["min"], pay_max=regex_pay["max"], pay_unit=regex_pay["unit"],
                 pay_currency=f.get("pay_currency") or "USD", pay_source="regex",
                 pay_evidence=regex_pay.get("match"))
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
        if quote_in_text(mev, description):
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
