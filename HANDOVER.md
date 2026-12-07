# Handover: batch 3 — Docker docs and deploy settings

> **Delete this file before opening a pull request.** It is a working note for whoever continues this branch, not part of the change. Remove it in its own commit (`git rm HANDOVER.md`) as the last step before the PR.

Status: **#876 fixed and independently reviewed; #915 found already fixed on `develop`; #849 and #784 not started, waiting on a maintainer decision.**

## What is on this branch

| Commit | Issue | Change |
|---|---|---|
| "Point the docker README at the installation guide instead of copying it" | Fixes #876 | `deploy/docker/README.md` no longer repeats install steps; it points to `docs/install/docker.rst` and keeps a corrected directory layout. |

## What was proven

- #876: the old README contradicted the guide in three places (no `chmod 600` on `.env`; `ALLOWED_HOSTS=*` offered "temporarily"; an LDAPS step with only `AD_CERT_FILE`). A reviewer compared the old README line by line with the guide: nothing existed only in the README. Every layout entry was checked against the files, `.gitignore` and `docker compose config`. `scripts/check_release_notes.py upstream/develop` passes; `uv run make docs` builds without warnings (no RST was touched).
- #915: **every item is already settled on `develop`**, checked twice independently against `docs/install/docker.rst`, the two Docker upgrade pages and the files under `deploy/docker/` (shell command, backups and restore, network share, deleting data, SSL mount, port change/CSRF from #935, branch checkout, start-up text, root-owned files, the removed Windows section). No commit was needed. **Ask for #915 to be closed.**

## Not verified

- No Docker daemon was available: nothing was built or started, so no command or log excerpt in the guide was actually run. Checks were by reading the files and `docker compose config`.
- How GitHub renders the new README.

## Still to do on this branch (blocked on a decision)

### #849 Audit of settings / local_settings override consistency
- Proven: `deploy/docker/.env.example:39` still ships `ALLOWED_HOSTS=*`. `deploy/dev/local_settings.dev.py` now sets `ALLOWED_HOSTS` (done).
- Resolve: (a) small: replace `*` with a placeholder host and say what happens if it is left unset; (b) the full audit table of every setting each `deploy/*/local_settings*.py` overrides is a separate, larger piece.
- **Decision needed**: what the shipped default should be. `*` works out of the box; a placeholder is safer but breaks first run until edited. Note `nginx/40-qatrack-config.sh` reads `ALLOWED_HOSTS` to write the server names, so test the placeholder with `docker compose config` and a real start.

### #784 Restrict CSRF_TRUSTED_ORIGINS to https in deployment templates
- Proven: `deploy/{mysql,postgres}/local_settings.py:27` and `deploy/sqlite/local_settings.py:28` list both `http://` and `https://`; `deploy/win/local_settings.py` likewise.
- **Decision needed** (the maintainer said so in the issue): how HTTP-only installs are offered. Suggested: ship https only, with a commented line showing how to add `http://` for a site without TLS, and mirror that in the install docs.

Ask both questions in one comment.

## Found on the way, not fixed here (beyond #915)

- `docs/install/docker_upgrade_from_4_0.rst`: the title says "to 4.0.1" and the intro "no database migrations", but the body is about 4.0.2; the note about Windows service and scheduled task names (lines ~31-36) does not apply to Docker; line ~128 says "From your `deploy/docker` directory" then runs `cd ~/web/qatrackplus`; line ~146 says "Before restarting" after `up -d` has already run.
- `docs/install/docker.rst:7` sends 4.0.1 sites to the from-4.0.0 page; they should go to `docker_upgrade_from_4_0_1`.
- `docs/install/docker.rst:1286` says every service restarts on its own; `init` and `restore-media` are `restart: "no"`. Same imprecision at ~1065 ("each time QATrack+ starts").
- `deploy/docker/django/entrypoint.sh:26`: the comment names `qatrack.W013` for the missing cache table; that warning is `qatrack.W015`.
- `docs/install/images/502_error.png` shows nginx/1.15.1; the image is now `nginx:1.27-alpine` (#814).
- `https://docs.qatrackplus.com/en/stable/` only works as a root link (it redirects to `/en/releases-4.0`); deep links under `/en/stable/` return 404.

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
