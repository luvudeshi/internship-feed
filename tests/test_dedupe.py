"""Location masking / dedupe on synthetic postings (no network)."""
from internfeed.extract import (PLACEHOLDER, _key, location_variants, normalise_for_model,
                                restore_evidence)
from internfeed.grounding import quote_in_text
from internfeed.sources.base import Posting

BODY = ("About the role\nYou will build distributed systems at Testco.\n"
        "Locations: {city}, {country}\n"
        "In office 3-5 days a week in {city}, {st}.\n"
        "Pay: $45 - $60 per hour.")


def post(city, st, country, desc=None, title_suffix=True):
    title = "Software Engineer Intern (2027)" + (f" - {city}, {st}" if title_suffix else "")
    return Posting(company="Testco", source="synthetic", source_id=city, title=title,
                   location="In-Office", date_posted=None, apply_url="",
                   description=desc or BODY.format(city=city, st=st, country=country))


AUSTIN = post("Austin", "TX", "US")
LONDON = post("London", "UK", "UK")


def test_variants_from_title_suffix_and_location():
    v = location_variants(AUSTIN)
    assert "Austin, TX" in v and "Austin" in v and "TX" in v
    assert "In-Office" not in v                     # generic, never masked
    v2 = location_variants(Posting("X", "s", "1", "Data Intern", "New York, NY; Seattle, WA", None, ""))
    assert {"New York", "NY", "Seattle", "WA", "New York, NY"} <= set(v2)


def test_same_text_different_city_same_key():
    assert _key(AUSTIN) == _key(LONDON)
    t, d, _ = normalise_for_model(AUSTIN)
    assert "Austin" not in t + d and "London" not in t + d and PLACEHOLDER in d


def test_different_description_different_key():
    other = post("Austin", "TX", "US", desc=BODY.format(city="Austin", st="TX", country="US") + "\nExtra line.")
    assert _key(other) != _key(AUSTIN)
    paid_more = post("London", "UK", "UK", desc=BODY.format(city="London", st="UK", country="UK").replace("$60", "$70"))
    assert _key(paid_more) != _key(AUSTIN)


def test_placeholder_restored_per_posting():
    q = f"In office 3-5 days a week in {PLACEHOLDER}."
    a, b = restore_evidence(q, AUSTIN), restore_evidence(q, LONDON)
    assert a == "In office 3-5 days a week in Austin, TX." and quote_in_text(a, AUSTIN.description)
    assert b == "In office 3-5 days a week in London, UK." and quote_in_text(b, LONDON.description)


def test_quote_without_placeholder_unchanged():
    assert restore_evidence("Pay: $45 - $60 per hour.", AUSTIN) == "Pay: $45 - $60 per hour."
    assert restore_evidence(None, AUSTIN) is None


def test_restoration_failure_gives_none():
    assert restore_evidence(f"Fully remote from {PLACEHOLDER} forever.", AUSTIN) is None


def test_currency_markers_not_masked():
    p = Posting("X", "s", "1", "Intern - Toronto, CA", "Toronto, CA", None, "", "Pay is CA$40 per hour in Toronto.")
    _, d, _ = normalise_for_model(p)
    assert "CA$40" in d
