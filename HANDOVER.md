# Handover: batch 5 — tooling and CI

> **Delete this file before opening a pull request.** It is a working note for whoever continues this branch, not part of the change. Remove it in its own commit (`git rm HANDOVER.md`) as the last step before the PR.

Chores. `develop` has moved on several of these, so the first job is to re-check and close what is done.

## Issues

### #745 django-upgrade should not run on every commit
- Proven on `develop`: the `django-upgrade` hook still runs at the default stage (`.pre-commit-config.yaml:20-26`); a `django-check` hook was added.
- Resolve: add `stages: [manual]` to the hook (or remove it). One-line change.

### #786 Fix deptry findings and add a deptry hook
- Proven: no `deptry` anywhere in `.pre-commit-config.yaml` or `pyproject.toml`.
- Resolve: `uv run deptry .`, then a `[tool.deptry]` section that fixes real findings and ignores the justified ones (Django apps referenced only by string in `INSTALLED_APPS` will show as unused), then add the hook. Expect 100+ findings; keep dependency *changes* out of this PR if they are not trivial (open PRs #870 and #871 already change dependencies; check for overlap).

### #846 Test coverage for the media permission check — probably done
- On `develop`, `qatrack/qatrack_core/tests/test_checks.py` now references `check_media_folder_permissions` (it did not on `master`). Compare its cases with the three branches the issue lists (non-writable `MEDIA_ROOT`, parent can create, hint text). Add only what is missing, or ask for the issue to be closed.

### #848 Follow-ups from the PR #840 doc review — partly done
- On `develop`, `setup.cfg` and `runtests.sh` are gone from the repo root, but `AGENTS.md` still describes `runtests.sh` (layout listing and "Running the tests"). Fix that text. Then go through the issue's remaining items one by one (version drift between `Makefile` and `requirements/dev.txt`; the feature ideas should be split into their own issues).

### #747 Ruff format, whitespace hooks
- Proven: no `ruff-format`, `trailing-whitespace` or `end-of-file-fixer` hooks.
- **Decision needed**: timing of the one bulk `ruff format` commit, since it conflicts with every open PR. Do it as its own PR, last, right after the open PRs merge; add the commit to `.git-blame-ignore-revs`.

### #759 diff-cover — recommend closing
- The maintainer prefers the bulk fix in #747. Nothing to code.

### #750 Selenium testing in CI — probably done
- `develop` has a `selenium-tests` job (`.github/workflows/ci.yml:1557`, from #867). Verify it runs and ask for the issue to be closed. Not part of this PR.

## Order
#745, #848 text, #846 gap (one PR). #786 as a second PR. #747 last and alone.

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
