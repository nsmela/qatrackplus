# Handover: batch 5 — tooling and CI

> **Delete this file before opening a pull request.** It is a working note for whoever continues this branch, not part of the change. Remove it in its own commit (`git rm HANDOVER.md`) as the last step before the PR.

Status on 2026-12-07: **the work on this branch is done and reviewed; it waits for a human to read the diff.** Three commits on top of upstream `develop` (`bb4c272f1`). Each was written by one thread and checked by a separate review thread; the review's required changes are applied.

Checked on this branch: `uv run pytest -m "not selenium" -n 4` gives 1895 tests, 0 failures, 0 errors, 8 skipped; `uv run pre-commit run --all-files` passes all 8 hooks; `uv run deptry .` reports no issues; `uv lock --check` passes; `requirements/dev.txt` matches its `uv export` command.

## What is on this branch

### #745 django-upgrade should not run on every commit — fixed (`Fixes #745`)
- `.pre-commit-config.yaml`: the hook has `stages: [manual]` and a comment with the command that runs it (`uv run pre-commit run --hook-stage manual django-upgrade --all-files`). The pull request template no longer lists it.
- Proven with pre-commit 4.6.0 (the version CI pins): `run --all-files` no longer lists "Django Version Check"; the manual command runs it and passes.
- Kept as a manual hook, not removed, so its `--target-version` setting is ready for the next Django LTS move.

### #848 follow-ups from the PR #840 doc review — partly done (`Refs #848`)
- Commit corrects three stale statements: an `AGENTS.md` paragraph about flake8/yapf/isort pins that no longer exist, the `Makefile` help text for `test`, and a docstring in `test_numpy_compat.py` that named `setup.cfg`.
- Already done on `develop` before this branch: `setup.cfg` and `runtests.sh` removed, `Makefile` version, fr_CA `.mo` files, `help` target, test `__init__.py` files, Docker HTTP smoke test.
- Still open, each needs a maintainer decision and belongs in its own issue: `requirements/win-mssql.txt`, the docs-impact and annual-review workflows, `docs/common_issues/`, issue templates, Docker-tagged tests, `Makefile` target naming.

### #786 deptry — mostly done (`Refs #786`)
- deptry 0.25.1 in the dev group, a `[tool.deptry]` section, a local pre-commit hook (`uv run deptry .`, under 1 s), and one line each in `AGENTS.md`, `CONTRIBUTING.md` and the developer guide.
- 157 findings before, 0 after. `imageio` and `six` are now direct runtime dependencies and `tinycss2` is in the dev group, all at the versions already locked: `uv export --no-dev --all-extras` is identical before and after, so no site installs anything different and no release note is needed.
- Every ignore has its reason next to it in `pyproject.toml`. The review confirmed each one against the code and confirmed the check still fails on an undeclared and on a transitive-only import.
- **Decisions left for a maintainer** (what remains of #786):
  - `django-crispy-forms`, `openpyxl`, `xlrd`: not imported by QATrack+ and required by nothing else. Removing them uninstalls them; `openpyxl`/`xlrd` may be used by sites' calculation procedures through pandas. `django-crispy-forms` is the cleanest removal.
  - `django-picklefield`, `reportlab`, `requests`, `urllib3`: required by other dependencies; removing the lines changes nothing installed.
  - `beautifulsoup4` is pynliner's version pin (`==4.9.3`); keep.
  - `six`: used on 4 lines in `qatrack/form_utils/` (`six.text_type`, `six.iteritems`). The review recommends replacing them with `str`/`.items()` and dropping the dependency. Not done here because it is a code change; do it as a follow-up.
  - `qatrack/middleware/profiler.py` is Python 2 dead code (imports `hotshot`, no setting enables it). Delete it and its `.coveragerc` line in a follow-up, then drop the `hotshot` ignore.
  - Optional tightening: test tools (`pytest`, `selenium`, `freezegun`, `tinycss2`) are ignored for DEP004 by package, so production code importing them would pass. A second hook closes the gap: `uv run deptry . --extend-exclude .*/tests/ --extend-exclude conftest\.py --ignore DEP001,DEP002,DEP003 --per-rule-ignores DEP004=debug_toolbar`.
- Overlap: open PRs #870 and #871 remove dependencies. #871 drops `markdown`, which DRF's browsable API imports (`rest_framework/compat.py`); say so on that PR.
- Not checked: deptry with the ldap or mysql extras installed (they would not build here), or on Windows.

## Not on this branch

### #846 test coverage for the media permission check — already covered, ask to close
- `qatrack/qatrack_core/tests/test_checks.py` on `develop` covers all four items of the issue (`test_media_root_not_writable`, `test_parent_not_writable_for_missing_dir`, `test_media_root_is_file_not_directory`, `test_writable_parent_with_no_uploads_directory`); `check_media_folder_permissions` has no missed lines or branches.
- Two differences from the issue's wording, by design: the hint no longer contains `$USER` or `chmod -R 775` (it names the real user and uses 2775/664), and a non-directory `MEDIA_ROOT` gives the same E001 error.
- Optional one-liner if the maintainer wants the `chown` command asserted: `assert 'sudo chown -R ' in errors[0].hint` in `test_media_root_not_writable`.

### #747 ruff format and whitespace hooks — decision needed
- No `ruff-format`, `trailing-whitespace` or `end-of-file-fixer` hooks. The one bulk format commit conflicts with every open PR. Do it as its own PR, last, right after the open PRs merge, and add the commit to `.git-blame-ignore-revs`.

### #759 diff-cover — recommend closing
- The maintainer prefers the bulk fix in #747. Nothing to code.

### #750 Selenium testing in CI — probably done
- `develop` has a `selenium-tests` job in `.github/workflows/ci.yml` (from #867). Verify it runs and ask for the issue to be closed.

## Suggested pull requests
One PR for #745 and the #848 commit; a second for #786. Both are on this branch, so split by cherry-pick if two PRs are wanted.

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
