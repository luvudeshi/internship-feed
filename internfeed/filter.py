"""What counts as an internship.

A posting counts if ANY of these hold, and it is not excluded below:
  1. Structured signal: the board itself marks it as an internship
     (Workday job type "Intern (Fixed Term)", Lever commitment containing "Intern").
  2. Title: contains intern / internship / co-op / apprentice(ship) / "summer analyst|engineer|student".
  3. Description (for titles that don't say "intern"): the text describes the role itself as an
     internship or a fixed summer student programme, e.g. "this internship", "our 12-week summer
     program", "co-op term". A passing mention ("our interns", "former intern") does not count.

Excluded: titles that say new grad / university graduate / senior / staff / principal / manager /
director / lead, and high-school programmes (not aimed at university students).
"""
from __future__ import annotations

import re
from typing import Optional

TITLE_RE = re.compile(
    r"\bintern(ship)?s?\b|\bco-?op\b|\bapprentice(ship)?\b|\bsummer (analyst|engineer|student|associate)\b",
    re.I)
DESC_RE = re.compile(
    r"\b(this|our|the) (paid |summer |fall |spring |winter )?(internship|co-?op)\b"
    r"|\b(1[0-6]|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen)[- ]week (paid )?(summer |fall |spring )?(internship|program|programme)\b"
    r"|\bco-?op (term|placement)\b",
    re.I)
EXCLUDE_RE = re.compile(
    r"\bnew ?grad|\buniversity grad|\bsenior\b|\bsr\.?\b|\bstaff\b|\bprincipal\b|\bmanager\b|\bdirector\b"
    r"|\blead\b|\bhigh school\b",
    re.I)
HARD_EXCLUDE_RE = re.compile(r"\bnew ?grad|\buniversity grad|\bhigh school\b", re.I)


def intern_reason(title: str, description: str = "", signal: Optional[str] = None) -> Optional[str]:
    """Return why the posting counts as an internship ('signal'|'title'|'description'), or None."""
    if HARD_EXCLUDE_RE.search(title):
        return None
    if TITLE_RE.search(title):          # "Product Manager Intern" is still an internship
        return "title"
    if EXCLUDE_RE.search(title):
        return None
    if signal:
        return "signal"
    if description and DESC_RE.search(description):
        return "description"
    return None
