from datetime import date, datetime, timezone

from internfeed.sources import NVIDIA_FACETS, greenhouse, lever, workday
from internfeed.sources.base import html_to_text


def test_greenhouse_parses_interns_and_totals(client):
    r = greenhouse.fetch(client, "Cloudflare", "cloudflare")
    assert r.site_total == 6 and r.fetched_total == 6
    titles = {p.title for p in r.postings}
    assert "Product Manager Intern (2027) - Austin, TX" in titles   # "manager" must not exclude an intern title
    assert "Software Engineer Intern (2027)" in titles
    assert not any("Account Executive" in t for t in titles)
    assert len(r.postings) == 3
    p = next(p for p in r.postings if p.source_id == "8245197")
    assert p.company == "Cloudflare" and p.source == "greenhouse"
    assert p.date_posted == "2026-10-05"
    assert p.apply_url == "https://boards.greenhouse.io/cloudflare/jobs/8245197?gh_jid=8245197"
    assert p.location == "In-Office"
    assert p.description and "<" not in p.description[:200]


def test_lever_uses_commitment_signal(client):
    r = lever.fetch(client, "Palantir", "palantir")
    assert r.site_total == r.fetched_total == 6
    ids = {p.source_id for p in r.postings}
    assert ids == {"774cf5c9-bf6a-4d77-bf60-d50ef1beb1a0", "a49d4181-a289-435a-b581-7f5af0497c8e",
                   "bd7766c4-6aea-4b37-8d47-a8864bb9bd69"}
    p = next(p for p in r.postings if p.source_id.startswith("bd7766c4"))
    assert p.title == "Finance Operator Intern"
    assert p.intern_signal == "Internship"
    assert p.apply_url.endswith("/bd7766c4-6aea-4b37-8d47-a8864bb9bd69/apply")
    expected = datetime.fromtimestamp(1793405734399 / 1000, tz=timezone.utc).date().isoformat()
    assert p.date_posted == expected


def test_workday_list_and_details(client):
    r = workday.fetch(client, "NVIDIA", "nvidia.wd5.myworkdayjobs.com", "nvidia",
                      "NVIDIAExternalCareerSite", NVIDIA_FACETS)
    assert r.site_total == 3 and r.fetched_total == 3
    assert len(r.postings) == 3
    p = next(p for p in r.postings if p.source_id == "JR2029120")
    assert p.title.startswith("Hardware Applications Engineering Intern")
    assert p.date_posted == "2026-11-30"
    assert p.location == "US, CA, Santa Clara"
    assert p.apply_url.startswith("https://nvidia.wd5.myworkdayjobs.com/NVIDIAExternalCareerSite/job/")
    assert p.intern_signal
    # 1 list page + 3 detail calls
    assert len(client.calls) == 4


def test_workday_max_details_cap(client):
    r = workday.fetch(client, "NVIDIA", "nvidia.wd5.myworkdayjobs.com", "nvidia",
                      "NVIDIAExternalCareerSite", NVIDIA_FACETS, max_details=1)
    assert len(r.postings) == 1 and "2 not fetched" in r.note


def test_relative_date():
    today = date(2026, 12, 3)
    assert workday._relative_date("Posted Today", today) == "2026-12-03"
    assert workday._relative_date("Posted Yesterday", today) == "2026-12-02"
    assert workday._relative_date("Posted 3 Days Ago", today) == "2026-11-30"
    assert workday._relative_date("Posted 30+ Days Ago", today) is None


def test_html_to_text_double_escaped():
    s = "&lt;p&gt;Hello &amp;amp; welcome&lt;/p&gt;&lt;ul&gt;&lt;li&gt;One&lt;/li&gt;&lt;/ul&gt;"
    assert html_to_text(s) == "Hello & welcome\nOne"
    assert html_to_text("") == ""
