# Handover: batch 1 — data loss when performing or administering QC

> **Delete this file before opening a pull request.** It is a working note for whoever continues this branch, not part of the change. Remove it in its own commit (`git rm HANDOVER.md`) as the last step before the PR.

Branch: `claude/grouped-issue-batches-bo4yc9`. Status: **both fixes committed and independently reviewed; ready for a human read-through and a PR to `develop`.**

## What is on this branch

| Commit | Issue | Change |
|---|---|---|
| "Keep existing attachments when editing a test list instance" | #368 | `EditTestListInstance.update_attachments` (`qatrack/qa/views/perform.py`) no longer deletes existing attachments before saving new uploads; `qa.js` keeps listing the existing files when a new one is picked. |
| "Let an unused UnitTestInfo be deleted when it has change history" | #947, #557 | `UnitTestInfoChange.unit_test_info` goes from `PROTECT` to `CASCADE` (`qatrack/qa/models.py`), migration `qa/0062` (no schema change). |

## What was proven

- Both bugs were reproduced on `develop` with a test that failed before the fix and passes after. A separate reviewer removed each fix, saw the new tests fail, and restored it.
- Combined run on this branch: `uv run pytest -m "not selenium" -n 4 qatrack/qa/tests qatrack/attachments qatrack/units/tests qatrack/qatrack_core` gave 1137 tests, 0 failures, 5 skipped. `makemigrations --dry-run`: no changes. `scripts/check_release_notes.py upstream/develop`: passes.
- #947: a UnitTestInfo with recorded results is still undeletable (`TestInstance.unit_test_info` stays `PROTECT`); tested through the ORM and the admin delete view. `PROTECT` on the change history came from the mechanical Django 2 upgrade (migration 0030), not a recorded safety decision; it was `CASCADE` before.

## Not verified

- The `qa.js` change was read, not run in a browser. Check the edit page by hand: open an instance with an attachment, pick a new file, confirm both names are listed, save, confirm both files exist.
- Migration 0062 was run on sqlite only. On other backends it is reasoned to be a no-op (Django enforces `on_delete` in Python).
- The Selenium suite and the full repository suite were not run.

## For the reviewer to accept knowingly

- Deleting an unused UnitTestInfo now also deletes its reference/tolerance change history. The admin confirmation page lists those rows first.
- After #368 there is no way to remove a single attachment while editing a test list instance (before, re-uploading replaced all of them). That needs its own UI and its own issue.

## Left out on purpose

- #650: already fixed on `develop` by #938 (`96050f937`); ask for the issue to be closed.
- #947's optional follow-up (cascade `UnitTestInfo.test` so a Test deletes in one step) and the admin hiding UnitTestInfos of hidden tests: maintainer decisions.
- `perform.py` also clears per-test attachments when a test instance is re-saved (`ti.attachment_set.clear()`); a separate mechanism, not examined.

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
