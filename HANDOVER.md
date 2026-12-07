# Handover: batch 4 — small UI requests

> **Delete this file before opening a pull request.** It is a working note for whoever continues this branch, not part of the change. Remove it in its own commit (`git rm HANDOVER.md`) as the last step before the PR.

Status: **#712, #707 and #820 implemented and independently reviewed; review changes applied. #818 deliberately left out (see below). Ready for a human read-through and a PR to `develop`.**

## What is on this branch

| Commit | Issue | Change |
|---|---|---|
| "Widen the code and description editors in the Test admin" | Fixes #712 | Three hard-coded `width: 50%` become `100%` in `qatrack/admin_media/js/test_admin.js` and `admin_description_editor.js` (Test, Test List and Test List Cycle admin pages). |
| "Filter the due date reports by due status" | Fixes #820 | A *Due Status* filter on the *Due and Overdue QC* report (Due, Overdue) and the *Next Due Dates for QC* report (Not Due, Due, Overdue): `qatrack/reports/filters.py`, `qatrack/reports/qc/due_dates.py`, docs. |
| "Add a button to rerun every composite test when performing QC" | Fixes #707 | A refresh button beside *Calculations Complete* on the perform, edit and continue pages (`testlistinstance_form.html`, `qa.js`), shown only when the list has a composite, disabled while calculating. |

## What was proven

- Tests on this branch: `uv run pytest -m "not selenium" -n 4 qatrack/reports qatrack/qa/tests/test_admin.py qatrack/qa/tests/test_models.py qatrack/qatrack_core` gave 1087 tests, 0 failures, 5 skipped (before #707 was added); `qatrack/qa/tests/test_views.py` passes with #707. Selenium `TestPerformQC` (12 tests) passes. `scripts/check_release_notes.py upstream/develop` passes; `makemigrations --dry-run`: no changes.
- #712: checked in Chromium at 1600px and 1100px on all three admin pages, before and after: editor width 601 to 1031px and 351 to 531px, no row moved, no horizontal scroll, typing/preview/save work. A reviewer looked at the screenshots.
- #820: 11 new tests; 7 fail without the change for the right reasons, 4 guard existing behaviour. A reviewer drove the real views: filter form, preview, PDF/CSV/XLSX downloads, saving and loading a report; old saved reports (no `due_status` key) run unchanged. The filter calls the same `due_status()` that colours the due-date badge, in Python, with no extra queries.
- #707: the new Selenium test changes the procedure in the database so only a rerun can produce the new value; it passes on Firefox (2 of 2) and Chromium (3 of 3) and times out with the click handler disabled. One Chromium run against a dev server: the button is visible, one click sends exactly one `composite` request, no JS errors. For the earlier label-based version a reviewer also showed in a browser that a rerun sends a request identical to an input change, does not re-run upload processing, and keeps skips, comments and statuses; the request path is unchanged in the button version.

## Not verified

- #707: the final button version was not re-run by a reviewer on the edit/continue pages or a list with sub-lists (the label version was). The button's look was checked in one screenshot only.
- #712 below 1100px and with a dark theme.
- #820: no browser run (select2 behaviour inferred from the rendered HTML); PDFs checked by status and size only; sqlite only.
- New user-visible strings (#707 button title, #820 "Due Status" and help texts) are marked for translation but have no catalogue entries yet.

## For the reviewer to accept knowingly

- #712 changes width only. The request says "bigger" and links the two width lines; height stays at 5 to 20 lines (it grows with content).
- #707 uses a separate refresh button rather than making the status label clickable, which is what the issue suggested. Reason: a status label that is secretly a button is not discoverable and is misnamed for screen readers.

## Left out on purpose

### #818 Alternate background colours in forms — do not implement here
The issue's owner (crcrewso, self-assigned) pushed his own, broader implementation referencing #818 to his fork between 4 and 24 Nov 2026 (final commit 238e678, "Closes #818": shared form partials, perform and review tables striped per test by `qa/js/qastripe.js`, 5% black, darker hover, tests). None of it is on `develop`. A one-rule CSS version was written and reviewed here, then dropped: it would duplicate his work and conflict in `qa.css`. The one idea worth passing to him: a script-free selector that keeps alternation correct after the category filter,

    .qa-table > tbody > tr:nth-child(even of .qa-valuerow:not(.hidden):not([style*="display: none"]))

(plus the adjacent comment and procedure rows), inside `@media screen`.

### #526 and #591
Not started; read the issue bodies first (they were judged from titles only).

## Found on the way, not fixed here (worth their own issues)

- Report header "Active Only" can read "Either" when the same report object is rendered twice: `filter_queryset` in `qatrack/reports/filters.py` pops `active` from `cleaned_data` and never restores it. A fresh report is correct.
- The report "View On Site" `?opts=` link keeps only the last value of every multi-select filter (`serialize_forms` on a QueryDict).
- Test-name links on the perform page (#3c8dbc on white) are 3.67:1, below WCAG AA; belongs with #815 (theming).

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
