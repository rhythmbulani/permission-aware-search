# Outage Detective

**Three-week project plan** | December 23, 2026 to January 13, 2027 | about 33 hours

**Goal:** an engineer describes the symptoms of an outage, and the app finds similar past outages, their causes and their fixes, with links to the original reports.

## The problem

When a system goes down, engineers lose time working out what is wrong, even if someone has solved a similar failure before. The lessons are buried in old incident reports. Companies keep most of these private, so this project recreates the problem with reports that companies such as Cloudflare, AWS and GitHub have published.

**Example**

> **Input:** "Database CPU jumped to 100% right after a deploy, and retries are making it worse."
>
> **Output:** three similar outages, what caused each one, what fixed it, and links.

## How it works

1. **Collect:** download about 100 reports and extract the text.
2. **Prepare:** split the text into chunks. In Week 3, add an "incident card" per report: symptoms, trigger, cause and fix.
3. **Search:** combine search by meaning (vector) with search by exact words (BM25).
4. **Answer:** an LLM explains the top matches using only the retrieved text, with links.

No model is trained. The app finds the right text, and an existing LLM answers from it. This is called retrieval-augmented generation (RAG).

## Stack

| Part | Tool |
|---|---|
| Collection | Python 3.12, trafilatura for text extraction |
| Search | A small sentence-transformers model, Chroma, `rank_bm25` |
| App | FastAPI, Pydantic, one simple web page, an LLM API |
| Delivery | pytest, Docker, GitHub Actions, Google Cloud Run |

