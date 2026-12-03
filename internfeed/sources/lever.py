"""Lever public postings API: one request returns every posting with its description."""
from __future__ import annotations

from datetime import datetime, timezone

from ..filter import intern_reason
from .base import Posting, SourceResult


def _text(p: dict) -> str:
    parts = [p.get("descriptionPlain") or ""]
    for lst in p.get("lists") or []:
        parts.append(lst.get("text", ""))
        from .base import html_to_text
        parts.append(html_to_text(lst.get("content", "")))
    parts.append(p.get("additionalPlain") or "")
    return "\n".join(x for x in parts if x).strip()


def fetch(client, company: str, slug: str) -> SourceResult:
    data = client.fetch_json(f"https://api.lever.co/v0/postings/{slug}?mode=json")
    out = []
    for p in data:
        cats = p.get("categories") or {}
        commitment = cats.get("commitment") or ""
        signal = commitment if "intern" in commitment.lower() else None
        desc = _text(p)
        reason = intern_reason(p["text"], desc, signal)
        if not reason:
            continue
        created = p.get("createdAt")
        posted = datetime.fromtimestamp(created / 1000, tz=timezone.utc).date().isoformat() if created else None
        locs = cats.get("allLocations") or [cats.get("location") or ""]
        out.append(Posting(
            company=company, source="lever", source_id=p["id"], title=p["text"].strip(),
            location="; ".join(l for l in locs if l), date_posted=posted,
            apply_url=p.get("applyUrl") or p.get("hostedUrl", ""), description=desc,
            intern_signal=signal,
            extra={"intern_reason": reason, "workplaceType": p.get("workplaceType"),
                   "salaryRange": p.get("salaryRange"), "team": cats.get("team")},
        ))
    # Lever's API returns the whole board in one response, so the site total is len(data).
    return SourceResult(company, "lever", out, site_total=len(data), fetched_total=len(data),
                        note="Lever has no separate total; the API returns the full board")
