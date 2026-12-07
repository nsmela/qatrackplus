# Handover: batch 3 — Docker docs and deploy settings

> **Delete this file before opening a pull request.** It is a working note for whoever continues this branch, not part of the change. Remove it in its own commit (`git rm HANDOVER.md`) as the last step before the PR.

Mostly documentation and example-config edits. `develop` already moved on part of this; read the current files first.

## Issues

### #915 Docker install guide out of date — mostly done on `develop`
- Proven on `develop` (PR #935, `986376e2d`): nginx now sends `proxy_set_header Host $http_host;` (`deploy/docker/nginx/qatrack-locations.conf:48`), `.env.example:45` and `docs/install/docker.rst:455` document `CSRF_TRUSTED_ORIGINS` for a non-standard port.
- Left to check against the issue's list: the start-up/502 text and screenshot around `docker.rst:345`, the note about root-owned files needing `chown` after a run, and the Windows section. Go through the issue item by item and tick each off; then ask for it to be closed.

### #876 Docker install instructions differ from the Docker README
- Proven: `deploy/docker/README.md` (53 lines) is still a second, separate set of instructions. The admin-account claim was fixed in #878.
- Resolve: reduce the README to a short pointer to `docs/install/docker.rst` (single source), keeping only what a person browsing the folder needs. No decision needed.

### #849 Audit of settings / local_settings override consistency
- Proven: `deploy/docker/.env.example:39` still ships `ALLOWED_HOSTS=*`. `deploy/dev/local_settings.dev.py` now sets `ALLOWED_HOSTS` (done).
- Resolve: (a) small, do now: replace `*` with a placeholder host and say what happens if it is left unset; (b) the full audit table of every setting each `deploy/*/local_settings*.py` overrides is a separate, larger piece: do it as its own commit or leave it.
- **Decision needed**: what the shipped default should be. `*` works out of the box; a placeholder is safer but breaks first run until edited.

### #784 Restrict CSRF_TRUSTED_ORIGINS to https in deployment templates
- Proven: `deploy/{mysql,postgres}/local_settings.py:27` and `deploy/sqlite/local_settings.py:28` list both `http://` and `https://`; `deploy/win/local_settings.py` likewise.
- **Decision needed** (the maintainer said so in the issue): how HTTP-only installs are offered. Suggested: ship https only, with a commented line showing how to add `http://` for a site without TLS, and mirror that in the install docs.

## Order
#876 and #915 first (no decision). Open #849(a) and #784 only after the maintainer answers; ask both questions in one comment.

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
