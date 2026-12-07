# Handover: batch 4 — small UI requests

> **Delete this file before opening a pull request.** It is a working note for whoever continues this branch, not part of the change. Remove it in its own commit (`git rm HANDOVER.md`) as the last step before the PR.

Small, independent enhancements. None was found implemented on `develop`. Each is its own commit; drop any that grows.

## Issues

### #712 Wider editors in the test admin
- Proven: editors are hard-coded to `width: 50%` at `qatrack/admin_media/js/test_admin.js:61` and `qatrack/admin_media/js/admin_description_editor.js:9` and `:41`.
- Resolve: widen (100% of the field column) and/or make vertically resizable. CSS-only change.

### #707 Manually rerun all composite tests in a test list
- Found: no "recalculate" control in `qatrack/qa/static/qa/js/qa.js` (grep for `recalc` returns nothing); composites recalculate only when an input changes.
- Resolve: make the existing calculating/calculated status icon clickable to trigger the same full calculation call the input-change handler makes. Reuse that function; do not add a new endpoint.

### #818 Alternate background colours in forms
- Found: no striping rule for form rows in the app CSS (only Bootstrap's `.table-striped`).
- Resolve: one `:nth-child` rule in the site CSS, with an opt-out class, that does not override the pass/tolerance/action status colours. Include before/after screenshots in the PR. Relates to #815 (theming); keep colours as variables if the skin already has them.

### #820 Due and Overdue QC report: filter by due type
- Proven: `qatrack/reports/filters.py` has no due-status filter (grep for `due_status|due_type` returns nothing).
- Resolve: add a multiple-choice due-status filter to the Due/Overdue (and Next Due) filtersets and apply it where the report builds its queryset. Due status is computed, not a column, so filter in Python after the queryset or via the existing due-date/window fields. Add a report test.

### Optional, only if the above go quickly
- #526 collapse sub-lists on the perform page; #591 "repeat a fault". Both were judged from title and code only: **read the issue bodies first**.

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
