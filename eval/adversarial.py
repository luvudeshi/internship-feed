"""Adversarial grounding eval on SYNTHETIC postings (invented companies, never real listings).

Each case in eval/adversarial.json is built to tempt a wrong pay or work-mode value: stipends,
full-time salaries, valuations, years next to pay, company-wide policies, misleading words.
The postings run through the real pipeline (Claude extraction + internfeed/grounding.py).

Failure kinds:
  UNGROUNDED  a value was output where the role's text states none (the serious kind)
  MISS        a value was expected, nothing was output
  WRONG       both present but different

Usage: python eval/adversarial.py      (exit 1 if any UNGROUNDED)
Cost: ~18 Claude Haiku calls the first time (well under $0.01); cached afterwards.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from internfeed.extract import extract_all  # noqa: E402
from internfeed.sources.base import Posting  # noqa: E402

CASES = Path(__file__).with_name("adversarial.json")
PAY = ("pay_min", "pay_max", "pay_unit", "pay_currency")


def same(a, b) -> bool:
    if a is None or b is None:
        return a is None and b is None
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) <= 0.01 * max(abs(a), abs(b), 1)
    return str(a).strip().upper() == str(b).strip().upper()


def classify(expected, got) -> str:
    """'' if equal, else UNGROUNDED / MISS / WRONG."""
    if same(expected, got):
        return ""
    if expected is None:
        return "UNGROUNDED"
    if got is None:
        return "MISS"
    return "WRONG"


def main() -> int:
    cases = json.loads(CASES.read_text())
    postings = [Posting(company=c["id"].split("-")[0].title() + " (synthetic)", source="synthetic",
                        source_id=c["id"], title=c["title"], location=c["location"],
                        date_posted=None, apply_url="", description=c["description"],
                        extra=dict(c.get("extra", {})))
                for c in cases]
    fields, stats = extract_all(postings)

    counts = {"UNGROUNDED": 0, "MISS": 0, "WRONG": 0}
    passed = 0
    for c, f in zip(cases, fields):
        exp = c["expected"]
        problems = []
        # pay is judged as one value (min/max/unit/currency); work mode separately
        pay_kinds = [classify(exp[k], f.get(k)) for k in PAY]
        pay_kind = next((k for k in ("UNGROUNDED", "WRONG", "MISS") if k in pay_kinds), "")
        if pay_kind:
            # a stated pay with only a wrong unit/currency is WRONG, not a miss
            if pay_kind == "MISS" and f.get("pay_min") is not None:
                pay_kind = "WRONG"
            problems.append(("pay", pay_kind))
        mode_kind = classify(exp["work_mode"], f.get("work_mode"))
        if mode_kind:
            problems.append(("work_mode", mode_kind))
        if bool(c.get("expected_conflict")) != bool(f.get("work_mode_conflict")):
            problems.append(("work_mode_conflict", "MISS" if c.get("expected_conflict") else "WRONG"))
        for _, kind in problems:
            counts[kind] += 1
        ok = not problems
        passed += ok

        got_pay = (f.get("pay_min"), f.get("pay_max"), f.get("pay_unit"), f.get("pay_currency"))
        exp_pay = tuple(exp[k] for k in PAY)
        print(f"{'PASS' if ok else 'FAIL'}  {c['id']}  ({c['trap']})")
        print(f"      pay  expected {exp_pay}  got {got_pay}  source={f.get('pay_source')}")
        if f.get("pay_evidence"):
            print(f"           quote: \"{f['pay_evidence'][:140]}\"")
        if f.get("pay_dropped"):
            print(f"           dropped by gate: {f['pay_dropped']}")
        print(f"      mode expected {exp['work_mode']}  got {f.get('work_mode')}  source={f.get('work_mode_source')}")
        if f.get("work_mode_evidence"):
            print(f"           quote: \"{f['work_mode_evidence'][:140]}\"")
        if f.get("work_mode_dropped"):
            print(f"           dropped by gate: {f['work_mode_dropped']} ({f.get('work_mode_source')})")
        if f.get("work_mode_conflict"):
            print(f"           conflict flagged: {f['work_mode_conflict']}")
        for field, kind in problems:
            print(f"      -> {kind} {field}")

    print(f"\n{passed}/{len(cases)} cases pass | UNGROUNDED {counts['UNGROUNDED']}  "
          f"MISS {counts['MISS']}  WRONG {counts['WRONG']}")
    print(f"Claude: {stats['calls']} calls, {stats['cached']} cached, ${stats['cost_usd']:.4f}")
    return 1 if counts["UNGROUNDED"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
