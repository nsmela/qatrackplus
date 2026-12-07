# Handover: batch 7 — list filtering bugs in django-listable (#652, #713)

> **Delete this file before opening a pull request.** It is a working note for whoever continues this branch, not part of the change. Remove it in its own commit (`git rm HANDOVER.md`) as the last step before the PR.

Status on 2026-12-07: **the work on this branch is done and reviewed; it waits for a human to read the diff.** Two commits on top of upstream `develop` (`bb4c272f1`). Each was written by one thread and checked by a separate review thread; the reviews' required changes are applied. Both fixes are in QATrack+'s own code; the `django-listable` dependency (0.9.4 locked) is not changed.

Checked on this branch: `uv run pytest -m "not selenium" -n 4` gives 1897 tests, 0 failures, 0 errors; all 33 Selenium tests in `qatrack/qa/tests/test_selenium.py` pass on Chromium; pre-commit passes on the changed files; the release note check passes.

## #652 hidden filter after a bulk review — fixed (`Fixes #652`)
- Reproduced on `develop` in a browser: filter the unreviewed list by Frequency "Daily", bulk review every matching row, reload. The table is empty, the filter button reads `------`, and DataTables still filters on "Daily" from its state cookie (`dt-<user>_listable-table-unreviewed_`). Leaving and returning changes nothing.
- Cause: listable builds each select filter's choices from the rows that exist now (`listable/views.py`, `get_filters`), while DataTables restores the last filter from the cookie. A value with no rows left has no checkbox to show it or clear it.
- Fix: `TestListInstances.get_filters` in `qatrack/qa/views/base.py` adds back any value the saved state still filters a multi-select column on (helper `_saved_filter_choices`). The filter shows as ticked and can be unticked. It only adds choices; the queryset is unchanged. It applies to every test list instance listing (unreviewed, in progress, per unit).
- Review changes applied: a cookie whose saved search is not a string no longer raises a 500, and the saved value is no longer percent-decoded a second time (`a%41` stayed `a%41`). Both have view tests that fail on the earlier version.
- Tests: Selenium `TestReviewQC::test_filter_left_without_rows_by_bulk_review_stays_visible` (fails on `develop`), and `TestSavedListFilters` in `qatrack/qa/tests/test_views.py`.
- The review confirmed values are HTML-escaped where they land in the page, and that the column mapping is right for each listing with one site and several.
- Known limits:
  - A value containing a backslash or a tab still loses its filter display; listable's own `dt_cookie` fails to parse that cookie. Pre-existing.
  - Other listable pages have the same defect and are not changed here: the unit test collection lists (`UTCList` and subclasses), fault lists, service event lists, return-to-service QC lists, service event schedules, issues and parts. Follow-up, or fix upstream.
- Upstream fix that would make this unnecessary (`randlet/django-listable#18`, still open): in `BaseListableView.get_filters`, merge in the values from the saved `aoSearchCols` for select columns.

## #713 filtering fails on special characters — not reproduced; a separate filter bug fixed (`Refs #713`)
- **The reported case does not fail on `develop` with SQLite.** All QC, filtered by a Site named "Hôpital X" (and names with `&`, quotes, `%`, `+`, CJK, emoji), returns the right rows in a browser and against the JSON endpoint. The report predates 4.0, when the reporter was on django-listable 0.5.2; the upgrade to 0.9 probably fixed it. Not tested on PostgreSQL, MySQL or MSSQL.
- Suggested reply on #713: not reproducible on 4.0.x with SQLite; ask for QATrack+ version, database and charset, and whether it still fails on 4.0.2. **Do not close #713 with this PR.**
- What was found and fixed instead, on the two *Overview By Due Date* pages (QC and scheduled service events), the only listable tables that filter in the browser (`qatrack/qatrack_core/static/qatrack_core/js/listableStatic.js`):
  - Selecting two or more units, frequencies or groups shows no rows, even for plain names. Broken since 4.0 (listable 0.8.1 changed the multi-select separator; this file was never updated).
  - Selecting one name with an accent, space, apostrophe, ampersand or brackets shows no rows.
  - After a reload the broken filter is kept with nothing ticked.
- Fix: the file wraps the table's `fnFilter` to turn listable's pattern into a regular expression of the real cell values, and the block that re-ticks options from the saved state reads that pattern back. Server-side list pages are untouched.
- Review change applied: apostrophes and double quotes now match (the option value is HTML-escaped by the template; DataTables matches the cell's innerHTML). The test wait now waits for the filters, not only the rows.
- Tests: Selenium `TestDueDateOverviewFilters` (3 tests), failing on `develop`, passing on Firefox and Chromium.
- **Before the PR: open a new issue for this bug** ("Overview By Due Date filters show nothing for two or more selections, or for names with spaces or accents") and point the commit message and the release note `changes/nsmela_overview-filter-characters.md` at it. They currently say "related to #713".
- Known limits and follow-ups (not done here):
  - The service event overview's Service Area filter has no options at all: `qatrack/service_log/templates/service_log/overview_by_due_date.html` loops over `sas`, the view passes `service_areas`. One-line fix, separate change.
  - Names with a backslash break because the templates put names in JS strings without `escapejs`.
  - The re-tick block's selector is not limited to its own table.
  - A filter saved in the old format for a special-character name stays empty until changed or until the cookie expires (2 hours).
  - The service event overview was checked once in a browser by the fix thread, not by the review, and has no test of its own.

## Suggested pull requests
One PR per commit. The release note files are named for the handle `nsmela`; rename them if someone else opens the PRs.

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
