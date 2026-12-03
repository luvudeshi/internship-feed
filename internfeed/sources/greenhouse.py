"""Greenhouse public board API: one request returns every job with its description."""
from __future__ import annotations

from ..filter import intern_reason
from .base import Posting, SourceResult, html_to_text


def fetch(client, company: str, token: str) -> SourceResult:
    data = client.fetch_json(f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true")
    jobs = data.get("jobs", [])
    out = []
    for j in jobs:
        desc = html_to_text(j.get("content", ""))
        reason = intern_reason(j["title"], desc)
        if not reason:
            continue
        posted = j.get("first_published") or j.get("updated_at")
        out.append(Posting(
            company=company, source="greenhouse", source_id=str(j["id"]),
            title=j["title"].strip(),
            location=(j.get("location") or {}).get("name", ""),
            date_posted=(posted or "")[:10] or None,
            apply_url=j.get("absolute_url", ""),
            description=desc,
            extra={"intern_reason": reason, "date_field": "first_published" if j.get("first_published") else "updated_at"},
        ))
    total = (data.get("meta") or {}).get("total")
    return SourceResult(company, "greenhouse", out, site_total=total, fetched_total=len(jobs))
