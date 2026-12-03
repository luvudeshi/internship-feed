import pytest

extract = pytest.importorskip("internfeed.extract")
if not hasattr(extract, "regex_pay"):
    pytest.skip("internfeed.extract.regex_pay not available yet", allow_module_level=True)


def _get(p, k):
    return p[k] if isinstance(p, dict) else getattr(p, k)


def test_hourly_range():
    p = extract.regex_pay("The pay range is $45 - $60 per hour.")
    assert p and _get(p, "min") == 45 and _get(p, "max") == 60 and _get(p, "unit") == "hour"


def test_no_pay():
    assert not extract.regex_pay("Competitive compensation and benefits.")
