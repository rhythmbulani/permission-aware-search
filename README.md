# Permission-aware company search

Ask a question about a company handbook and get an answer that uses only the pages your role is allowed to see. An intern and an HR manager can ask the same question and get different answers.

> **The roles and access rules are simulated.** They are applied to [GitLab's handbook](https://gitlab.com/gitlab-com/content-sites/handbook), where every page is public. They are not GitLab's real access rules, and this project isn't affiliated with GitLab.

**Status:** Session 4 of 11, in progress. The web page works on your own computer, directly or in Docker. The public launch comes next.

## Who can see what

| Handbook area | Intern | Engineer | HR manager | Finance and legal |
|---|---|---|---|---|
| Company, communication, leadership, benefits, people policies | Yes | Yes | Yes | Yes |
| Security | No | Yes | No | No |
| Compensation, hiring, people group | No | No | Yes | No |
| Finance, legal, acquisitions, board meetings | No | No | No | Yes |

The rules live in [config/access.yaml](config/access.yaml), with a default for each folder and exceptions for single pages. A page with no rule is hidden from everyone, so a forgotten rule hides a page instead of leaking it.

## Setup

Needs Python 3.12.

```
python -m venv .venv
.venv\Scripts\activate          # macOS and Linux: source .venv/bin/activate
pip install -e ".[dev]"
```

## Get the pages and build the index

```
python -m permission_aware_search.index
```

This downloads the handbook at one fixed commit, so everyone gets the same pages, then builds the search index. The first build can take 15 minutes or more on a laptop. Later builds reuse the saved work. Run it again after any change to the access rules, because the app refuses to start with an index built from different rules.

The download saves the pages the rules cover to `data/processed/pages.jsonl`, each with a title, link, text and groups. Staff READMEs, superseded versions, pages under 50 words and exact copies are left out and listed in `data/processed/skipped.csv` with the reason.

The handbook is copyright GitLab B.V. and published with an [MIT licence file](https://gitlab.com/gitlab-com/content-sites/handbook/-/blob/main/LICENSE). Its pages aren't stored in this repo.

## Run the app

```
uvicorn permission_aware_search.app:create_app --factory
```

Open http://localhost:8000 to ask one question as two roles side by side. The API is described at http://localhost:8000/docs. `POST /session` with a role returns a signed token, and `POST /search` and `POST /ask` take that token and a question. The role is read only from the signed token, never from the question request. In this demo anyone can pick any role. A real company would connect its own sign-in at that step.

`/ask` needs a Gemini key in `.env`. Without one, or if Gemini is unavailable, it returns the matching pages and says so. On Gemini's free tier, Google can use the questions to improve its products, so don't enter private information.

Each visitor can make 30 requests a minute, and after that gets a 429 before any call to Gemini. After 300 written answers in a day across all visitors, the app shows matching pages only. On your computer these counts are kept in memory and start again when the app restarts.

The bottom of the page shows how much of each free plan is left. None of the services tell the app this without an account key, so the numbers are the app's own counts. Everyone can see them, and they contain nothing but numbers and fixed text. On your computer only Gemini is listed, because Vercel and Upstash aren't in use.

### With Docker

After building the index, build the image once, then start the app with one command:

```
docker build -t permission-aware-search .
docker run --rm -p 127.0.0.1:8080:8080 --env-file .env permission-aware-search
```

Open http://localhost:8080. The index and the search model are inside the image, so it starts without downloading anything. Your key is passed in when it starts and is never stored in the image. The image contains handbook text, so keep it in a private registry.

### On Vercel's free plan

Vercel runs the same Docker image. It has to be deployed from a computer that has built the index, because the handbook text isn't in this repo. Vercel can run several copies of the app at once, so the 300 answers a day and the usage numbers are counted in a free Upstash Redis store. Without that store, or if it can't be reached, the site shows matching pages only. The 30 requests a minute are counted by each copy on its own.

The project's framework must be set to Container, and it needs these environment variables:

| Name | Value |
| --- | --- |
| `PORT` | `8080` |
| `GEMINI_API_KEY` | A key from a Google project with no billing attached |
| `SESSION_SECRET` | Any long random text, so every copy accepts the same sessions |
| `KV_REST_API_URL`, `KV_REST_API_TOKEN` | Added by the Upstash integration |

## How search works

Pages are split into passages. Each question is searched by meaning (`bge-small-en-v1.5` in Chroma) and by exact words (BM25), and the two rankings are combined. Both searches drop the passages a role can't see before ranking.

`/ask` sends Gemini only the passages that search returned for that role. Citations that don't point at one of them are removed. A question about a hidden page and a question with no answer get the same reply, so the app doesn't reveal that a hidden page exists.

Known limit: BM25 word statistics are counted over all passages, including hidden ones, so hidden pages can slightly shift the ranking. Their text is never shown.

## Checks

CI runs these on every push:

```
ruff check .
ruff format --check .
pytest
```

`tests/test_leaks.py` asks the real index 1,000 generated questions as every role. To run it faster, run one role at a time in parallel terminals with `-k`. It is skipped until you have built the index, and in CI for now.

## Secrets

Copy `.env.example` to `.env` for your own key. `.env` and downloaded handbook pages are ignored by git.
