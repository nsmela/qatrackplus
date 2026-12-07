# Handover: batch 8 — duplicate user accounts (#772, then #788)

> **Delete this file before opening a pull request.** It is a working note for whoever continues this branch, not part of the change. Remove it in its own commit (`git rm HANDOVER.md`) as the last step before the PR.

Two linked issues; #788 depends on #772. #772 is milestone 5.0, #788 is 4.1, so confirm the target release first.

## Issues

### #772 Duplicate accounts when adopting an authentication backend
- Proven on `develop`: `qatrack/accounts/backends.py:257` does `User.objects.get_or_create(username=username)`, a case-sensitive exact match with no normalisation. A site that switches to AD/LDAP gets a second account for `JSmith` when `jsmith` already exists, and history is split between them.
- Resolve, in this order:
  1. Lookup: match an existing user case-insensitively (`username__iexact`) before creating; if more than one matches, do not guess, log and fall back to the exact match.
  2. A `merge_users` management command: re-point every FK and M2M from the duplicate to the kept user inside one transaction, then deactivate (not delete) the duplicate. Discover relations from `User._meta.related_objects` rather than a hand-written list, and add a `--dry-run` that prints the counts per model.
  3. Docs: a short "before you switch on AD" section about aligning usernames.
- **Decision needed**: whether to normalise stored usernames (e.g. lower-case) going forward; that changes existing sites' data. The lookup change alone does not.

### #788 Admin UI: duplicate account consolidation view
- Found: nothing in `qatrack/accounts/` implements it.
- Resolve: two staff-only views (list likely duplicates grouped by lower-cased username/email; confirm-and-merge) that call the same merge function as the command above. No new merge logic in the view.
- Tests: merge moves test list instances, service events, reviews and group membership; permissions (non-superuser refused); dry run changes nothing.

## Order
PR 1: lookup fix + merge command + docs (#772). PR 2: admin views (#788). Keep them separate so the data-moving code is reviewed on its own.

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
