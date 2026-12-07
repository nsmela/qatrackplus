# Handover: batch 2 — attachments UI

> **Delete this file before opening a pull request.** It is a working note for whoever continues this branch, not part of the change. Remove it in its own commit (`git rm HANDOVER.md`) as the last step before the PR.

Three small front-end/display bugs about attachments. All independent; one commit each.

## Issues

### #668 Service event: added attachment not showing on page
- Proven on `develop`: each change of the file input **replaces** the displayed name list with `$attach_names.html(fnames)` in three places:
  - `qatrack/service_log/static/service_log/js/sl_serviceevent.js:677`
  - `qatrack/faults/static/faults/js/faults.js:314`
  - `qatrack/parts/static/parts/js/p_part.js:144`
- Not proven: whether the earlier *files* are also dropped from the upload, or only their names. A plain `<input type=file multiple>` replaces its FileList on each pick, so most likely the files are lost too. Check in a browser before choosing the fix.
- Resolve: keep an accumulated list of picked files (a `DataTransfer` object assigned back to `input.files`) and render names from that list. Put the helper in one shared place and call it from all three pages rather than patching three copies. The maintainer said a fault-log fix was submitted once; it is not on `develop`.
- Test: JS only, so cover with a Selenium test if the suite makes that cheap, otherwise describe the manual check in the PR.

### #662 Ambiguous upload error
- Proven on `develop`: `qatrack/qa/static/qa/js/qa.js:757` shows only "You may need to increase the maximum request size on your server" for any failed upload.
- Resolve: show the server's own error text/status when there is one, and reserve the request-size hint for HTTP 413. Mention media-folder permissions for 500. Text only; no behaviour change.

### #765 Missing attachments are still linked
- Proven on `develop`: `Attachment.file_exists` (`qatrack/attachments/models.py:186`) and the `check_attachments` command exist (PR #793), but no template uses `file_exists`, so a missing file still renders as a working link.
- Resolve: in the attachment-rendering templates/tags, render a missing file as plain text with a "file missing" marker instead of a link. Find the render sites with `git grep -n "attachment.url\|\.attachment\.url" qatrack`; note `attachment_info()` in `qatrack/qa/views/perform.py:94` calls `.size` and `.url` and may raise for a missing file. Beware N+1 `stat` calls on list pages: only check on detail pages.
- Out of scope: the "notify admins" idea in the issue (needs a decision).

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
