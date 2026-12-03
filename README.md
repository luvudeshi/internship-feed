# internship-feed

Students looking for software-engineering internships check dozens of careers pages, each laid out differently. `internship-feed` reads current internship openings straight from companies' own careers sources and puts them in one normalised list as a CLI table, JSON or a small HTML page.

All fetching goes through [String Web Access](https://docs.usestring.ai) (`POST /v1/fetch`). The tool is read-only: it never logs in, applies or submits anything. Claude (Haiku 5.5) reads each description and extracts the category, term, season, pay, work mode, visa sponsorship and graduation years.

## Sources

| Company | Careers source | How it is read | Scope |
|---|---|---|---|
| Stripe | Greenhouse board used by stripe.com/jobs | `boards-api.greenhouse.io/v1/boards/stripe/jobs?content=true` (1 request, all jobs and descriptions) | all locations |
| Cloudflare | Greenhouse board used by cloudflare.com/careers | same API, board `cloudflare` | all locations |
| Palantir | Lever board used by palantir.com/careers | `api.lever.co/v0/postings/palantir?mode=json` (1 request) | all locations |
| **NVIDIA** | **NVIDIA's own Workday career site**, which is not a hosted job board like Greenhouse or Lever | Workday JSON search `…/wday/cxs/nvidia/NVIDIAExternalCareerSite/jobs` (20 per page), then one detail request per job | **US only**, filtered with Workday's own **Job Type = "Intern (Fixed Term)"** facet |

No aggregators, list repos or job-listing sites are used. Every source is the company's own page or the board that page embeds.

## Setup

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

Create `.env` in the repo root. It is git-ignored.

```
STRING_API_KEY=...
ANTHROPIC_API_KEY=...
```

## Run

```bash
.venv/bin/python -m internfeed run              # uses cached responses where present, prints a table
.venv/bin/python -m internfeed run --live       # refetch everything through String
.venv/bin/python -m internfeed run --no-llm     # skip Claude extraction (regex fields only)
.venv/bin/python -m internfeed run --all        # include non-technical internships (hidden by default)
.venv/bin/python -m internfeed run --format json   # or: table | html
```

Outputs go to `out/openings.json` and `out/index.html`. Each run is saved to `data/runs/<timestamp>.json`.

The end of each run prints:
- fetched vs site-reported totals per source
- the number of String requests made (and cache hits)
- Claude token usage and estimated cost
- what changed since the previous run

### Tests

```bash
.venv/bin/python -m pytest
```

The tests run offline against saved String responses in `tests/fixtures/`. They cover the Greenhouse, Lever and Workday parsers, the intern rule, HTML cleanup, Workday relative dates, the pay regex and the run diff.

## Output fields

| Field | Meaning |
|---|---|
| `company`, `role`, `location`, `date_posted`, `apply_url` | From the source. `date_posted` is an ISO date. |
| `source`, `source_id` | The board (`greenhouse`/`lever`/`workday`) and the board's own job ID (Greenhouse id, Lever UUID, Workday `JR…` req id) |
| `category` | One of: backend, frontend, full-stack, mobile, ML/AI, data, infrastructure, security, quant, hardware, other |
| `term`, `season` | e.g. `Summer 2027`, `summer` |
| `pay_min`, `pay_max`, `pay_currency`, `pay_unit` | Only when the posting states pay |
| `work_mode` | onsite / hybrid / remote |
| `visa_sponsorship`, `grad_years` | Only when stated |
| `technical` | false for non-engineering internships (finance, sales, PM…), which are hidden unless `--all` |
| `intern_reason` | Why it counts as an internship: `signal`, `title` or `description` |

Fields stay empty (`null`) when the description doesn't say.

## What counts as an internship

A posting counts if **any** of these hold, and it is not excluded below:

1. **Structured signal:** the board itself marks it as an internship. That means Workday job type "Intern (Fixed Term)" or a Lever commitment containing "Intern".
2. **Title:** contains intern, internship, co-op, apprentice(ship), or "summer analyst|engineer|student|associate".
3. **Description:** this is for titles that don't say "intern". The text describes the role itself as an internship or a fixed summer student programme, e.g. "this internship", "our 12-week summer program" or "co-op term". A passing mention ("our interns", "former intern") does not count.

**Excluded:**
- Titles that say new grad, university graduate or high school. These always exclude.
- Titles that say senior, staff, principal, manager, director or lead, unless the title itself says intern. So "Product Manager Intern" is kept.

This is how roles whose title doesn't say "intern" are caught. For example, Palantir's "Deployment Strategist, Internship" is flagged through Lever's commitment field, and NVIDIA's are flagged through the Workday job type.

## Cost

| Source type | String requests |
|---|---|
| Greenhouse, Lever | 1 per company (the whole board with descriptions) |
| Workday | 1 per 20 listings, plus 1 per job for the description |

A full run from scratch takes **84 String requests**: 2 Greenhouse, 1 Lever, 4 Workday list pages and 77 Workday detail pages. It finds **148 internships**: Stripe 18, Cloudflare 7, Palantir 46 and NVIDIA US 77. Of these, 112 are technical. The fetched count equals the site total for every source. Responses are cached in `cache/`, so re-runs cost 0 requests.

Claude extraction uses `claude-haiku-5-5` ($0.10 / $0.50 per M tokens), one call per description. Results are cached by description hash, so unchanged postings are never re-sent. A measured full extraction used **148 calls, 541k input and 25k output tokens, for $0.067**. A re-run makes 0 calls.

## Change tracking

Each run is diffed against the previous snapshot. Postings are keyed by `(company, source_id)`:
- **new**: present now, absent before
- **closed**: present before, gone now
- **changed**: same key, but the role, location, pay, work mode, term, link or date differs (shows old → new)

## Grounding: pay and work mode are never guessed

These rules are general, in `internfeed/grounding.py`. They don't depend on any particular company. They run on every run, after the extraction cache, so changing a rule never needs new model calls.

- **Pay.** The model must return `pay_evidence`, a verbatim quote from the description.
  - The pay is kept only if the quote occurs in the posting, and every number (`pay_min`, `pay_max`) occurs inside the quote. Numbers can be in any written form: 10500, 10,500 or 10.5k.
  - Otherwise all pay fields are cleared, and `pay_source` records why: `dropped: evidence quote not in text` or `dropped: number not in evidence quote`.
  - If the model finds no pay but a deterministic regex matches a "$a–$b per unit" range, the regex match is used (`pay_source: regex`).
- **Units are bound to amounts.** A unit belongs to an amount only through the words right next to it. That can come after the amount ("$150,000 per year", "$45/hr", "€2,450 monthly") or before it in the same clause ("the monthly salary is €2,450", "hourly rate … 20 USD – 71 USD"). The published unit must be the one bound to the published number. In "Full-time engineers earn $150,000 per year; interns are paid $50 per hour", 150,000/hour and 50/year are dropped, while 150,000/year and 50/hour pass. An amount with no bound unit is published with an empty unit.
- **What the check doesn't verify:** whether the quoted money is this role's pay rather than a relocation stipend or another role's salary. It verifies that the amount is real and that its unit is attached correctly, not what the money is for.
- **Work mode.** A structured field published by the job board wins: Lever `workplaceType`, Workday `remoteType` (`work_mode_source: board`). Otherwise the model's value needs a verbatim quote that occurs in the description (`work_mode_source: text`), and the quote must support the label with a work-arrangement cue that passes four scope checks:
  - **Negation:** a cue with *not / no / non- / never / without* among the three words before it doesn't count. "This role is not remote" can't publish `remote`.
  - **Phrase, not word:** `hybrid` must be a work phrase ("hybrid role/schedule/work", "(Hybrid)", or hybrid next to office/remote/days). "Hybrid climate models" doesn't count, and neither does `remote` in "remote sensing/control/access".
  - **Customer visits and locations:** "go onsite to meet customers" and "travel to client offices" are travel, not an onsite role. "Based in our New York office" names a location, not an arrangement.
  - **Role scope:** a clause about the company or its employees that never mentions the role ("We are a remote-first company", "All employees are in office 3 days a week") doesn't count. This is judged per clause, so a "you" in the next sentence can't rescue it.
  - The label comes from the quote alone. Then the **full sentence** around the quote is checked again: it can veto the label but never supply a different one. A quote clipped to "You will go onsite" is still judged with the "to meet customers" that follows it.
- **Board vs text conflict.** When the board has a value, the model's text value is still put through the same checks. If it is grounded and disagrees with the board, the board value is published and `work_mode_conflict: {board, text, evidence}` is recorded and printed. The disagreement is shown, not silently overridden.
- **One quote, one label.** A quote that states in-office days per week always gets the same label: 5 days is onsite, fewer is hybrid. Without this rule, the same Cloudflare sentence was labelled onsite in Austin and hybrid in London.
- **What the output records:** each opening has `pay_source`, `pay_evidence`, `work_mode_source`, `work_mode_evidence` and, when present, `work_mode_conflict`, so every value can be traced to its source.

Every `python -m internfeed run` re-checks every published value with independent code (`grounding.audit`). It prints the result and exits with code 2 if any value fails. `python eval/evidence.py` gives the same check with quotes. Latest run over 148 openings:

| | Count |
|---|---|
| Pay from a verbatim quote | 116 |
| Pay empty | 32 |
| Work mode from the board's field | 46 |
| Work mode from a verbatim quote | 8 |
| Board/text work-mode conflicts | 0 |
| Values dropped as ungrounded | 1 (NVIDIA JR2029523: the model said onsite, but nothing in the text says so) |
| Values failing re-verification | **0** |

## Deduplication across cities

Before extraction, each posting's own location is masked in its title and description as `<LOCATION>`: its city, state, country and any title suffix such as " - London, UK". The cache key is then the masked text. Postings with the same text in different cities share **one** Claude answer, so they can't get different categories or fields. Evidence quotes containing `<LOCATION>` are mapped back to each posting's own sentence before grounding. If that fails, the value is dropped rather than guessed.

Latest run: 148 postings collapse to 128 unique texts, so 128 Claude calls for $0.063 instead of 148. Two duplicate groups that previously disagreed now agree: Cloudflare's Austin and London software engineer interns were backend and full-stack, and Palantir's Defense Tech interns were split as well.

## How it is tested

| Layer | What it shows | Where |
|---|---|---|
| Example tests | parsers, intern rule, diff, pay regex, deduplication keys and quote restoration, grounding cases, 12 wrong and 7 right work-mode quotes, board/text conflict | `tests/` (61 tests in all) |
| **Property-based tests** | For about 1,500 random postings and random model answers per property (right, off by one, invented numbers, edited or invented quotes, wrong units, currencies and modes; traps such as relocation bonuses, full-time salaries, years, headcounts and company policy), eight properties hold. A published pay number is always a currency-marked amount in a real quote (P1). Unit and currency are stated in the quote (P2). Work mode comes from the board, or a real quote that supports the label (P3). Nothing is invented (P4). The check is idempotent (P5). Any changed number is rejected (P6). Trap sentences (negated, company-wide, customer visit, topic word), alone or in any combination and quoted whole or clipped, never publish a work mode (P7). A conflict is flagged exactly when a grounded text mode differs from the board (P8). | `tests/test_grounding_properties.py` |
| **Adversarial set, real model** | 26 synthetic postings from invented companies, each built around one trap, run through the real Claude prompt and the grounding check. 8 are work-mode traps: not remote, hybrid as a topic, customer onsite, remote-first company, company office policy, a board/text conflict, and two positive controls. Result: **25/26**. On two of the new cases the model gave a wrong `onsite` and the gate dropped it. | `eval/adversarial.py` |
| Hand labels | 15 real postings labelled by hand: **164/165** fields | `eval/score.py` |
| Audit on every run | Every published value is re-checked on every run, including runs on new listings | `grounding.audit` |

**What this does and doesn't establish:**
- **Established:** a pay or work-mode value is never published without real supporting text in the posting, or the board's own field. This is guaranteed by the check, not by the model behaving, and the property tests exercise it on thousands of random inputs.
- **Partly established: that the supporting text is about this role.** The scope checks reject negated cues, company-wide clauses, customer visits and topic words. They are word-list heuristics, though, not understanding. The one adversarial failure is "Our team works from our San Francisco office" giving `onsite` where the expected answer was empty. "Our team" is the intern's team, so this is borderline, and I left the label as written rather than tune the rule to it.
- **Not established: that nothing is missed.** A value stated in the text can still come out empty. The adversarial set had 0 misses and the regex fallback catches some, but recall isn't guaranteed.
- **The prompt alone isn't reliable for rules.** The v5 re-extraction again read "must be graduating in 2027" as the term, despite the prompt rule. A deterministic guard in `store.normalise` now handles it: a bare-year term that equals a graduation year and isn't in the title.

## Extraction accuracy

`eval/labels.json` holds 15 descriptions labelled by hand from the saved text: 4 Stripe, 2 Cloudflare, 4 Palantir and 5 NVIDIA. Run `python -m internfeed run --all --format json && python eval/score.py`.

| Field | Accuracy |
|---|---|
| term, season, year, pay min/max/unit, visa, grad years, technical | 15/15 |
| work_mode | 15/15. Only 11 are independent: the 4 Palantir labels were set from Lever's board field, so they agree by construction. `score.py` prints both. |
| category | 14/15 (an NVIDIA compiler role is labelled "other"; the model says backend, which the v3 definitions support) |
| **overall** | **164/165 (99.4%)** with prompt v5, grounding and deduplication |

How it improved, from prompt `v1` to `v4`:
- **v1** scored 160/165, and `year` was 7/11 until a deterministic year fallback was added.
- **v2** added category definitions, a strict "Summer 2027" term format and a term guard in `store.normalise`. The guard rebuilds the term from season and year when the model puts role words in it. Without these, the term column contained text like "PhD Research Internship…", and an NVIDIA "Software Engineering" posting was categorised `other`.
- **v4** adds verbatim evidence quotes and grounding (see above). The consistent days-per-week rule fixed the 2 Cloudflare work-mode misses.
- **Label correction:** 4 Palantir work-mode labels were changed from empty to `onsite`. They had been labelled from the description, which only gives company policy, but Lever's structured `workplaceType` field says `onsite`. That is the reason recorded in `eval/labels.json`. No other label was changed.
- **v3** separates graduation year from the internship term. The model had read "must be graduating in 2027" as term 2027.

## Known gaps

- **NVIDIA is scoped to the US.** NVIDIA has about 229 internships worldwide. Fetching every detail page would exceed the request budget, so the run uses Workday's US country facet. The site total compared is the US-filtered total.
- **Workday dates:** the list only says "Posted 30+ Days Ago", so `date_posted` comes from the detail page's `startDate`, falling back to the relative text. Older postings may have no exact date.
- **Greenhouse date** is `first_published` (or `updated_at` when that is missing), not necessarily the original posting date.
- **Palantir dates go back to 2016.** Lever's `createdAt` is when the posting was created, and Palantir keeps some evergreen internship postings open for years. The date is accurate, but it isn't when the current hiring cycle opened.
- **Five technical roles are still categorised `other`** (EDA research, technical marketing, Finance AI, networking and programming-systems research). The categories are fixed, and these don't fit them cleanly.
- **Lever** reports no separate total. The API returns the full board, so the site total is the board size.
- **Non-technical internships** (finance, people, sales, PM) are fetched and classified but hidden by default. Use `--all` to show them.
- **Pay** is filled only when the posting states it. Most non-US postings don't.
- **Workday costs one request per job** for the description, which is the main cost driver.

## License

MIT. See [LICENSE](LICENSE).
