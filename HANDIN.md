# Hand-in note

**Built:** `internship-feed`, a Python CLI (`python -m internfeed run`). It reads internship openings from 4 companies' own careers sources through String Web Access:
- Stripe and Cloudflare via Greenhouse
- Palantir via Lever
- NVIDIA via its own Workday career site, the non-hosted-board source

It normalises them into one list (table, `out/openings.json`, and a filterable `out/index.html`). Claude Haiku 5.5 extracts category, term/season/year, pay, work mode, visa sponsorship and graduation years, leaving a field null when the text doesn't say. Every run is snapshotted and diffed against the last one (new, closed, changed). The tool is read-only and never logs in or applies.

**Model setup:** my own Anthropic API key, model `claude-haiku-5-5`.

## Checks run and results
- **Coverage:** listings read equal the total each site reports, for every source (Stripe 758/758, Cloudflare 545/545 on the latest live run, Palantir 304/304, NVIDIA US interns 77/77). Workday is paginated through all pages.
- **Output:** 148 internships, 112 of them technical. Non-technical ones are shown with `--all`.
- **Cost:** a full run from scratch is 84 String requests (target was under 150). Claude used 148 calls for $0.067 (target was under $2). Both counts are printed at the end of every run.
- **Second run:** 0 new, 0 closed, 0 changed, with 0 Claude calls (cached by description hash). After fixing the Workday filter, the next run correctly reported 2 new NVIDIA postings.
- **Accuracy:** 15 hand-labelled descriptions scored 164/165 (99.4%) on 11 fields (prompt v5 with grounding and deduplication). The one miss is a category judgment call. 4 Palantir work-mode labels were corrected to `onsite` after I checked Lever's structured field; the reason is recorded in `eval/labels.json`.
- **Tests:** 61 pytest tests, including 8 property-based tests that each run about 1,500 random postings and model answers, run offline from trimmed, saved String responses. They cover the 3 parsers, the intern rule (14 cases), HTML cleanup, Workday dates, the pay regex, the diff, and pay and work-mode grounding (14 synthetic cases). All pass.

## AI output I checked or corrected
- **`year`:** the model left it null on 4 of 11 scored postings, even though the term or title said "2027". I added a deterministic fallback that takes the year from the term, then the title, but never from the description. Accuracy went from 64% to 100%.
- **Workday bug:** an AI-written adapter dropped titles containing manager/lead before checking for "intern", which lost 2 NVIDIA "Product Manager … Intern" roles. Tests caught it, and I fixed it by routing Workday through the shared intern rule.
- **Pay:** a regex cross-checks Claude's pay range (`pay_regex_agrees`). It agrees on every labelled posting.
- **Category and term (prompt v1 → v3):** the live output showed an NVIDIA "Software Engineering" posting categorised `other`, terms like "PhD Research Internship…", and Palantir's "must be graduating in 2027" taken as the term. Fixes:
  - category definitions in the prompt, plus "use the discipline in the title when the description is generic"
  - a strict term format
  - "a graduation year is not the term"
  - a deterministic guard that rebuilds a term containing role words from season and year
  Term and year now score 15/15.

- **Pay and work mode grounding:** values are kept only if a verbatim quote supports them, and every pay number must be inside that quote. A board's structured work-mode field takes precedence (`internfeed/grounding.py`). `eval/evidence.py` re-checks all 148 openings: 116 pay values and 55 work-mode values are backed by a quote or the board, 0 fail, and the rest are empty because the text doesn't say. Building this exposed one inconsistency: the same Cloudflare sentence was labelled onsite in one city and hybrid in another. A days-per-week rule now gives one quote one label.

- **Testing for "always", not just examples:** property-based tests, a 26-case adversarial set run through the real model (25/26), and a grounding audit built into every run (0 failures). Writing them found 3 real bugs in my earlier check. Hourly $45 was accepted from "$45,000". Non-money numbers such as years counted as pay. Units and currencies were never checked. All three are fixed.
- **Work-mode scope checks:** a work-mode quote now has to be a work-arrangement phrase that is not negated, not about the company at large, not a customer visit and not a location name. The full sentence around a clipped quote can veto the label. A board value that disagrees with a grounded text value is flagged as `work_mode_conflict`, not hidden. Before this, "This role is not remote", "hybrid climate models", "go onsite to meet customers" and "remote-first company" all passed. Two property-test failures led to the per-clause and full-sentence checks: a "you" in the next sentence rescued a company-policy sentence, and a clipped quote hid "to meet customers". On the real feed my first version of the visit rule wrongly dropped NVIDIA JR2030619 ("present at headquarters … with weekly visits to retail stores"), so I narrowed it to the cue's own phrase. It also raised a false conflict on "based in our New York City office", which is now treated as a location. Final real-feed result: 8 text work modes, 0 conflicts, 0 failures. Hand-label work-mode accuracy is 11/11 on the labels that weren't copied from the board.
- **Unit binding:** a pay unit must be the one written next to that amount. Before this, the quote "$150,000 per year; interns are paid $50 per hour" let 150,000 per hour through. It's now dropped, with example and property tests. The real feed was unaffected: all 116 published units were already bound correctly.
- **Deduplication:** same-text postings across cities now share one Claude answer (148 postings, 128 calls). That fixed Cloudflare Austin and London getting different categories.

## Failure case
NVIDIA JR2028607's title says "Summer 2027", but the description body says "for a 2021 internship", a stale template. Taking the year from the description would be wrong, which is why the year fallback uses only the term and title. The model also called this compiler role "backend", while my label says "other".

## Known gaps
- Grounding proves a value has real supporting text. Whether that text is about this role is checked only by word-list scope rules. Adversarial case adv03 ("Our team works from our San Francisco office" → `onsite`, expected empty) is borderline and still counts as the one failure.
- Palantir has evergreen postings dated 2016–2022 (Lever `createdAt`). The dates are accurate but don't show when the current hiring cycle opened.
- NVIDIA is limited to the US: 77 of about 229 worldwide, to stay within the request budget.
- The pay regex handles $/USD/CAD only; Cloudflare's € pay is extracted only by the LLM.
- Some Workday postings have no exact posted date.
- The description-based intern rule (titles without "intern") is implemented and tested, but no current posting needs it. Lever's commitment field and Workday's job type are the live non-title signals.
