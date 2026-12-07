# Handover: batch 8 — duplicate user accounts (#772, then #788)

> **Delete this file before opening a pull request.** It is a working note for whoever continues this branch, not part of the change. Remove it in its own commit (`git rm HANDOVER.md`) as the last step before the PR.

Status on 2026-12-07: **the work on this branch is done and reviewed; it waits for a human to read the diff.** Four commits on top of upstream `develop` (`bb4c272f1`). Each issue was written by one thread and checked by a separate, adversarial review thread; every "must fix" from the reviews is applied and tested.

Checked on this branch: `uv run pytest -m "not selenium" -n 4` gives 1964 tests, 0 failures, 0 errors, 8 skipped; pre-commit passes on the changed files; `makemigrations --check` reports no changes (no model change, no migration); the release note check passes. Only SQLite was run. python-ldap is not installed here, so the AD backend was tested with `ldap` mocked.

## The commits

### 1. Reuse an account whose username differs only in letter case on AD sign-in (`Refs #772`)
- Reproduced on `develop`: with `jsmith` existing, a directory sign-in as `JSmith` created a second account, in the AD backend, the Windows integrated backend and the ADFS wrapper (`qatrack/accounts/backends.py`).
- Fix: `find_existing_user()`. An exact match wins; a single case variant is reused; several case variants with no exact match log a warning and behave as before. Stored usernames are never changed.
- "Case variant" is decided in Python (`a.lower() == b.lower()`) after the query, because databases fold case differently: PostgreSQL would otherwise treat `admın` (dotless i) as `admin`.
- Security, from the review: a directory account with exactly the same name as a local account could already sign in to it, and AD names are case-insensitive, so matching case variants gives nobody access they could not already get.
- Behaviour change to mention in the PR: if the only case variant is a deactivated account, the person is now refused instead of getting a fresh account.

### 2. `merge_users` function and management command (`Refs #772`)
- `qatrack/accounts/merge.py`: `merge_users(keep, duplicate, dry_run=False, allow_inactive_keep=False) -> MergeResult`. Command: `merge_users KEEP DUPLICATE [--ids] [--dry-run] [--no-input] [--allow-inactive-keep]`.
- Finds every reference to a user from model metadata (47 today: foreign keys, many-to-many join tables, generic foreign keys). A test compares that set with a checked-in list, so a new model with a user reference fails the test until someone decides how to treat it.
- One transaction. Rows are updated without `save()`, so signals and `auto_now` dates are not touched. A dry run does the work and rolls back, so its counts are exact.
- Where the kept account already has the equivalent row (same group, same hours entry), its row wins and the duplicate's row stays with the duplicate.
- The duplicate is renamed to `<username>.merged-<id>` and deactivated, never deleted. The rename frees the directory's username; without it the next sign-in landed on the inactive duplicate (found by the review).
- The API token is not moved: whoever holds the duplicate's key would otherwise act as the kept account.
- The kept account gains the duplicate's groups and permissions; the dry run lists them by name. Staff and superuser flags are not copied (a warning says so). Merging into an inactive account is refused unless asked for.
- Hours entries with no third party on the same service event stay with the duplicate: SQL Server treats NULLs as equal in unique indexes, so moving them is not safe everywhere.

### 3. Docs (`Refs #772`)
- `docs/install/authentication_backends.rst`: "Moving existing users to Active Directory or ADFS" and "Merging duplicate accounts", with the back-up warning.

### 4. Admin page to find and merge duplicates (`Fixes #788`)
- On the user admin (`qatrack/accounts/admin.py`): `/admin/auth/user/duplicates/` lists accounts grouped by username ignoring case and by shared email; `/admin/auth/user/merge/?keep=<id>&duplicate=<id>` shows the dry run on GET and merges on POST; a "Find duplicate accounts" button on the user list; an action "Merge the two selected users".
- It calls `merge_users` and has no merge logic of its own. The merge and its entry in the kept account's history are one transaction.
- Superusers only (403 for staff). Refused with a message: the same account twice, unknown ids, an inactive kept account, yourself as the duplicate, the internal user, an account already merged.
- Both pages send `X-Frame-Options: DENY`. **The site has no clickjacking middleware at all; that is a pre-existing gap worth its own issue.**
- The review probed access control, CSRF, parameter tampering and escaping (script tags in names, emails and group names) and found no hole in those.
- Screenshots were checked during the work; they are not in the repository.

## Deliberate differences from the issue texts — ask the maintainers to confirm in the PR
- **#788 says the duplicate is deleted.** Here it is renamed and deactivated. Deleting would cascade-delete rows left with it and removes the way back.
- **#788 allows staff.** Here it is superusers only, because the merge grants groups and permissions.
- No confirmation checkbox: the dry-run page is the confirmation.

## Not done (why #772 is `Refs`, not `Fixes`)
- **Decision needed: normalising stored usernames** (lower-casing, stripping domain prefixes). It changes sites' data. Nothing here does it.
- The `find_duplicate_accounts` and `align_usernames` commands the issue lists (the admin list covers the first for superusers).
- Regression tests the issue lists for domain-prefix cleaning, ADFS `CREATE_NEW_USERS=False`, and the blank-password guard.
- **Target release**: #772 is on the 5.0 milestone, #788 on 4.1. Commit 1 is small and could go into a patch release on its own.

## Known limits and follow-ups
- The duplicate's existing sessions are not deleted; the AD backend's `get_user` does not check `is_active`, so an AD session of the duplicate keeps working until it expires. Run `clearsessions` or delete them by hand; a follow-up could do it in the merge.
- A test list instance created by one account and reviewed by the other becomes a self-review after the merge. Not flagged.
- The duplicates list offers links that will be refused (into an inactive account; yourself as duplicate), and its tables overflow below about 1000px.
- The result page is rendered after the POST without a redirect; a refresh is now refused as "already merged".
- Only the kept account gets a history entry; the duplicate's history shows nothing.
- The "API token not moved" wording exists in `merge.py` (for the command) and in `admin.py` (for the page).
- An id too large for the database gives a 500, as Django's own admin does.
- Unrelated defects found, not fixed:
  - `WindowsIntegratedAuthenticationBackend.authenticate` takes `username`, but Django's `RemoteUserMiddleware` passes `remote_user`, so the backend is probably never used; it also has an `UnboundLocalError` path, and its logger is not in `LOGGING`.
  - `settings.py` and the docs name `django_adfs.backends.AdfsAuthCodeBackend`; the real path is `django_auth_adfs.backend.AdfsAuthCodeBackend`.
- Not checked: PostgreSQL, MySQL, SQL Server; a real LDAP bind or ADFS sign-in; translation catalogues.

## Suggested pull requests
- PR 1: commit 1 (with the docs paragraph on how accounts are matched). Candidate for a patch release.
- PR 2: commits 2 and 3.
- PR 3: commit 4, after PR 2.
- `changes/README.md` asks for one note file per pull request; this branch has three (`nsmela_ad-username-case.md`, `nsmela_merge-users.md`, `nsmela_merge-users-admin.md`), which matches that split. Rename them if someone other than `nsmela` opens the PRs.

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
