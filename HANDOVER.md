# Handover: batch 6 — service log: template test lists vs unit test collections (#900)

> **Delete this file before opening a pull request.** It is a working note for whoever continues this branch, not part of the change. Remove it in its own commit (`git rm HANDOVER.md`) as the last step before the PR.

One issue, medium size, **blocked on a design decision**.

## Issue #900
Service event templates store return-to-service **test lists**, but the service event form offers and filters by **unit test collections (UTCs)**.

- Proven on `develop`: the template model stores test lists (`return_to_service_test_lists` in `qatrack/service_log/models.py`), while the form JS maps the template response onto UTC options (`qatrack/service_log/static/service_log/js/sl_se_template.js:16` and `:77-80`, `response.utcs`).
- Consequence described in the issue: a test list assigned to a unit more than once (different frequencies) or not assigned at all cannot be mapped cleanly, and the "performed" picker filters on a single UTC.
- The maintainer said it would be handled in #873; that PR merged without it (no commit references #900).

## Decision to get first
How should a template test list map to UTCs on a given unit?
1. One row per matching UTC (simple; duplicates shown with their frequency in the label). **Recommended**: least change, no migration.
2. Store RTS requirements by test list and accept any UTC of that list on the unit (model change + migration).

## How to resolve (option 1)
- Server: in the view that answers the template lookup (find it from the URL the JS calls in `sl_se_template.js`), return every UTC on the selected unit whose test list is in the template, including frequency name.
- JS: add one RTS row per returned UTC and label duplicates with the frequency.
- "Performed" picker: filter by unit + test list rather than one UTC id.
- Tests: view test for a unit with the same test list at two frequencies; one for a template test list not assigned to the unit (should be skipped with a visible note, not silently).

Also see `medphys-canada/qatrackplus#2` (service event page not rendering on an unofficial Django 4.2 port): not reproducible in this code base; `ServiceEventForm` defines the `service_status` fieldset and `qatrack/qatrack_core/forms.py` provides the fieldset lookup. A render test of the create-service-event page would be a cheap guard to add here.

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
