"""Audit: is every pay and work-mode value in the final output backed by the source?

Re-reads every posting from the String cache (0 requests) and the extraction cache, then
independently re-checks each output value with the same rules as internfeed/grounding.py:

  pay        source "text"  : evidence quote occurs in the description AND every number is in it
             source "regex" : the deterministic regex match occurs in the description
  work_mode  source "board" : the job board's own structured field says so
             source "text"  : evidence quote occurs in the description

It prints counts per source, any value that fails re-verification (should be 0), every value the
pipeline dropped (with the reason), and a sample of grounded values with their quotes.

Usage: python eval/evidence.py [--examples N]
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from internfeed.extract import extract_all  # noqa: E402
from internfeed.grounding import board_work_mode, number_in, quote_in_text  # noqa: E402
from internfeed.sources import SOURCES, run_source  # noqa: E402
from internfeed.string_client import StringClient  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--examples", type=int, default=4)
    args = ap.parse_args()

    client = StringClient(use_cache=True, max_requests=0)   # cache only: never a live request
    postings = [p for cfg in SOURCES for p in run_source(client, cfg).postings]
    fields, stats = extract_all(postings)

    pay_src, mode_src = Counter(), Counter()
    failures, dropped, samples = [], [], {"pay": [], "mode": []}
    for p, f in zip(postings, fields):
        text = f"{p.title}\n{p.description}"
        label = f"{p.company} {p.source_id} | {p.title[:55]}"

        # pay: re-verify independently
        nums = [v for v in (f.get("pay_min"), f.get("pay_max")) if v is not None]
        src = f.get("pay_source")
        pay_src[src if nums else ("empty" if not src else src)] += 1
        if nums:
            ev = f.get("pay_evidence") or ""
            ok = quote_in_text(ev, text) and all(number_in(v, ev) for v in nums)
            if not ok:
                failures.append((label, "pay", nums, ev))
            elif len(samples["pay"]) < args.examples:
                samples["pay"].append((label, f"{f.get('pay_currency') or ''} {nums} per {f.get('pay_unit')} [{src}]", ev))
        if f.get("pay_dropped"):
            dropped.append((label, "pay", f["pay_dropped"], src))

        # work mode: re-verify independently
        mode, msrc = f.get("work_mode"), f.get("work_mode_source")
        mode_src[msrc if mode else ("empty" if not msrc else msrc)] += 1
        if mode:
            ok = (msrc == "board" and board_work_mode(p.extra) == mode) or \
                 (msrc == "text" and quote_in_text(f.get("work_mode_evidence"), text))
            if not ok:
                failures.append((label, "work_mode", mode, f.get("work_mode_evidence")))
            elif len(samples["mode"]) < args.examples and msrc == "text":
                samples["mode"].append((label, mode, f.get("work_mode_evidence")))
        if f.get("work_mode_dropped"):
            dropped.append((label, "work_mode", f["work_mode_dropped"], msrc))

    print(f"Grounding audit over {len(postings)} openings "
          f"(String requests: {client.requests_made}, model calls: {stats['calls']})\n")
    print("pay by source       :", dict(pay_src))
    print("work_mode by source :", dict(mode_src))
    print(f"\nvalues failing re-verification: {len(failures)}")
    for row in failures:
        print("  !", row)
    print(f"values the pipeline dropped as ungrounded: {len(dropped)}")
    for label, field, value, why in dropped:
        print(f"  - {label}\n      {field}={value}  ({why})")
    for key, title in (("pay", "pay"), ("mode", "work_mode from text")):
        print(f"\nsample grounded {title}:")
        for label, val, ev in samples[key]:
            print(f"  - {label}\n      value: {val}\n      quote: \"{(ev or '')[:150]}\"")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