**Data source:** [danluu/post-mortems](https://github.com/danluu/post-mortems), a public list of about 240 entries. In a test of 40 links, 34 loaded, though a few were index pages rather than reports.

> **Using the acceptance criteria:** S1 to S11 are the sessions. A session is finished only when all of its criteria pass.

## Week 1: Working app online (Dec 23 to 29)

- [ ] **Session 1 (2h):** Create the repo, CI, `.env.example` and LLM spending cap. Pick 20 reports by hand.
- [ ] **Session 2 (3h):** Write the download script. Save the company, date, title and URL, plus a local copy and hash of each page. Log failed links.
- [ ] **Session 3 (3h):** Chunk, embed and store the text. Build `POST /search` and `POST /ask` with citations.
- [ ] **Session 4 (3h):** Add the web page, rate limiting and Docker, then deploy. Build the search index into the Docker image.

### Acceptance criteria

- [ ] **S1:** CI runs linting and tests on every push and passes. No API key is in the repo, and the LLM account has a spending cap.
- [ ] **S2:** One command downloads the 20 chosen reports. Each saved report has a company, title, URL and non-empty text, plus a date where the source gives one.
- [ ] **S2:** Running it again creates no duplicates. A failed link is logged with its reason and does not stop the run.
- [ ] **S2:** Each report's page is saved locally, outside git, and its SHA-256 hash is recorded. A changed page is reported, not silently replaced.
- [ ] **S3:** `POST /search` returns up to 5 different reports, each with a title, company, URL and matching excerpt.
- [ ] **S3:** `POST /ask` cites only reports that were retrieved, and every citation has a working link.
- [ ] **S3:** An empty question returns a clear 4xx error, not a crash.
- [ ] **S4:** The app starts locally with one Docker command, and the public URL works in a private browser window.
- [ ] **S4:** The search index is inside the Docker image, so it survives a Cloud Run restart. The image registry is private, because the image contains article text.
- [ ] **S4:** Too many requests to the public endpoints return a 429 error before any LLM call is made.

**Done when:** a stranger can describe an outage and open the cited reports.

## Week 2: Measure it (Dec 30 to Jan 5)

- [ ] **Session 5 (3h):** Grow to about 100 reports. Remove index pages, duplicates and very short posts. Tag every report with its failure mechanism.
- [ ] **Session 6 (6h):** Write 60 test queries: 45 symptom descriptions, 5 factual questions and 10 with no good answer.
- [ ] **Session 7 (4h):** Write the evaluation script. Compare keyword, vector and combined search.

**Keep the test fair**

- Write symptoms in your own words, without company names.
- If a query is based on one report, hide that report from the results. The app must find a different, similar outage.
- Define "similar" before you start: the same failure mechanism, not just the same technology.
- Combine the top 5 results from every method into one shuffled list per query, and judge it without knowing which method found what. In Week 3, add the results from cards and judge any new ones the same way.
- Count every report judged similar as a correct match, not only the one you had in mind.
- Tune on 15 queries (10 symptom, 2 factual, 3 with no good answer). Lock away the other 45 (35 symptom, 3 factual, 7 with no good answer).
- Hit@5 and MRR use symptom queries only.

### Acceptance criteria

- [ ] **S5:** At least 80 usable reports are indexed (target 100), with no duplicate URLs or index pages.
- [ ] **S5:** Every report has a failure mechanism tag from a written list of definitions.
- [ ] **S6:** Every one of the 60 queries is saved with an ID, type, source report to hide (if any) and expected result.
- [ ] **S6:** The definition of "similar" is written down before any results are judged.
- [ ] **S6:** Each of the 45 symptom queries has at least one other similar report in the collection. Replace any that don't.
- [ ] **S6:** The 15 tuning and 45 locked queries are in separate files, and each set contains all three query types.
- [ ] **S7:** One command compares keyword, vector and combined search on the tuning queries, reporting Hit@5 and MRR.
- [ ] **S7:** The combined top 5 from every method is judged blind, and the judgments are saved.
- [ ] **S7:** For the chosen method, it also reports faithfulness, "I don't know" rate, latency and cost per query.
- [ ] **S7:** You graded 15 answers by hand and recorded how often the LLM judge agreed.
- [ ] **S7:** Running the search comparison twice gives the same Hit@5 and MRR.

**Done when:** one command produces your results table. The project is now ready for your resume.

## Week 3: Improve and finish (Jan 6 to 13)

- [ ] **Session 8 (3h):** Create the incident cards with an LLM (about 100 calls). Validate them with Pydantic, cache them and check 20 by hand.
- [ ] **Session 9 (2h):** Compare searching raw text, cards, and both. Run the locked queries once.
- [ ] **Session 10 (2h):** Finish about 10 tests and handle errors.
- [ ] **Session 11 (2h):** Write the README and record a 2-minute video.

### Acceptance criteria

- [ ] **S8:** Every report has a valid card with symptoms, trigger, cause and fix, or is listed as failed. Missing details are marked "not stated", not guessed.
- [ ] **S8:** Re-running makes no new LLM calls for unchanged reports. Accuracy on the 20 hand-checked cards is recorded.
- [ ] **S9:** Settings are frozen before the locked queries are run. Vector-only, combined, cards and raw text plus cards are all run on the same queries, and new results are judged blind.
- [ ] **S9:** Results include confidence intervals and at least 5 explained failures. **A result showing that cards did not help still passes.**
- [ ] **S10:** At least 10 tests cover text extraction, chunking, search, citations, card validation and API errors.
- [ ] **S10:** If the LLM is unavailable, the user sees a clear message.
- [ ] **S11:** Someone else can run the project from the README in 5 commands or fewer.
- [ ] **S11:** Every number in the README comes from a committed results file.

**Done when:** you can say whether the cards helped, by how much, and where they failed.

## What to measure

| Measure | What it tells you |
|---|---|
| **Hit@5 (main number)** | How often a truly similar outage appears in the top 5 |
| MRR | How high the first good match ranks |
| Faithfulness | Whether the answer is supported by its sources |
| "I don't know" rate | Whether the app admits it on the 10 queries with no good answer |
| Latency and cost | p50 and p95 response time, and cost per query |

With only 35 locked symptom queries, small differences may be luck. Report confidence intervals and don't oversell a small gain.

## Risks

| Risk | What to do |
|---|---|
| Dead or blocked links | Skip them, or use an archived copy. |
| Copyright | Commit URLs and scripts, not article text. Keep the Docker image private. Show short excerpts with links. |
| Reports that change or vanish | Work from the saved local copies, and compare hashes. |
| Wrong advice | Label results as "similar past incidents", not a diagnosis. |
| Hosting costs | Check Cloud Run's free allowance and set a billing alert. |

**If you fall behind,** cut in this order: the video, page styling, then the cards. Keep the evaluation and the live demo.

## Final checklist

- [ ] All acceptance criteria for S1 to S11 pass
- [ ] Live demo works in a fresh browser
- [ ] Every answer links to its source reports
- [ ] One command downloads the data, and one reproduces the results
- [ ] About 10 tests pass in CI
- [ ] README has a diagram, setup steps, results table and limitations
- [ ] No secrets or article text in the git history
- [ ] Resume updated with measured numbers only

## Resume and interviews

> Built and deployed an incident-search assistant over [N] public outage reports; [method] raised Hit@5 from [X]% to [Y]% over vector-only search on 35 held-out symptom queries (Python, FastAPI, Docker, GCP).

**Prepare answers to these**

- How did you decide that two outages were similar?
- Why use both keyword and vector search?
- When does it fail?
- What would you change for 100,000 private reports?

## Start now

Read three reports, starting with [Cloudflare's December 2025 outage](https://blog.cloudflare.com/5-december-2025-outage/). For each, write down the symptoms, trigger, cause and fix. Those notes become the design for your incident cards.
