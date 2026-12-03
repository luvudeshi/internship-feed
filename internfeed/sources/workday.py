"""Workday career sites (not a hosted job board): paginated JSON search + one detail call per job.

The search is filtered with Workday's own facets (e.g. Job Type = "Intern (Fixed Term)"), so the
board itself decides what is an internship, including roles whose title doesn't say "intern".
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Optional

from ..filter import intern_reason
from .base import Posting, SourceResult, html_to_text

PAGE = 20  # Workday's maximum page size


def _relative_date(text: str, today: date) -> Optional[str]:
    """'Posted Today' / 'Posted Yesterday' / 'Posted 3 Days Ago' -> ISO date. '30+ Days Ago' -> None."""
    t = (text or "").lower()
    if "today" in t:
        return today.isoformat()
    if "yesterday" in t:
        return (today - timedelta(days=1)).isoformat()
    m = re.search(r"(\d+)\s+days? ago", t)
    if m and "+" not in t:
        return (today - timedelta(days=int(m.group(1)))).isoformat()
    return None


def fetch(client, company: str, host: str, tenant: str, site: str, facets: dict,
          max_details: int = 200) -> SourceResult:
    base = f"https://{host}/wday/cxs/{tenant}/{site}"
    listings, total, offset = [], None, 0
    while True:
        d = client.fetch_json(f"{base}/jobs", method="POST",
                              body={"appliedFacets": facets, "limit": PAGE, "offset": offset, "searchText": ""})
        if total is None:
            total = d.get("total")
        page = d.get("jobPostings") or []
        listings.extend(page)
        offset += PAGE
        if not page or offset >= (total or 0):
            break

    today = date.today()
    out, skipped = [], 0
    for item in listings:
        reason = intern_reason(item.get("title", ""), "", signal="Workday job type: Intern")
        if not reason:
            continue
        if len(out) >= max_details:
            skipped += 1
            continue
        info = client.fetch_json(f"{base}{item['externalPath']}").get("jobPostingInfo", {})
        posted = info.get("startDate") or _relative_date(info.get("postedOn") or item.get("postedOn", ""), today)
        locs = [info.get("location") or item.get("locationsText", "")] + (info.get("additionalLocations") or [])
        out.append(Posting(
            company=company, source="workday",
            source_id=info.get("jobReqId") or (item.get("bulletFields") or [""])[0],
            title=(info.get("title") or item["title"]).strip(),
            location="; ".join(l for l in locs if l),
            date_posted=posted,
            apply_url=info.get("externalUrl") or f"https://{host}/{site}{item['externalPath']}",
            description=html_to_text(info.get("jobDescription", "")),
            intern_signal="Workday job type: Intern",
            extra={"intern_reason": reason, "remoteType": info.get("remoteType"),
                   "postedOn": info.get("postedOn")},
        ))
    note = f"{skipped} not fetched (max_details={max_details})" if skipped else ""
    return SourceResult(company, "workday", out, site_total=total, fetched_total=len(listings), note=note)
