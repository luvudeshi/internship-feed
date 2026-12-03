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

The first live run of all four sources used **81 String requests** and found **142 internships**: Stripe 18, Cloudflare 3, Palantir 46 and NVIDIA US 75. The target is under 150 requests per full run. Responses are cached in `cache/`, so re-runs cost 0 requests.

Claude extraction uses `claude-haiku-5-5` ($0.10 / $0.50 per M tokens), one call per description. Results are cached by description hash, so unchanged postings are never re-sent. A full run is well under $2, and the exact figure is printed at the end of each run.

## Change tracking

Each run is diffed against the previous snapshot. Postings are keyed by `(company, source_id)`:
- **new**: present now, absent before
- **closed**: present before, gone now
- **changed**: same key, but the role, location, pay, work mode, term, link or date differs (shows old → new)

## Extraction accuracy

TBD (`eval/score.py`). 15 hand-labelled descriptions are compared field by field against the model output.

## Known gaps

- **NVIDIA is scoped to the US.** NVIDIA has about 229 internships worldwide. Fetching every detail page would exceed the request budget, so the run uses Workday's US country facet. The site total compared is the US-filtered total.
- **Workday dates:** the list only says "Posted 30+ Days Ago", so `date_posted` comes from the detail page's `startDate`, falling back to the relative text. Older postings may have no exact date.
- **Greenhouse date** is `first_published` (or `updated_at` when that is missing), not necessarily the original posting date.
- **Lever** reports no separate total. The API returns the full board, so the site total is the board size.
- **Non-technical internships** (finance, people, sales, PM) are fetched and classified but hidden by default. Use `--all` to show them.
- **Pay** is filled only when the posting states it. Most non-US postings don't.
- **Workday costs one request per job** for the description, which is the main cost driver.

## License

MIT. See [LICENSE](LICENSE).
