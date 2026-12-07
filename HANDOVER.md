# Handover: batch 1 — data loss when performing or administering QC

Branch: `claude/grouped-issue-batches-bo4yc9`. Status: **in progress** (fix threads running when this note was written; their commits land on this branch).

## Issues

### #650 Due date lost when completing an in-progress test list — DROP
Already fixed on `develop` by #938 (`96050f937`). Nothing to do except ask for the issue to be closed.

### #368 Adding attachments when editing a test list instance
- Found: the edit view in `qatrack/qa/views/perform.py` (the `EditTestListInstance` form-valid path) deletes the instance's existing attachments before saving the newly uploaded ones, so adding a file during an edit loses the earlier files. Seen by reading the code on `master`; **re-confirm on `develop`** with a failing test.
- Resolve: stop deleting existing attachments on edit; only add the new uploads (`create_tli_attachments`, `perform.py` ~1387). Do not build "remove attachment" UI here; that is a separate feature.
- Test: edit a TLI that has one attachment, upload a second, assert both exist.

### #947 and #557 (duplicates) Cannot delete an unused UnitTestInfo
- Proven on `develop`: `UnitTestInfoChange.unit_test_info` is `on_delete=models.PROTECT` (`qatrack/qa/models.py:1498`). Any UnitTestInfo whose reference or tolerance was ever changed therefore cannot be deleted, even with no results.
- `TestInstance.unit_test_info` (`models.py:2109`) is also `PROTECT`; **that must stay** so a UnitTestInfo with recorded results remains undeletable.
- Resolve: change the `UnitTestInfoChange` FK to `CASCADE`, add the migration, test both directions (unused deletes; in-use still blocked), ideally through the admin delete view as well.
- Needs a maintainer decision, do not implement unasked: #947 also talks about `Test` objects (whether `UnitTestInfo.test` should cascade, and which objects the admin hides).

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
