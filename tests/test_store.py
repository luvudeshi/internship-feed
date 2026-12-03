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
