# Handover: batch 2 — attachments UI

> **Delete this file before opening a pull request.** It is a working note for whoever continues this branch, not part of the change. Remove it in its own commit (`git rm HANDOVER.md`) as the last step before the PR.

Status: **all three fixes committed and independently reviewed; review-required changes applied. Ready for a human read-through and a PR to `develop`.**

## What is on this branch

| Commit | Issue | Change |
|---|---|---|
| "Show a missing attachment file as marked text instead of a link" | Refs #765 | The shared `attachment_link` filter and `ti_attachment_img` (`qatrack/attachments/templatetags/attach_tags.py`) show the name plus "(File missing)" when the file is gone. List pages opt out (`check_exists=False` in `qatrack/attachments/views.py`) to avoid a file check per row. |
| "Say what went wrong when an upload fails on the perform page" | Fixes #662 | `Upload.post` (`qatrack/qa/views/perform.py`) answers an `OSError` from saving the upload with a sentence naming the media folder instead of a traceback. `qa.js` shows "Server Error (status)" instead of the server's HTML error page, and "Upload failed" when there is no response. |
| "Keep earlier attachment picks when browsing for more files" | Fixes #668 | One helper, `keepAttachmentPicks` in `qatrack/service_log/static/service_log/js/sl_utils.js`, used by the service event, fault and part forms: picks accumulate, each has an x to remove it, a file picked twice is added once, names are escaped. |

## What was proven

- Each bug was reproduced on `develop` first; each new test fails without its fix and passes with it (checked by the fix thread and again by a separate reviewer or, for the review changes, when they were applied).
- Combined run on this branch: `uv run pytest -m "not selenium" -n 4 qatrack/qa qatrack/attachments qatrack/service_log qatrack/faults qatrack/parts qatrack/reports qatrack/qatrack_core` gave 1611 tests, 0 failures, 5 skipped. Selenium: `TestUploadErrorMessage` and all of `qatrack/service_log/tests/test_selenium.py` pass. `makemigrations --dry-run`: no changes. `scripts/check_release_notes.py upstream/develop`: passes.
- #765: with the fix removed, the test list instance view and review pages answer 500 (`FileNotFoundError`) when a test image file is missing; with it they answer 200. Labels and file names are escaped (checked with `<script>` in a label).
- #662: an unwritable media folder was reproduced in a browser (read-only media mount): before, "Failed" with a Python traceback; that path now returns the media-folder sentence (view test). 413, 500, 403 and an aborted request were checked in Chromium with route interception, and a real 403 by removing the CSRF cookie.
- #668: before the fix, picking `first`, then `second` + `third`, listed and saved only the last pick, on the service event, fault and part forms (Chromium). The Selenium test (pick twice, remove one, pick a duplicate, save) passes on Firefox (2 of 2) and Chromium (3 of 3) and fails on the unfixed scripts.

## Not verified

- #668: the final helper (with remove and duplicate skip) was exercised in a browser on the **service event form only**, through the Selenium test. The reviewer ran an equivalent prototype on the fault form; the part form and the fault form were not re-run after the final edit. Check both by hand: pick twice, remove one, save, confirm the saved files.
- #668 on Safari and Edge; a real native Cancel in the file dialog.
- #765 in a browser (no screenshots); non-filesystem storage.
- Tests ran on sqlite only.

## For the reviewer to accept knowingly

- #765 is partial on purpose ("Refs"). Still open: missing-file marking on list pages, in the API, in report files and inline images; notifying admins. "File missing" has no French or Spanish catalogue entry yet.
- #668's reporter wrote that the second files are "not shown until you save". That wording could not be reproduced; what reproduces is the first pick being dropped from the list and the upload. The maintainer's PR #810 (on `feature/htmx`, not `develop`) fixes faults the same way, so `faults.js` here will overlap with it; say so in the PR.
- #662: the API upload handler (`UploadHandler.process`) still returns a traceback for the same failure.

## Found on the way, not fixed here (worth their own issues)

- The Test List Instance Details report shows "True" as the link text of attachments (`reports/qc/testlistinstance_details.html` calls `attachment_link:True`, which binds to the label).
- The fault modal on the perform-QC page never uploads attachments (`$faultForm.serialize()` leaves the file input out).
- Test list instance attachments on the perform page (`qa.js`) still replace the selection on a second Browse.
- After an upload error the status button keeps both `btn-warning` and `btn-danger`.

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
