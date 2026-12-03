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
- **Accuracy:** 15 hand-labelled descriptions scored 164/165 (99.4%) on 11 fields (prompt v4 with grounding). The one miss is a category judgment call. 4 Palantir work-mode labels were corrected to `onsite` after I checked Lever's structured field; the reason is recorded in `eval/labels.json`.
- **Tests:** 39 pytest tests run offline from trimmed, saved String responses. They cover the 3 parsers, the intern rule (14 cases), HTML cleanup, Workday dates, the pay regex, the diff, and pay and work-mode grounding (14 synthetic cases). All pass.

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

## Failure case
NVIDIA JR2028607's title says "Summer 2027", but the description body says "for a 2021 internship", a stale template. Taking the year from the description would be wrong, which is why the year fallback uses only the term and title. The model also called this compiler role "backend", while my label says "other".

## Known gaps
- Palantir has evergreen postings dated 2016–2022 (Lever `createdAt`). The dates are accurate but don't show when the current hiring cycle opened.
- NVIDIA is limited to the US: 77 of about 229 worldwide, to stay within the request budget.
- The pay regex handles $/USD/CAD only; Cloudflare's € pay is extracted only by the LLM.
- Some Workday postings have no exact posted date.
- The description-based intern rule (titles without "intern") is implemented and tested, but no current posting needs it. Lever's commitment field and Workday's job type are the live non-title signals.
