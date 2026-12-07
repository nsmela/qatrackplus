# Handover: batch 7 — list filtering bugs in django-listable (#652, #713)

> **Delete this file before opening a pull request.** It is a working note for whoever continues this branch, not part of the change. Remove it in its own commit (`git rm HANDOVER.md`) as the last step before the PR.

Both bugs live in the external `django-listable` package (`pyproject.toml:57`, `django-listable>=0.9.0,<1.0`), which is not vendored. **Neither was reproduced**; both verdicts come from the issue threads and from finding no workaround in this repo.

## Issues

### #713 Filtering fails on special characters
- Reported: a filter value containing characters such as `&`, `+`, `#` or quotes returns no rows.
- Likely cause: filter values put into the query string unencoded and/or matched on display text instead of the primary key. Confirm in the package's JS.

### #652 Hidden filter after batch review on the unreviewed list
- The original author traced it to listable (`randlet/django-listable#18`).

## Decision to get first
Where the fix lives:
1. Fix upstream in `django-listable` and bump the pin. Cleanest, but depends on that project releasing.
2. Override the specific listable static JS/template inside `qatrack/` (Django static and template overriding). Self-contained, but must be re-checked on each listable upgrade. **Recommended as the interim fix**, with the upstream PR opened in parallel.
3. Fork the package. Avoid.

## How to resolve
- Reproduce first: a unit named e.g. `A&B #1`, filter the unreviewed list by it; then batch-review a filtered list and look at the remaining filter state.
- Find the installed package source in `.venv/lib/python3.12/site-packages/listable/` (static JS and `views.py`), and how QATrack+ declares filters (`git grep -n "listable" qatrack | head`).
- For #713, URL-encode the values (`encodeURIComponent`) and decode server-side; check the select-filter path separately from the text-filter path.
- Tests: a view test hitting the listable JSON endpoint with an encoded special-character filter value.

## Ground rules for whoever picks this up

- **Base and PR target: `develop`** on `qatrackplus/qatrackplus` (see `AGENTS.md`). This branch was cut from upstream `develop` at `bb4c272f1`.
- **Delete this `HANDOVER.md` before opening the PR.** It is a working note, not part of the change.
- How the findings were produced: every open issue was read from the public issue page and checked against the code by reading it (`git grep`, no app run, no tests run) on 2026-12-07. The first pass was against `master`; the evidence lines below were then re-checked against `develop`. "Proven" below means "the cited code is on `develop` as described", not "reproduced in a running site". **Write the failing test first** for each item; if it does not fail, the issue is already fixed and should be closed rather than patched.
- Keep one commit per issue, smallest possible diff, a regression test next to the app code (`qatrack/<app>/tests/`), and one release note file `changes/<github-handle>_<slug>.md` (see `changes/README.md`).
- Test setup that works in a fresh checkout:

      uv sync
      cp deploy/dev/local_settings.dev.py qatrack/local_settings.py
      cp deploy/dev/local_test_settings.memory.py qatrack/local_test_settings.py
      mkdir -p db
      uv run pytest -m "not selenium" -p no:warnings <paths>

  (The file-based sqlite test settings fail with "unable to open database file" unless the database directory exists; the in-memory settings just work.)
- Model changes need a migration; check with `uv run python manage.py makemigrations --dry-run`.
- A human must read and own the diff before a PR is opened (`AGENTS.md`).
