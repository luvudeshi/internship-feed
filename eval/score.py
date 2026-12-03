"""Compare extracted fields in out/openings.json with the 15 hand labels in eval/labels.json.

Usage: python eval/score.py [path/to/openings.json]
Rules: exact match; numbers equal within 1%; grad_years compared as sets; null == null counts;
term compared on its season words and 4-digit years only (free text otherwise).
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEASONS = {"summer", "fall", "autumn", "winter", "spring"}


def _term_key(v):
    if v is None:
        return None
    s = str(v).lower()
    return frozenset(w for w in re.findall(r"[a-z]+|\d{4}", s) if w in SEASONS or re.fullmatch(r"\d{4}", w))


def same(field: str, want, got) -> bool:
    if field == "grad_years":
        return set(want or []) == set(got or [])
    if field == "term":
        return _term_key(want) == _term_key(got)
    if want is None or got is None:
        return want is None and got is None
    if isinstance(want, (int, float)) and not isinstance(want, bool):
        try:
            return abs(float(got) - want) <= 0.01 * max(abs(want), 1)
        except (TypeError, ValueError):
            return False
    if isinstance(want, str) and isinstance(got, str):
        return want.lower() == got.lower()
    return want == got


def score(openings_path: Path, labels_path: Path = ROOT / "eval" / "labels.json") -> dict:
    labels = json.loads(labels_path.read_text())
    data = json.loads(openings_path.read_text())
    rows = data["openings"] if isinstance(data, dict) else data
    by_key = {(r["company"], str(r["source_id"])): r for r in rows}
    fields = list(labels[0]["labels"].keys())
    hits = {f: 0 for f in fields}
    n, missing, misses = 0, [], []
    indep = {"n": 0, "hits": 0}   # work-mode labels made from the text, not copied from the board field
    for item in labels:
        rec = by_key.get((item["company"], item["source_id"]))
        if rec is None:
            missing.append(f'{item["company"]} {item["source_id"]}')
            continue
        n += 1
        ext = rec.get("fields", rec)   # accept nested {"fields": {...}} or flat records
        for f in fields:
            if same(f, item["labels"][f], ext.get(f)):
                hits[f] += 1
            else:
                misses.append((item["company"], item["source_id"], f, item["labels"][f], ext.get(f)))
        if "work_mode" in fields and "relabelled" not in str(item.get("evidence", "")):
            indep["n"] += 1
            indep["hits"] += same("work_mode", item["labels"]["work_mode"], ext.get("work_mode"))
    return {"n": n, "hits": hits, "missing": missing, "misses": misses, "work_mode_independent": indep}


def main():
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "out" / "openings.json"
    r = score(path)
    print(f"Scored {r['n']} hand-labelled postings" + (f" ({len(r['missing'])} not found)" if r["missing"] else ""))
    total = 0
    for f, h in r["hits"].items():
        total += h
        print(f"  {f:18} {h:2}/{r['n']}  {100 * h / max(r['n'], 1):5.1f}%")
    cells = r["n"] * len(r["hits"])
    print(f"  {'overall':18} {total}/{cells}  {100 * total / max(cells, 1):5.1f}%")
    wi = r["work_mode_independent"]
    print(f"  work_mode, excluding {r['n'] - wi['n']} labels copied from the board field: "
          f"{wi['hits']}/{wi['n']}  (those labels agree with the board by construction)")
    if r["misses"]:
        print("\nMismatches (company, id, field, label, extracted):")
        for m in r["misses"]:
            print("  ", *m)
    for m in r["missing"]:
        print("  not in output:", m)


if __name__ == "__main__":
    main()
