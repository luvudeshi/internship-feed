"""python -m internfeed run [--live] [--no-llm] [--all] [--format table|json|html|all]"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone

from . import output, store
from .sources import SOURCES, run_source
from .string_client import StringClient


def run(args) -> int:
    client = StringClient(use_cache=not args.live, max_requests=args.max_requests)
    postings, per_source = [], []
    print("Sources")
    for cfg in SOURCES:
        try:
            r = run_source(client, cfg, max_details=args.max_details)
        except Exception as e:  # one broken source must not sink the run
            print(f"  {cfg['company']:11} ERROR {str(e)[:160]}")
            per_source.append({"company": cfg["company"], "source": cfg["kind"], "error": str(e)[:300]})
            continue
        postings.extend(r.postings)
        match = "" if r.site_total is None else ("✓" if r.fetched_total == r.site_total else "✗")
        print(f"  {r.company:11} {r.source:10} interns={len(r.postings):3}  listings read {r.fetched_total}"
              f" / site total {r.site_total} {match} {r.note}")
        per_source.append({"company": r.company, "source": r.source, "interns": len(r.postings),
                           "fetched": r.fetched_total, "site_total": r.site_total, "note": r.note})

    claude_stats = {"calls": 0, "cached": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0}
    if args.no_llm:
        fields = [None] * len(postings)
    else:
        from .extract import extract_all  # lazy: --no-llm works without a Claude key
        fields, claude_stats = extract_all(postings)
    from .grounding import audit
    grounding = audit(postings, fields)

    records = [store.normalise(p, f) for p, f in zip(postings, fields)]
    shown = records if (args.all or args.no_llm) else [r for r in records if r.get("technical") is not False]

    snap = store.save_snapshot(records)
    prev = store.latest_snapshot(exclude=snap)
    d = store.diff(store.load(prev), records) if prev else None

    meta = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sources": per_source,
        "total_openings": len(records), "shown": len(shown),
        "string_requests": client.requests_made, "string_cache_hits": client.cache_hits,
        "string_billed": client.billed, "claude": claude_stats,
        "grounding": {**{k: v for k, v in grounding.items() if k not in ("failures", "conflicts")},
                      "failures": len(grounding["failures"]), "conflicts": len(grounding["conflicts"])},
        "diff": None if d is None else {k: len(v) for k, v in d.items()},
    }

    if args.format in ("table", "all"):
        print()
        print(output.table(shown))
    if args.format in ("json", "all"):
        print("\nJSON:", output.write_json(shown, meta))
    if args.format in ("html", "all"):
        print("HTML:", output.write_html(shown, meta))

    print(f"\n{len(records)} internship openings ({len(shown)} shown"
          f"{'' if len(shown) == len(records) else ', non-technical hidden; --all to show'})")
    if d is None:
        print("Changes: first run, nothing to compare")
    else:
        print(f"Changes vs {prev.name}: {len(d['new'])} new, {len(d['closed'])} closed, {len(d['changed'])} changed")
        for r in d["new"][:10]:
            print(f"  + {r['company']}: {r['role']}")
        for r in d["closed"][:10]:
            print(f"  - {r['company']}: {r['role']}")
        for c in d["changed"][:10]:
            print(f"  ~ {c['key']} {c['role']}: " + ", ".join(f"{k} {v[0]!r}→{v[1]!r}" for k, v in c["fields"].items()))
    print(f"String: {client.requests_made} live requests, {client.cache_hits} from cache, billed {client.billed}")
    print(f"Claude: {claude_stats.get('calls', 0)} calls, {claude_stats.get('cached', 0)} cached, "
          f"{claude_stats.get('input_tokens', 0)} in / {claude_stats.get('output_tokens', 0)} out tokens, "
          f"${claude_stats.get('cost_usd', 0):.4f}")
    g = grounding
    print(f"Grounding: pay {sum(g['pay'].values())} {g['pay']}, work mode {sum(g['work_mode'].values())} "
          f"{g['work_mode']}, board/text conflicts {len(g['conflicts'])}, dropped as ungrounded {g['dropped']}, "
          f"failed re-check {len(g['failures'])}")
    for label, c in g["conflicts"]:
        print(f"  conflict {label}: board says {c['board']}, text says {c['text']} ({c['evidence']!r})")
    for row in g["failures"]:
        print("  !", row)
    return 2 if g["failures"] else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="internfeed")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="fetch, extract and print internship openings")
    r.add_argument("--live", action="store_true", help="ignore the response cache and fetch fresh")
    r.add_argument("--no-llm", action="store_true", help="skip Claude extraction")
    r.add_argument("--all", action="store_true", help="include non-technical internships")
    r.add_argument("--format", choices=["table", "json", "html", "all"], default="all")
    r.add_argument("--max-requests", type=int, default=150, help="String request budget for this run")
    r.add_argument("--max-details", type=int, default=120, help="max Workday detail pages per source")
    args = ap.parse_args(argv)
    if args.cmd == "run":
        return run(args)
    return 1


if __name__ == "__main__":
    sys.exit(main())
