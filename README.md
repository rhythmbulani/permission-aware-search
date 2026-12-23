# Permission-aware company search

Ask a question about a company handbook and get an answer that uses only the pages your role is allowed to see. An intern and an HR manager can ask the same question and get different answers.

> **The roles and access rules are simulated.** They are applied to [GitLab's handbook](https://gitlab.com/gitlab-com/content-sites/handbook), where every page is public. They are not GitLab's real access rules, and this project isn't affiliated with GitLab.

**Status:** Session 2 of 11. The access rules and the handbook download are in place. There is no app to run yet.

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

## Get the handbook pages

```
python -m permission_aware_search.handbook
```

This downloads the handbook at one fixed commit, so everyone gets the same pages. It saves the pages the rules cover to `data/processed/pages.jsonl`, each with a title, link, text and groups. Staff READMEs, pages under 50 words and exact copies are left out and listed in `data/processed/skipped.csv` with the reason.

The handbook is copyright GitLab B.V. and published with an [MIT licence file](https://gitlab.com/gitlab-com/content-sites/handbook/-/blob/main/LICENSE). Its pages aren't stored in this repo.

## Checks

CI runs these on every push:

```
ruff check .
ruff format --check .
pytest
```

## Secrets

Copy `.env.example` to `.env` for your own key. `.env` and downloaded handbook pages are ignored by git.
