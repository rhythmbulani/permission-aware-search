# Outage Detective

Describe the symptoms of an outage and find similar past outages, what caused them and what fixed them, with links to the original reports.

**Status:** Session 1 of 11. The repo, CI and the first 20 reports are in place. There is no app to run yet.

- [Project plan and acceptance criteria](docs/plan.md)
- [The report list](data/reports.csv), chosen from [danluu/post-mortems](https://github.com/danluu/post-mortems)

## Setup

Needs Python 3.12.

```
python -m venv .venv
.venv\Scripts\activate          # macOS and Linux: source .venv/bin/activate
pip install -e ".[dev]"
```

## Checks

CI runs these on every push:

```
ruff check .
ruff format --check .
pytest
```

## Secrets and article text

Copy `.env.example` to `.env` for your own keys. `.env` and downloaded article text are ignored by git. This repo holds links and scripts, not the articles themselves.
