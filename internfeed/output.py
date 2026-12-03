"""Render records as a CLI table, JSON file, or a single self-contained HTML page."""
from __future__ import annotations

import html
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "out"

COLS = [("company", 10), ("role", 46), ("category", 14), ("location", 24), ("date_posted", 10),
        ("term", 14), ("pay", 18), ("work_mode", 8)]


def pay_str(r: dict) -> str:
    lo, hi = r.get("pay_min"), r.get("pay_max")
    if lo is None and hi is None:
        return ""
    unit = {"hour": "/hr", "month": "/mo", "year": "/yr", "week": "/wk"}.get(r.get("pay_unit") or "", "")
    cur = r.get("pay_currency") or ""
    cur = "$" if cur == "USD" else (cur + " " if cur else "")
    fmt = lambda v: f"{v:,.0f}" if isinstance(v, (int, float)) else str(v)
    if lo is not None and hi is not None and lo != hi:
        return f"{cur}{fmt(lo)}-{fmt(hi)}{unit}"
    return f"{cur}{fmt(lo if lo is not None else hi)}{unit}"


def _cell(r: dict, name: str) -> str:
    if name == "pay":
        return pay_str(r)
    if name == "term":
        return " ".join(str(x) for x in [r.get("season"), r.get("term")] if x) if r.get("season") != r.get("term") else str(r.get("term") or "")
    v = r.get(name)
    return "" if v is None else str(v)


def table(records: list) -> str:
    def trunc(s, w):
        s = s.replace("\n", " ")
        return s if len(s) <= w else s[: w - 1] + "…"
    head = "  ".join(n.upper()[:w].ljust(w) for n, w in COLS)
    lines = [head, "-" * len(head)]
    for r in records:
        lines.append("  ".join(trunc(_cell(r, n), w).ljust(w) for n, w in COLS))
    return "\n".join(lines)


def write_json(records: list, meta: dict, path: Path = OUT / "openings.json") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"meta": meta, "openings": records}, indent=1))
    return path


_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Internship openings</title>
<style>
body{{font:14px/1.4 system-ui,sans-serif;margin:24px;color:#1b1b1f;background:#fafafa}}
h1{{font-size:20px;margin:0 0 4px}} .meta{{color:#666;margin-bottom:12px}}
select,input{{font:inherit;padding:4px 6px;margin-right:8px}}
table{{border-collapse:collapse;width:100%;background:#fff;margin-top:12px}}
th,td{{text-align:left;padding:6px 8px;border-bottom:1px solid #e5e5e5;vertical-align:top}}
th{{cursor:pointer;background:#f0f0f3;position:sticky;top:0}} a{{color:#2450c8}}
@media (prefers-color-scheme:dark){{body{{background:#17171a;color:#e8e8ea}}table{{background:#1f1f23}}th{{background:#2a2a30}}td,th{{border-color:#333}}a{{color:#8fb0ff}}}}
</style></head><body>
<h1>Internship openings</h1>
<div class="meta">{meta}</div>
<label>Company <select id="co"><option value="">All</option>{cos}</select></label>
<label>Category <select id="cat"><option value="">All</option>{cats}</select></label>
<input id="q" placeholder="Search role or location">
<span id="n"></span>
<table id="t"><thead><tr>{ths}</tr></thead><tbody>{rows}</tbody></table>
<script>
const rows=[...document.querySelectorAll('#t tbody tr')];
function f(){{const co=document.getElementById('co').value,cat=document.getElementById('cat').value,q=document.getElementById('q').value.toLowerCase();let n=0;
rows.forEach(r=>{{const ok=(!co||r.dataset.co===co)&&(!cat||r.dataset.cat===cat)&&(!q||r.textContent.toLowerCase().includes(q));r.style.display=ok?'':'none';if(ok)n++;}});
document.getElementById('n').textContent=n+' shown';}}
['co','cat','q'].forEach(id=>document.getElementById(id).addEventListener('input',f));
document.querySelectorAll('#t th').forEach((th,i)=>th.addEventListener('click',()=>{{const asc=th.dataset.asc!=='1';th.dataset.asc=asc?'1':'0';
const tb=document.querySelector('#t tbody');rows.sort((a,b)=>a.cells[i].textContent.localeCompare(b.cells[i].textContent,undefined,{{numeric:true}})*(asc?1:-1)).forEach(r=>tb.appendChild(r));}}));
f();
</script></body></html>"""


def write_html(records: list, meta: dict, path: Path = OUT / "index.html") -> Path:
    e = lambda s: html.escape("" if s is None else str(s))
    heads = ["Company", "Role", "Category", "Location", "Posted", "Term", "Pay", "Work mode", "ID"]
    rows = []
    for r in records:
        role = f'<a href="{e(r.get("apply_url"))}" target="_blank" rel="noopener">{e(r.get("role"))}</a>'
        cells = [e(r.get("company")), role, e(r.get("category")), e(r.get("location")), e(r.get("date_posted")),
                 e(_cell(r, "term")), e(pay_str(r)), e(r.get("work_mode")), e(r.get("source_id"))]
        rows.append(f'<tr data-co="{e(r.get("company"))}" data-cat="{e(r.get("category"))}">'
                    + "".join(f"<td>{c}</td>" for c in cells) + "</tr>")
    opts = lambda vals: "".join(f'<option value="{e(v)}">{e(v)}</option>' for v in sorted({v for v in vals if v}))
    m = f"{len(records)} openings · generated {e(meta.get('generated_at'))} · " \
        f"{e(meta.get('string_requests'))} String requests · Claude ${e(meta.get('claude', {}).get('cost_usd', 0))}"
    page = _PAGE.format(meta=m, cos=opts(r.get("company") for r in records),
                        cats=opts(r.get("category") for r in records),
                        ths="".join(f"<th>{h}</th>" for h in heads), rows="".join(rows))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(page)
    return path
