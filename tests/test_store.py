import pytest

store = pytest.importorskip("internfeed.store")
if not hasattr(store, "diff"):
    pytest.skip("internfeed.store.diff not available yet", allow_module_level=True)


def row(sid, role="SWE Intern", company="Acme", **kw):
    r = {"company": company, "source_id": sid, "role": role, "location": "NYC",
         "apply_url": f"https://x/{sid}"}
    r.update(kw)
    return r


def test_diff_new_closed_changed():
    prev = [row("1"), row("2"), row("3", role="Data Intern")]
    cur = [row("1"), row("3", role="Data Science Intern"), row("4")]
    d = store.diff(prev, cur)
    ids = lambda xs: {x["source_id"] if isinstance(x, dict) else x for x in xs}
    assert ids(d["new"]) == {"4"}
    assert ids(d["closed"]) == {"2"}
    changed = d["changed"]
    assert len(changed) == 1
    assert changed[0]["fields"]["role"] == ["Data Intern", "Data Science Intern"]


def test_diff_keyed_by_company_and_id():
    prev = [row("1", company="A")]
    cur = [row("1", company="B")]
    d = store.diff(prev, cur)
    assert len(d["new"]) == 1 and len(d["closed"]) == 1 and not d["changed"]


def test_diff_identical_runs():
    rows = [row("1"), row("2")]
    d = store.diff(rows, [dict(r) for r in rows])
    assert not d["new"] and not d["closed"] and not d["changed"]


def test_grad_year_is_not_the_term():
    from types import SimpleNamespace
    from internfeed.store import normalise
    p = SimpleNamespace(company="X", title="Software Engineer, Internship", location="NY", date_posted=None,
                        apply_url="u", source="lever", source_id="1", extra={})
    r = normalise(p, {"term": "2027", "year": 2027, "grad_years": [2027]})
    assert r["term"] is None and r["year"] is None
    # but a year that is in the title is the internship's year
    p2 = SimpleNamespace(**{**p.__dict__, "title": "Software Engineer Intern (2027)"})
    r2 = normalise(p2, {"term": "2027", "year": 2027, "grad_years": [2027]})
    assert r2["term"] == "2027" and r2["year"] == 2027
