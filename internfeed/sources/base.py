from __future__ import annotations

import html
import re
from dataclasses import asdict, dataclass, field
from typing import Optional


@dataclass
class Posting:
    company: str
    source: str            # greenhouse | lever | workday
    source_id: str         # the board's own job ID
    title: str
    location: str
    date_posted: Optional[str]   # ISO date when the source gives one, else the source's text
    apply_url: str
    description: str = ""  # plain text
    intern_signal: Optional[str] = None  # structured field that marks it as an internship, if any
    extra: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class SourceResult:
    company: str
    source: str
    postings: list            # internship postings after the source-level filter
    site_total: Optional[int]  # what the site itself reports for the query we ran
    fetched_total: int         # how many listings we actually read for that query
    note: str = ""


_TAG = re.compile(r"<[^>]+>")
_BLOCK = re.compile(r"</?(p|div|br|li|ul|ol|h[1-6]|tr)[^>]*>", re.I)


def html_to_text(s: str) -> str:
    if not s:
        return ""
    s = html.unescape(s)          # Greenhouse double-escapes its HTML
    s = _BLOCK.sub("\n", s)
    s = _TAG.sub("", s)
    s = html.unescape(s)
    s = re.sub(r"[ \t\xa0]+", " ", s)
    s = re.sub(r"\n\s*\n+", "\n", s)
    return s.strip()
