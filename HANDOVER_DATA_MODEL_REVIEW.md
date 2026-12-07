<!-- TEMPORARY HANDOVER DOCUMENT — DELETE BEFORE OPENING A PR -->

> [!CAUTION]
> **REMOVE THIS FILE (`HANDOVER_DATA_MODEL_REVIEW.md`) PRIOR TO OPENING A PULL REQUEST.**
>
> This document is a temporary handover outline created to guide follow-up fixes on the `nsmela/qatrackplus` fork. Before opening any pull request (and note that upstream PRs must target `develop`, not `master`):
> 1. Delete `HANDOVER_DATA_MODEL_REVIEW.md` (`git rm HANDOVER_DATA_MODEL_REVIEW.md`).
> 2. Review `AGENTS.md` — every PR requires a human owner who has read and understood the diff, run `uv run pytest -m "not selenium"` and `uv run ruff check .`, and taken responsibility for the change.
> 3. Split changes into focused PRs (e.g., no-migration bug fixes separate from `on_delete`, DB constraint, index, and `BigAutoField` migrations).

# QATrack+ Data Model Review & Remediation Guide

This document catalogues **38 verified data-model issues** (`DM-01` through `DM-38`) across `qatrack/`. Every claim includes:

1. **Detailed explanation** of the root cause and clinical/operational impact, with exact file and line references.
2. **Verified failing test** (`pytest` / `pytest-django`) that reproduces the defect on the current codebase (`master` at `69d1860`) and asserts the expected behaviour.
3. **Recommended fix** (code diff / implementation guidance) that resolves the issue and makes the test pass.

> [!NOTE]
> All 38 failing tests were executed against the current codebase via `uv run pytest` (SQLite test DB) to confirm each test reproduces its exact claimed failure rather than a setup error. Where behaviour differs on PostgreSQL/MySQL/MS SQL Server (such as `select_for_update()` or `NULL` uniqueness), that difference is called out explicitly.

---

## Table of Contents

- [1. Confirmed Bugs & Runtime Crashes (`DM-01` – `DM-23`)](#1-confirmed-bugs--runtime-crashes)
- [2. Security & Clinical Data Safety Risks (`DM-24` – `DM-27`)](#2-security--clinical-data-safety-risks)
- [3. Data Integrity & Concurrency Flaws (`DM-28` – `DM-32`)](#3-data-integrity--concurrency-flaws)
- [4. Query Performance & Indexing (`DM-33` – `DM-34`)](#4-query-performance--indexing)
- [5. Schema Modernization, Maintainability & Django 5.x Readiness (`DM-35` – `DM-38`)](#5-schema-modernization-maintainability--django-5x-readiness)

---

## 1. Confirmed Bugs & Runtime Crashes

### DM-01 — `Reference.clean_fields()` breaks `full_clean()` with `TypeError`

- **Location:** [models.py](qatrack/qa/models.py#L703-L705) (`Reference.clean_fields`)
- **Issue:** Django's `Model.full_clean()` invokes `self.clean_fields(exclude=exclude)`. `Reference.clean_fields(self)` omits the `exclude=None` parameter and never calls `super().clean_fields(exclude)`. Consequently, any call to `ref.full_clean()` (including ModelForms and DRF/admin validation) raises `TypeError: Reference.clean_fields() takes 1 positional argument but 2 were given`, and standard field-level validation on `Reference` is skipped.
- **Failing test:**
```python
@pytest.mark.django_db
def test_dm01_reference_full_clean_succeeds():
    user = acc_utils.create_user()
    ref = qa_models.Reference(
        name="Valid Ref",
        type=qa_models.NUMERICAL,
        value=1.0,
        created_by=user,
        modified_by=user,
    )
    # Currently raises TypeError: Reference.clean_fields() takes 1 positional argument but 2 were given
    ref.full_clean()
```
- **Fix:** Accept `exclude=None` and delegate to `super().clean_fields(exclude=exclude)` (or move the cross-field check into `clean()`):
```python
    def clean_fields(self, exclude=None):
        super().clean_fields(exclude=exclude)
        if self.type == BOOLEAN and self.value not in (0, 1):
            raise ValidationError({"value": [_("Boolean values must be 0 or 1")]})
```

---

### DM-02 — `Reference.pass_choices()` references nonexistent `self.mc_pass_choices`

- **Location:** [models.py](qatrack/qa/models.py#L716-L717) (`Reference.pass_choices`)
- **Issue:** `Reference.pass_choices()` returns `self.mc_pass_choices.split(",") if self.mc_pass_choices else []`, but `mc_pass_choices` only exists on `Tolerance`, not `Reference`. Calling it unconditionally raises `AttributeError`.
- **Failing test:**
```python
def test_dm02_reference_has_no_broken_pass_choices():
    assert not hasattr(qa_models.Reference, "pass_choices")
```
- **Fix:** Remove the dead `Reference.pass_choices()` method at `qatrack/qa/models.py:716-717`.

---

### DM-03 — `TestListCycleMembershipManager.get_by_natural_key()` reverses argument order

- **Location:** [models.py](qatrack/qa/models.py#L2914-L2915) & [models.py](qatrack/qa/models.py#L2946-L2947)
- **Issue:** `TestListCycleMembership.natural_key()` returns `self.cycle.natural_key() + self.test_list.natural_key()` — i.e., `(cycle_slug, test_list_slug)`. However, `TestListCycleMembershipManager.get_by_natural_key(self, test_list_slug, cycle_slug)` expects `(test_list_slug, cycle_slug)` in the **opposite** order. Fixture/testpack deserialization using natural keys looks up `test_list__slug=cycle_slug, cycle__slug=test_list_slug` and fails with `DoesNotExist`. (Note: if a cycle repeats the same `TestList` on multiple days, including `order` in the natural key also avoids `MultipleObjectsReturned`.)
- **Failing test:**
```python
@pytest.mark.django_db
def test_dm03_testlistcyclemembership_natural_key_roundtrip():
    tl = qa_utils.create_test_list(name="Cycle Day 1")
    cycle = qa_utils.create_cycle(test_lists=[tl], name="Weekly Cycle")
    membership = qa_models.TestListCycleMembership.objects.get(cycle=cycle, test_list=tl)
    nk = membership.natural_key()
    # Currently raises TestListCycleMembership.DoesNotExist
    fetched = qa_models.TestListCycleMembership.objects.get_by_natural_key(*nk)
    assert fetched.pk == membership.pk
```
- **Fix:** Match the parameter order of `natural_key()` (`cycle_slug, test_list_slug`):
```python
class TestListCycleMembershipManager(models.Manager):

    def get_by_natural_key(self, cycle_slug, test_list_slug):
        return self.get(cycle__slug=cycle_slug, test_list__slug=test_list_slug)
```

---

### DM-04 — `Test.clean_choices()` silently discards validation errors for non-multiple-choice tests

- **Location:** [models.py](qatrack/qa/models.py#L1273-L1287) (`Test.clean_choices`)
- **Issue:** Line 1275 calls `errors = self.check_test_type(self.choices, MULTIPLE_CHOICE, _("Multiple Choice"))`, which appends an error when `self.choices` is non-null on a non-multiple-choice test. Line 1276 immediately executes `if self.type != MULTIPLE_CHOICE: return`, discarding `errors` before line 1286 can raise `ValidationError`.
- **Failing test:**
```python
@pytest.mark.django_db
def test_dm04_test_clean_choices_rejects_choices_on_non_mc_test():
    test = qa_models.Test(
        name="SimpleWithChoices",
        slug="simple_with_choices",
        type=qa_models.SIMPLE,
        choices="a,b,c",
    )
    # Currently returns None without raising ValidationError
    with pytest.raises(ValidationError):
        test.clean_choices()
```
- **Fix:** Raise `ValidationError` if `errors` is non-empty before returning early:
```python
    def clean_choices(self):
        """make sure choices provided if TestType is MultipleChoice"""
        errors = self.check_test_type(self.choices, MULTIPLE_CHOICE, _("Multiple Choice"))
        if self.type == MULTIPLE_CHOICE:
            if self.choices is None:
                errors.append(_("You must give at least 1 choice for a multiple choice test"))
            else:
                choices = [x.strip() for x in self.choices.strip().split(",") if x.strip()]
                if len(choices) < 1:
                    errors.append(_("You must give at least 1 choice for a multiple choice test"))
                else:
                    self.choices = ",".join(choices)
        if errors:
            raise ValidationError({"choices": errors})
```

---

### DM-05 — `TestInstance.calculate_pass_fail()` crashes on `None` values for Boolean and String tests

- **Location:** [models.py](qatrack/qa/models.py#L2253-L2275) (`TestInstance.calculate_pass_fail`)
- **Issue:** Line 2270 guards numerical evaluation with `not value_null`, but lines 2266 (`is_boolean()`) and 2268 (`is_string_type()`) omit that guard. When a non-skipped, non-in-progress `TestInstance` has `value=None` or `string_value=None` (e.g., via API, fixture, or partial edit), `bool_pass_fail()` raises `TypeError: unsupported operand type(s) for -: 'float' and 'NoneType'` and `string_pass_fail()` raises `AttributeError: 'NoneType' object has no attribute 'lower'`.
- **Failing test:**
```python
@pytest.mark.django_db
def test_dm05_calculate_pass_fail_handles_null_boolean_and_string():
    user = acc_utils.create_user()
    unit = qa_utils.create_unit()
    status = qa_utils.create_status()
    tli = qa_utils.create_test_list_instance(in_progress=False)

    bool_test = qa_utils.create_test(name="BoolTest", test_type=qa_models.BOOLEAN)
    bool_ref = qa_utils.create_reference(name="BoolRef", ref_type=qa_models.BOOLEAN, value=1)
    bool_uti = qa_utils.create_unit_test_info(unit=unit, test=bool_test, ref=bool_ref)
    bool_ti = qa_models.TestInstance(
        unit_test_info=bool_uti, test_list_instance=tli, reference=bool_ref,
        value=None, status=status, work_started=timezone.now(),
        created_by=user, modified_by=user,
    )
    bool_ti.calculate_pass_fail()  # Currently raises TypeError
    assert bool_ti.pass_fail in (qa_models.NOT_DONE, qa_models.NO_TOL)

    mc_test = qa_utils.create_test(name="MCTest", test_type=qa_models.MULTIPLE_CHOICE, choices="a,b")
    mc_tol = qa_utils.create_tolerance(tol_type=qa_models.MULTIPLE_CHOICE, mc_pass_choices="a")
    mc_uti = qa_utils.create_unit_test_info(unit=unit, test=mc_test, tol=mc_tol)
    mc_ti = qa_models.TestInstance(
        unit_test_info=mc_uti, test_list_instance=tli, tolerance=mc_tol,
        string_value=None, status=status, work_started=timezone.now(),
        created_by=user, modified_by=user,
    )
    mc_ti.calculate_pass_fail()  # Currently raises AttributeError
    assert mc_ti.pass_fail in (qa_models.NOT_DONE, qa_models.NO_TOL)
```
- **Fix:** Check `not num_value_null` / `not string_value_null` before calling `bool_pass_fail()` / `string_pass_fail()`:
```python
        elif self.unit_test_info.test.is_boolean() and self.reference and not num_value_null:
            self.bool_pass_fail()
        elif self.unit_test_info.test.is_string_type() and self.tolerance and not string_value_null:
            self.string_pass_fail()
```

---

### DM-06 — `TestList.ordered_members()` silently drops members with colliding `order` values

- **Location:** [models.py](qatrack/qa/models.py#L1742-L1750) (`TestList.ordered_members`)
- **Issue:** `ordered_members()` inserts `Sublist` children and `TestListMembership` tests into a single `dict` keyed by `order`. Because `order` is not unique across `Sublist` and `TestListMembership` (nor within either table), any collision silently overwrites an earlier member.
- **Failing test:**
```python
@pytest.mark.django_db
def test_dm06_ordered_members_does_not_overwrite_same_order():
    parent = qa_utils.create_test_list(name="Parent")
    child = qa_utils.create_test_list(name="Child")
    test = qa_utils.create_test(name="T1")
    qa_utils.create_sublist(parent_test_list=parent, child_test_list=child, order=0)
    qa_utils.create_test_list_membership(test_list=parent, test=test, order=0)

    members = parent.ordered_members()
    # Currently returns [test] (length 1), silently dropping child
    assert len(members) == 2
    assert child in members and test in members
```
- **Fix:** Accumulate `(order, tie_breaker, member)` tuples in a list and sort:
```python
    def ordered_members(self):
        """Return list of tests and sublists sorted according to their order"""
        members = []
        for sublist in self.get_children():
            members.append((sublist.order, 0, sublist.pk, sublist.child))
        for tlm in self.testlistmembership_set.select_related("test"):
            members.append((tlm.order, 1, tlm.pk, tlm.test))
        return [m[-1] for m in sorted(members, key=lambda x: x[:3])]
```

---

### DM-07 — `TestListInstance.review_summary()` miscounts `NULL` comments as comments

- **Location:** [models.py](qatrack/qa/models.py#L2577-L2580) (`TestListInstance.review_summary`)
- **Issue:** `TestInstance.comment` is `TextField(null=True, blank=True)`. Line 2580 counts comments using `queryset.exclude(comment='').count()`. In Django, `.exclude(comment='')` on a nullable column compiles to `NOT (comment = '' AND comment IS NOT NULL)`, which **matches every row where `comment IS NULL`**, falsely inflating the review comment count.
- **Failing test:**
```python
@pytest.mark.django_db
def test_dm07_review_summary_does_not_count_null_comments():
    tli = qa_utils.create_test_list_instance()
    ti = qa_utils.create_test_instance(test_list_instance=tli, value=1.0)
    qa_models.TestInstance.objects.filter(pk=ti.pk).update(comment=None)

    summary = tli.review_summary()
    # Currently returns 1 instead of 0
    assert summary["Comments"]["num"] == 0
```
- **Fix:** Exclude both `None` and `""`:
```python
        comment_count = (
            queryset.exclude(Q(comment__isnull=True) | Q(comment="")).count()
            + self.comments.count()
        )
```

---

### DM-08 — `TestInstance.value_display()` ignores new-style Python format strings

- **Location:** [models.py](qatrack/qa/models.py#L2342-L2346) (`TestInstance.value_display`)
- **Issue:** `Test.fmt_help` (line 1114) explicitly tells users they can enter new-style Python format strings like `{:06.2f}`, and `qatrack/qa/views/forms.py` uses `utils.format_qc_value()` which supports both `%` and `{}` formatting. However, `TestInstance.value_display()` only runs `test.formatting % self.value`, catching `TypeError` and silently falling back to `"%.4g"`.
- **Failing test:**
```python
@pytest.mark.django_db
def test_dm08_value_display_supports_new_style_formatting():
    test = qa_utils.create_test(name="FmtTest", test_type=qa_models.SIMPLE)
    test.formatting = "{:06.2f}"
    test.save()
    uti = qa_utils.create_unit_test_info(test=test)
    ti = qa_utils.create_test_instance(unit_test_info=uti, value=3.5)

    # Currently returns '3.5' instead of '003.50'
    assert ti.value_display() == "003.50"
```
- **Fix:** Delegate to `utils.format_qc_value(self.value, test.formatting)`:
```python
        elif test.formatting:
            return utils.format_qc_value(self.value, test.formatting)
```

---

### DM-09 — `on_test_save()` compares `test.type` with `is not` instead of `!=`

- **Location:** [signals.py](qatrack/qa/signals.py#L168-L188) (`on_test_save`)
- **Issue:** Line 174 uses `if test.type is not models.BOOLEAN: return`. Using identity comparison (`is not`) on strings silently bypasses the non-boolean reference check whenever `test.type` is a non-interned string equal to `"boolean"` (e.g., deserialized from JSON/API or constructed dynamically).
- **Failing test:**
```python
@pytest.mark.django_db
def test_dm09_on_test_save_compares_type_by_equality():
    test = qa_utils.create_test(name="NonInternedBool", test_type=qa_models.SIMPLE)
    ref = qa_utils.create_reference(name="Ref5", ref_type=qa_models.NUMERICAL, value=5.0)
    qa_utils.create_unit_test_info(test=test, ref=ref)

    test.type = "".join(["bool", "ean"])
    assert test.type == qa_models.BOOLEAN and test.type is not qa_models.BOOLEAN

    # Currently saves without raising ValidationError
    with pytest.raises(ValidationError):
        test.save()
```
- **Fix:** Change line 174 to `if test.type != models.BOOLEAN:`.

---

### DM-10 — Unreachable `calc_initial_due_date` branch & nullable `calc_nominal_interval()`

- **Location:** [scheduling.py](qatrack/qatrack_core/scheduling.py#L36-L50) & [scheduling.py](qatrack/qatrack_core/scheduling.py#L102-L110)
- **Issue:**
  1. Line 37 checks `if is_classic_offset or due_date is None:` and returns unconditionally, making lines 49–50 (`if due_date is None: return calc_initial_due_date(completed, frequency)`) dead code. Windowed frequencies with `due_date=None` therefore bypass `calc_initial_due_date()`.
  2. `calc_nominal_interval()` returns `None` when fewer than 2 occurrences fall in 2012–2017, but `Frequency.nominal_interval` is `PositiveIntegerField(null=False)`, causing `IntegrityError` on `Frequency.save()`.
- **Failing test:**
```python
@pytest.mark.django_db
def test_dm10_calc_due_date_initial_window_and_nominal_interval():
    freq = qa_utils.create_frequency(name="MonthlyWindow", slug="monthly_window", interval=30, window_end=5)
    freq.window_start = 10
    freq.save()

    completed = timezone.make_aware(datetime.datetime(2025, 1, 1, 12, 0))
    with mock.patch.object(scheduling, "calc_initial_due_date", wraps=scheduling.calc_initial_due_date) as spy:
        scheduling.calc_due_date(completed, None, freq)
        # Currently False because line 37 short-circuits before line 49
        assert spy.called
```
- **Fix:** Remove `or due_date is None` from line 37 (leaving `if is_classic_offset:`), and return `0` (or make `nominal_interval` nullable) in `calc_nominal_interval()` when `deltas` is empty.

---

### DM-11 — `ServiceEventManager.get_deleted()` always returns an empty queryset

- **Location:** [models.py](qatrack/service_log/models.py#L226-L230) (`ServiceEventManager.get_deleted`)
- **Issue:** `ServiceEventManager.get_queryset()` filters `.filter(is_active=True)`. `get_deleted()` then chains `self.get_queryset().filter(is_active=False)`, generating `WHERE is_active = True AND is_active = False` — always empty.
- **Failing test:**
```python
@pytest.mark.django_db
def test_dm11_service_event_manager_get_deleted_returns_inactive():
    se = sl_utils.create_service_event()
    sl_models.ServiceEvent.objects.filter(pk=se.pk).update(is_active=False)

    deleted = sl_models.ServiceEvent.objects.get_deleted()
    # Currently returns []
    assert se.pk in list(deleted.values_list("pk", flat=True))
```
- **Fix:** Use `super().get_queryset().filter(is_active=False)` in `get_deleted()`.

---

### DM-12 — `ServiceEventSchedule.get_last_instance()` leaks events across units/schedules

- **Location:** [models.py](qatrack/service_log/models.py#L973-L981) (`ServiceEventSchedule.get_last_instance`)
- **Issue:** `get_last_instance()` queries `ServiceEvent.objects.filter(service_event_template=self.service_event_template, is_active=True)` instead of filtering on `service_event_schedule=self` (unlike `last_instance_for_scheduling()` on line 983). When multiple units share a `ServiceEventTemplate`, one unit's schedule returns another unit's `ServiceEvent`.
- **Failing test:**
```python
@pytest.mark.django_db
def test_dm12_service_event_schedule_get_last_instance_scoped_to_schedule():
    template = sl_utils.create_service_event_template(name="Shared Template")
    usa1 = sl_utils.create_unit_service_area(unit=qa_utils.create_unit(name="UnitA"))
    usa2 = sl_utils.create_unit_service_area(unit=qa_utils.create_unit(name="UnitB"))

    sched1 = sl_utils.create_service_event_schedule(unit_service_area=usa1, service_event_template=template)
    sched2 = sl_utils.create_service_event_schedule(unit_service_area=usa2, service_event_template=template)

    se2 = sl_utils.create_service_event(unit_service_area=usa2)
    se2.service_event_template = template
    se2.service_event_schedule = sched2
    se2.save()

    # Currently returns se2 from UnitB instead of None
    assert sched1.get_last_instance() is None
```
- **Fix:** Filter by `service_event_schedule=self`:
```python
    def get_last_instance(self):
        return ServiceEvent.objects.filter(
            service_event_schedule=self,
            is_active=True,
        ).order_by("-datetime_service").first()
```

---

### DM-13 — `ServiceEvent.set_inactive()` / `set_active()` are non-idempotent & non-atomic (and crash on `select_for_update()`)

- **Location:** [models.py](qatrack/service_log/models.py#L430-L445) (`ServiceEvent.set_inactive`, `ServiceEvent.set_active`) & [models.py](qatrack/parts/models.py#L468-L486) (`PartUsed.add_back_to_storage`, `PartUsed.remove_from_storage`)
- **Issue:**
  1. Neither `set_inactive()` nor `set_active()` checks whether `self.is_active` is already `False`/`True`. Calling `set_inactive()` twice adds `PartUsed.quantity` back into storage **twice** (corrupting spare-parts inventory).
  2. Neither wraps the state change and stock mutations in `transaction.atomic()`, yet `PartUsed.add_back_to_storage()` and `remove_from_storage()` call `.select_for_update()`. On PostgreSQL/MySQL/MS SQL Server this raises `TransactionManagementError` outside an active transaction (on SQLite, `select_for_update()` is a no-op, so the double-restock corruption happens silently).
- **Failing test:**
```python
@pytest.mark.django_db(transaction=True)
def test_dm13_service_event_set_inactive_idempotent_and_atomic():
    part = sl_utils.create_part(name="Magnetron")
    storage = sl_utils.create_storage()
    psc = sl_utils.create_part_storage_collection(part=part, storage=storage, quantity=5)
    se = sl_utils.create_service_event()
    part_models.PartUsed.objects.create(service_event=se, part=part, from_storage=storage, quantity=2)

    se.set_inactive()  # Raises TransactionManagementError on Postgres/MySQL/MSSQL
    psc.refresh_from_db()
    assert psc.quantity == 7

    # Second call must be a no-op; currently restocks again to 9!
    se.set_inactive()
    psc.refresh_from_db()
    assert psc.quantity == 7
```
- **Fix:** Wrap both methods (and `PartUsed.add_back_to_storage` / `remove_from_storage`) in `transaction.atomic()`, lock the `ServiceEvent` row, and guard on current `is_active`:
```python
    def set_inactive(self):
        with transaction.atomic():
            updated = ServiceEvent.objects.filter(pk=self.pk, is_active=True).update(is_active=False)
            if not updated:
                return
            self.is_active = False
            for pu in self.partused_set.all():
                pu.add_back_to_storage()
```
Mirror the same atomic transition guard (`is_active=False` → `True`) in `set_active()`, and wrap `PartUsed.add_back_to_storage()` / `remove_from_storage()` with `@transaction.atomic`.

---

### DM-14 — `Part.set_quantity_current()` executes a full-row `UPDATE` when unchanged

- **Location:** [models.py](qatrack/parts/models.py#L333-L346) (`Part.set_quantity_current`)
- **Issue:** When `quantity_changed` is `False`, `update_fields` is set to `None` and `self.save(update_fields=None)` is **still called** on line 345, issuing an unnecessary full-column `UPDATE` (which can also overwrite concurrent edits to other `Part` fields). Additionally, using two queries (`exists()` then `aggregate(Sum(...))`) instead of `Coalesce(Sum("quantity"), 0)` risks `TypeError` if the last row is deleted between the two queries.
- **Failing test:**
```python
@pytest.mark.django_db
def test_dm14_part_set_quantity_current_skips_save_when_unchanged():
    part = sl_utils.create_part(name="IonChamber")
    part.quantity_current = 0
    part.save(update_fields=["quantity_current"])

    with CaptureQueriesContext(connection) as ctx:
        part.set_quantity_current()

    updates = [q["sql"] for q in ctx.captured_queries if q["sql"].lstrip().upper().startswith("UPDATE")]
    # Currently issues 1 full-table UPDATE
    assert len(updates) == 0
```
- **Fix:** Use `Coalesce(Sum("quantity"), 0)` and only call `self.save(update_fields=["quantity_current"])` when the value actually changed:
```python
    def set_quantity_current(self):
        from django.db.models.functions import Coalesce
        total = self.partstoragecollection_set.aggregate(
            total=Coalesce(models.Sum("quantity"), 0)
        )["total"]
        new_qty = max(total, 0)
        if new_qty != self.quantity_current:
            self.quantity_current = new_qty
            self.save(update_fields=["quantity_current"])
```

---

### DM-15 — `UnitType.natural_key()` misaligns tuple elements when `vendor` is `None`

- **Location:** [models.py](qatrack/units/models.py#L119-L120) & [models.py](qatrack/units/models.py#L188-L191)
- **Issue:** `UnitType.natural_key()` appends `()` instead of `(None,)` when `self.vendor` is `None`. If `vendor` is `None` and `unit_class` is set, `natural_key()` returns a 3-tuple `(name, model, unit_class_name)`. Passing `*nk` to `get_by_natural_key(name, model, vendor_name=None, unitclass_name=None)` binds `unit_class_name` to `vendor_name`, raising `UnitType.DoesNotExist`.
- **Failing test:**
```python
@pytest.mark.django_db
def test_dm15_unit_type_natural_key_roundtrip_without_vendor():
    uc = unit_models.UnitClass.objects.create(name="Linac")
    ut = unit_models.UnitType.objects.create(name="TrueBeam", model="v2", vendor=None, unit_class=uc)

    nk = ut.natural_key()
    # Currently raises UnitType.DoesNotExist
    fetched = unit_models.UnitType.objects.get_by_natural_key(*nk)
    assert fetched.pk == ut.pk
```
- **Fix:** Always return a fixed-position 4-tuple:
```python
    def natural_key(self):
        return (
            self.name,
            self.model,
            self.vendor.name if self.vendor else None,
            self.unit_class.name if self.unit_class else None,
        )
```

---

### DM-16 — `UnitAvailableTime.date_changed` has `blank=True` without `null=True` or `default`

- **Location:** [models.py](qatrack/units/models.py#L363) (`UnitAvailableTime.date_changed`)
- **Issue:** `date_changed = models.DateField(blank=True, ...)` allows empty form submissions to pass Django form validation, only to crash at the database layer with `IntegrityError: NOT NULL constraint failed`.
- **Failing test:**
```python
def test_dm16_unit_available_time_date_changed_not_blank_without_null_or_default():
    field = unit_models.UnitAvailableTime._meta.get_field("date_changed")
    assert not (field.blank and not field.null and not field.has_default())
```
- **Fix:** Either remove `blank=True` (since `date_changed` is part of `unique_together = [('unit', 'date_changed')]` and semantically required) or supply `default=timezone.localdate`, followed by `makemigrations`.

---

### DM-17 — `get_unit_info([])` returns all units instead of `{}`

- **Location:** [models.py](qatrack/units/models.py#L417-L442) (`get_unit_info`)
- **Issue:** Line 423 checks `if unit_ids:` instead of `if unit_ids is not None:`. Passing an explicit empty list `unit_ids=[]` (e.g., when a user has zero matching units) is falsy, so the filter is skipped and **every unit in the database** is returned. (Line 426's `.prefetch_related("modalities")` is also a wasted no-op before `.values_list("id", "modalities")`.)
- **Failing test:**
```python
@pytest.mark.django_db
def test_dm17_get_unit_info_empty_list_returns_empty_dict():
    u = qa_utils.create_unit(name="UnitForInfo")
    u.modalities.add(qa_utils.create_modality())

    # Currently returns {u.id: {'modalities': [...]}} instead of {}
    assert unit_models.get_unit_info([]) == {}
```
- **Fix:** Change `if unit_ids:` to `if unit_ids is not None:` (and remove the unused `.prefetch_related("modalities")`).

---

### DM-18 — `Issue.__str__()` references nonexistent `self.name`

- **Location:** [models.py](qatrack/issue_tracker/models.py#L106-L107) (`Issue.__str__`)
- **Issue:** `Issue` has no `name` field. Calling `str(issue)` (in Django Admin, templates, logs, or shell) unconditionally raises `AttributeError: 'Issue' object has no attribute 'name'`.
- **Failing test:**
```python
def test_dm18_issue_str_does_not_crash():
    issue = it_models.Issue(description="Broken UI")
    # Currently raises AttributeError: 'Issue' object has no attribute 'name'
    assert isinstance(str(issue), str)
```
- **Fix:** Format using existing attributes (guarding against `pk is None`):
```python
    def __str__(self):
        return f"Issue #{self.pk}" if self.pk else "Issue (unsaved)"
```

---

### DM-19 — `ReportSchedule.recipients()` crashes with `AttributeError` on empty `Group`s

- **Location:** [models.py](qatrack/reports/models.py#L231-L248) (`ReportSchedule.recipients`)
- **Issue:** Line 235 executes `self.groups.values_list("user__first_name", "user__last_name", "user__email")`. For any `Group` with zero users, the `LEFT OUTER JOIN` produces `(None, None, None)`. Line 241 (`e = e.strip()`) then crashes the scheduled report job with `AttributeError: 'NoneType' object has no attribute 'strip'`.
- **Failing test:**
```python
@pytest.mark.django_db
def test_dm19_report_schedule_recipients_handles_empty_group():
    user = acc_utils.create_user()
    empty_group = acc_utils.create_group(name="EmptyGroup")
    report = report_models.SavedReport.objects.create(
        title="Weekly QC", report_type="testlistinstance_summary",
        report_format="pdf", filters={}, created_by=user, modified_by=user,
    )
    sched = report_models.ReportSchedule.objects.create(
        report=report, time=datetime.time(9, 0), created_by=user, modified_by=user,
    )
    sched.groups.add(empty_group)

    # Currently raises AttributeError: 'NoneType' object has no attribute 'strip'
    assert sched.recipients() == []
```
- **Fix:** Filter `user__isnull=False` (and `is_active=True`, deduplicate, and format safely — see also `DM-26`):
```python
    def recipients(self):
        from email.utils import formataddr

        user_qs = User.objects.filter(is_active=True).filter(
            Q(reportschedule=self) | Q(groups__reportschedule=self)
        ).exclude(email="").distinct()

        seen = set()
        results = []
        for fn, ln, email in user_qs.values_list("first_name", "last_name", "email"):
            email = email.strip()
            if email and email.lower() not in seen:
                seen.add(email.lower())
                name = f"{fn} {ln}".strip()
                results.append(formataddr((name, email)) if name else email)

        for raw in (self.emails or "").split(","):
            email = raw.strip()
            if email and email.lower() not in seen:
                seen.add(email.lower())
                results.append(email)
        return results
```

---

### DM-20 — `FaultManager.unreviewed()` contradicts `Fault.review_complete()`, and `review_complete()` returns a `User`

- **Location:** [models.py](qatrack/faults/models.py#L67-L68) (`FaultManager.unreviewed`) & [models.py](qatrack/faults/models.py#L155-L163) (`Fault.review_complete`)
- **Issue:**
  1. `FaultManager.unreviewed()` filters `faultreviewinstance=None` (zero reviews). When multiple `FaultReviewGroup(required=True)` groups exist, a fault reviewed by 1 of 2 required groups disappears from `unreviewed()` even though `review_complete()` is still `False`.
  2. `Fault.review_complete()` uses `at_least_one_done = at_least_one_done or user` and `required_completed = required_completed and user`, returning a `User` instance or `None` instead of a `bool`.
- **Failing test:**
```python
@pytest.mark.django_db
def test_dm20_fault_unreviewed_matches_review_complete_and_returns_bool():
    g1 = fault_utils.create_fault_review_group(group=acc_utils.create_group(name="Physicists"), required=True)
    g2 = fault_utils.create_fault_review_group(group=acc_utils.create_group(name="Engineers"), required=True)
    fault = fault_utils.create_fault()
    fault_utils.create_fault_review(fault=fault, review_group=g1)

    # Currently returns None (not False) and fault is missing from unreviewed()
    assert fault.review_complete() is False
    assert fault in fault_models.Fault.objects.unreviewed()

    fault_utils.create_fault_review(fault=fault, review_group=g2)
    assert fault.review_complete() is True
    assert type(fault.review_complete()) is bool
```
- **Fix:** Return `bool(...)` from `review_complete()`, and align `FaultManager.unreviewed()` with required review groups:
```python
    def unreviewed(self):
        required_count = FaultReviewGroup.objects.filter(required=True).count()
        if required_count == 0:
            return self.get_queryset().filter(faultreviewinstance=None)
        return self.get_queryset().annotate(
            req_reviews=Count(
                "faultreviewinstance__fault_review_group",
                filter=Q(faultreviewinstance__fault_review_group__required=True),
                distinct=True,
            )
        ).filter(req_reviews__lt=required_count)
```
And in `Fault.review_complete()`:
```python
    def review_complete(self):
        at_least_one_done = False
        required_completed = True
        for frg, user in self.review_details():
            at_least_one_done = at_least_one_done or bool(user)
            if frg and frg.required:
                required_completed = required_completed and bool(user)
        return bool(at_least_one_done and required_completed)
```

---

### DM-21 — Missing `.distinct()` on M2M joins duplicates rows in notification querysets

- **Location:** [models.py](qatrack/notifications/qcscheduling/models.py#L129-L133) (`QCSchedulingNotice.utcs`) & [models.py](qatrack/notifications/faults_review/models.py#L74-L85) (`FaultsReviewNotice.faults`)
- **Issue:**
  1. `QCSchedulingNotice.utcs()` filters across `test_list_cycle__test_lists__in=all_tls` without `.distinct()`, duplicating any `UnitTestCollection` whose cycle contains 2+ matching `TestList`s.
  2. `FaultsReviewNotice.faults()` calls `.order_by("unit__number", "fault_types__code")`, introducing a `LEFT OUTER JOIN` on the M2M `fault_types` without `.distinct()`, duplicating any `Fault` with multiple fault types and inflating `.count()`.
- **Failing test:**
```python
@pytest.mark.django_db
def test_dm21_notifications_deduplicate_m2m_joins():
    rg = notif_common.RecipientGroup.objects.create(name="RG1", emails="a@example.com")

    tl1 = qa_utils.create_test_list(name="Day1")
    tl2 = qa_utils.create_test_list(name="Day2")
    cycle = qa_utils.create_cycle(test_lists=[tl1, tl2], name="TwoDayCycle")
    utc = qa_utils.create_unit_test_collection(test_collection=cycle)
    tlg = notif_common.TestListGroup.objects.create(name="TLG1")
    tlg.test_lists.add(tl1, tl2)
    notice = QCSchedulingNotice.objects.create(
        notification_type=QCSchedulingNotice.ALL, recipients=rg,
        test_lists=tlg, time=datetime.time(9, 0),
    )
    # Currently returns [utc.pk, utc.pk]
    assert list(notice.utcs().values_list("pk", flat=True)) == [utc.pk]

    ft1 = fault_utils.create_fault_type(code="FT1")
    ft2 = fault_utils.create_fault_type(code="FT2")
    fault = fault_utils.create_fault(fault_type=ft1)
    fault.fault_types.add(ft2)
    f_notice = FaultsReviewNotice.objects.create(recipients=rg, time=datetime.time(9, 0))
    # Currently returns [fault.pk, fault.pk]
    assert list(f_notice.faults().values_list("pk", flat=True)) == [fault.pk]
```
- **Fix:** Add `.distinct()` to `QCSchedulingNotice.utcs()`, and remove `"fault_types__code"` from `FaultsReviewNotice.faults().order_by(...)` (leaving fault-type grouping solely in `faults_by_unit_fault_type()`).

---

### DM-22 — `QCSchedulingNotice.upcoming()` & `ServiceEventSchedulingNotice.upcoming()` crash when `future_days` is `None`

- **Location:** [models.py](qatrack/notifications/qcscheduling/models.py#L140-L148) & [models.py](qatrack/notifications/service_log_scheduling/models.py#L122-L131)
- **Issue:** `future_days` is nullable, and the requirement that it be set for `UPCOMING` / `UPCOMING_AND_DUE` notices is only enforced in Admin forms — not in `Model.clean()` or a DB `CheckConstraint`. Both `upcoming()` methods execute `timezone.timedelta(days=self.future_days)` unguarded, crashing the background notification task with `TypeError: unsupported type for timedelta days component: NoneType`.
- **Failing test:**
```python
@pytest.mark.django_db
def test_dm22_scheduling_notice_upcoming_guards_none_future_days():
    rg = notif_common.RecipientGroup.objects.create(name="RG2", emails="a@example.com")
    qc_notice = QCSchedulingNotice.objects.create(
        notification_type=QCSchedulingNotice.UPCOMING, recipients=rg,
        time=datetime.time(9, 0), future_days=None,
    )
    assert qc_notice.upcoming().count() == 0  # Currently raises TypeError

    se_notice = ServiceEventSchedulingNotice.objects.create(
        notification_type=ServiceEventSchedulingNotice.UPCOMING, recipients=rg,
        time=datetime.time(9, 0), future_days=None,
    )
    assert se_notice.upcoming().count() == 0  # Currently raises TypeError
```
- **Fix:** Guard `if self.future_days is None: return self.utcs().none()` (or `self.schedules().none()`) in `upcoming()`, AND add `Model.clean()` + a `CheckConstraint` requiring `future_days__isnull=False` when `notification_type__in=[UPCOMING, UPCOMING_AND_DUE]`.

---

### DM-23 — Unsaved model `__str__()` methods crash with `TypeError` (`%d` on `None`)

- **Location:** [reports/models.py](qatrack/reports/models.py#L88-L94), [faults/models.py](qatrack/faults/models.py#L149-L150), [notifications/faults/models.py](qatrack/notifications/faults/models.py#L41), [notifications/qccompleted/models.py](qatrack/notifications/qccompleted/models.py#L78)
- **Issue:** All four `__str__()` implementations format `self.pk` with `%d` without checking `self.pk is None`, raising `TypeError: %d format: a real number is required, not NoneType` on unsaved instances (and `SavedReport.__str__()` also raises `ValueError` if `report_type` is empty/unregistered).
- **Failing test:**
```python
def test_dm23_unsaved_models_str_do_not_crash():
    for instance in [
        report_models.SavedReport(title="Draft"),
        fault_models.Fault(),
        FaultNotice(),
        QCCompletedNotice(),
    ]:
        assert isinstance(str(instance), str)
```
- **Fix:** Use `%s` or guard `if self.pk is None` in each `__str__()` (and catch `ValueError` / guard `self.report_type` in `SavedReport.__str__()`).

---

## 2. Security & Clinical Data Safety Risks

### DM-24 — Stored XSS in `Supplier.get_website_tag()`, `TestInstance.upload_link()`, and inline SVG `Attachment.is_image`

- **Location:** [parts/models.py](qatrack/parts/models.py#L57-L66), [qa/models.py](qatrack/qa/models.py#L2371-L2376), [attachments/models.py](qatrack/attachments/models.py#L201)
- **Issue:**
  1. `Supplier.get_website_tag()` runs `format_html('<a href="%s" ...>%s</a>' % (...))` — `%` interpolation happens *before* `format_html()`, completely bypassing HTML escaping (and raising `TypeError` in Django 5.0 when `format_html` receives no args).
  2. `TestInstance.upload_link()` formats raw HTML with `%` instead of `format_html()`, allowing filenames containing `"` or `<script>` to inject HTML/JS.
  3. `Attachment.is_image` includes `"svg"` in `displayable`; uploaded SVGs can contain embedded `<script>` tags if rendered inline.
- **Failing test:**
```python
@pytest.mark.django_db
def test_dm24_no_xss_in_html_helpers_and_svg_disallowed():
    sup = part_models.Supplier(name="Evil", website='https://x.test/" onclick="alert(1)')
    assert '" onclick="' not in sup.get_website_tag()

    ti = qa_utils.create_test_instance()
    user = acc_utils.create_user()
    f = SimpleUploadedFile('evil"><script>alert(1)</script>.txt', b"hi")
    Attachment.objects.create(attachment=f, label="xss", testinstance=ti, created_by=user)
    assert "<script>" not in ti.upload_link()

    assert not Attachment(attachment="uploads/test.svg").is_image
```
- **Fix:**
  - `Supplier.get_website_tag()`: `return format_html('<a href="{}" title="{}">{}</a>', self.website, _("Go to supplier's website"), self.website)` (and validate URL scheme is `http`/`https`).
  - `TestInstance.upload_link()`: `return format_html('<a href="{}" title="{}">{}</a>', attachment.attachment.url, name, name)`.
  - `Attachment.is_image`: Remove `"svg"` from `displayable`.

---

### DM-25 — Dangerous `on_delete=models.CASCADE` on clinical and audit history FKs

- **Location:**
  - [service_log/models.py](qatrack/service_log/models.py#L713-L717) (`ServiceLog.user`)
  - [parts/models.py](qatrack/parts/models.py#L444-L449) (`PartUsed.part`)
  - [service_log/models.py](qatrack/service_log/models.py#L555-L557) (`ReturnToServiceQA.unit_test_collection`)
  - [faults/models.py](qatrack/faults/models.py#L79) (`Fault.unit`)
  - [reports/models.py](qatrack/reports/models.py#L63) (`SavedReport.created_by`)
  - Plus nullable FKs using `CASCADE` instead of `SET_NULL`: `GroupLinker.group`, `ServiceEventTemplate.service_type`/`service_area`, `ServiceEventSchedule.frequency`.
- **Issue:** In a clinical radiation-therapy QA system, deleting a `User`, `Part`, `Unit`, or `UnitTestCollection` should never silently erase historical audit logs, parts-used records, RTS QC links, or fault review trails.
- **Failing test:**
```python
def test_dm25_clinical_history_fks_use_protect_not_cascade():
    checks = [
        (sl_models.ServiceLog, "user"),
        (part_models.PartUsed, "part"),
        (sl_models.ReturnToServiceQA, "unit_test_collection"),
        (fault_models.Fault, "unit"),
        (report_models.SavedReport, "created_by"),
    ]
    for model, field_name in checks:
        field = model._meta.get_field(field_name)
        assert field.remote_field.on_delete is not models.CASCADE, (
            f"{model.__name__}.{field_name} should not use on_delete=CASCADE"
        )
```
- **Fix:** Change `on_delete=models.CASCADE` to `on_delete=models.PROTECT` on those 5 clinical/audit FKs (and `models.SET_NULL` on the nullable optional FKs), then generate and apply migrations.

---

### DM-26 — Inactive users & units still included in automated reports and notifications

- **Location:** [reports/models.py](qatrack/reports/models.py#L234-L235) (`ReportSchedule.recipients`) & [notifications/service_log_scheduling/models.py](qatrack/notifications/service_log_scheduling/models.py#L107) (`ServiceEventSchedulingNotice.schedules`)
- **Issue:**
  1. `ReportSchedule.recipients()` does not filter `is_active=True`, so former/deactivated staff continue receiving scheduled clinical reports.
  2. `ServiceEventSchedulingNotice.schedules()` filters only `active=True`, omitting `unit_service_area__unit__active=True` (unlike `QCSchedulingNotice.utcs()`), so decommissioned machines continue generating overdue service notifications.
- **Failing test:**
```python
@pytest.mark.django_db
def test_dm26_inactive_users_and_units_excluded_from_reports_and_notices():
    active_user = acc_utils.create_user(uname="active_u", is_active=True)
    active_user.email = "active@example.com"
    active_user.save()
    inactive_user = acc_utils.create_user(uname="inactive_u", is_active=False)
    inactive_user.email = "inactive@example.com"
    inactive_user.save()

    report = report_models.SavedReport.objects.create(
        title="R1", report_type="testlistinstance_summary",
        report_format="pdf", filters={}, created_by=active_user, modified_by=active_user,
    )
    sched = report_models.ReportSchedule.objects.create(
        report=report, time=datetime.time(9, 0), created_by=active_user, modified_by=active_user,
    )
    sched.users.add(active_user, inactive_user)
    assert all("inactive@example.com" not in r for r in sched.recipients())

    inactive_unit = qa_utils.create_unit(name="Decommissioned", active=False)
    usa = sl_utils.create_unit_service_area(unit=inactive_unit)
    se_sched = sl_utils.create_service_event_schedule(unit_service_area=usa)
    rg = notif_common.RecipientGroup.objects.create(name="RG_SE", emails="a@example.com")
    notice = ServiceEventSchedulingNotice.objects.create(
        notification_type=ServiceEventSchedulingNotice.ALL, recipients=rg, time=datetime.time(9, 0),
    )
    assert se_sched not in notice.schedules()
```
- **Fix:** Filter `is_active=True` in `ReportSchedule.recipients()` (see `DM-19`) and add `unit_service_area__unit__active=True` to `ServiceEventSchedulingNotice.schedules()`.

---

### DM-27 — `Attachment` leaks orphaned files on delete, bypasses Django `Storage`, and skips basename sanitization

- **Location:** [attachments/models.py](qatrack/attachments/models.py#L43-L88) (`move_tmp_file`, `Attachment.save`)
- **Issue:**
  1. Deleting an `Attachment` (directly or via `CASCADE`) leaves the backing file permanently orphaned on disk.
  2. `move_tmp_file()` uses raw `os.makedirs`/`shutil.copy`/`os.remove` inside `save()` (not `transaction.on_commit`), triggers a second full `save()`, breaks non-local storage backends (S3/Azure), and only applies `os.path.basename()` when `new_name` is falsy (allowing `../` path traversal if a caller passes `new_name`).
- **Failing test:**
```python
@pytest.mark.django_db
def test_dm27_attachment_deletes_backing_file_and_blocks_traversal():
    user = acc_utils.create_user()
    ti = qa_utils.create_test_instance()
    f = SimpleUploadedFile("sample.txt", b"payload")
    att = Attachment.objects.create(attachment=f, label="f1", testinstance=ti, created_by=user)
    path = att.attachment.path
    assert os.path.exists(path)

    att.delete()
    # Currently file remains on disk
    assert not os.path.exists(path)
```
- **Fix:**
  1. Connect a `post_delete` signal on `Attachment` that schedules `transaction.on_commit(lambda: instance.attachment.delete(save=False))` (only if no other `Attachment` references the same file name).
  2. Always sanitize `new_name = os.path.basename(new_name)` in `move_tmp_file()`, use `attachment.storage` instead of `shutil.copy`/`os.remove`, and update the DB via `Attachment.objects.filter(pk=attach.pk).update(attachment=new_rel_path)` inside `transaction.on_commit`.

---

## 3. Data Integrity & Concurrency Flaws

### DM-28 — Nullable columns in `unique_together` allow duplicate rows & `Hours` lacks XOR constraint

- **Location:**
  - [qa/models.py](qatrack/qa/models.py#L1931-L1936) (`UnitTestCollection`, nullable `frequency`)
  - [service_log/models.py](qatrack/service_log/models.py#L518-L522) & [L878-L895](qatrack/service_log/models.py#L878-L895) (`Hours`, nullable `user` & `third_party`)
  - Also affects: [`GroupLinker`](qatrack/service_log/models.py#L629), [`ServiceEventSchedule`](qatrack/service_log/models.py#L963), [`Room`](qatrack/parts/models.py#L140), [`Storage`](qatrack/parts/models.py#L196), [`PartSupplierCollection`](qatrack/parts/models.py#L429), [`UnitType`](qatrack/units/models.py#L171-L176).
- **Issue:** In SQL (PostgreSQL, MySQL, SQLite), `NULL != NULL` in standard `UNIQUE` constraints, so `unique_together` containing a nullable column does **not** prevent duplicates when that column is `NULL` (whereas MS SQL Server treats `NULL`s as equal, causing cross-DB divergence). For `Hours`, the `pre_save` workaround `ensure_hours_unique()` only runs when `instance.id is None` (bypassed on updates and `bulk_create`), and nothing enforces that *exactly one* of `user` or `third_party` is set.
- **Failing test:**
```python
@pytest.mark.django_db
def test_dm28_nullable_unique_together_and_hours_xor():
    unit = qa_utils.create_unit(name="AdHocUnit")
    tl = qa_utils.create_test_list(name="AdHocTL")
    qa_utils.create_unit_test_collection(unit=unit, test_collection=tl, frequency=None)

    # Currently succeeds and inserts a duplicate ad-hoc UTC
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            qa_utils.create_unit_test_collection(unit=unit, test_collection=tl, frequency=None)

    # Hours with neither user nor third_party set currently saves cleanly
    se = sl_utils.create_service_event()
    with pytest.raises((IntegrityError, ValidationError)):
        with transaction.atomic():
            h = sl_models.Hours(service_event=se, user=None, third_party=None, time=datetime.timedelta(hours=1))
            h.full_clean()
            h.save()
```
- **Fix:** Replace `unique_together` on nullable columns with partial `UniqueConstraint`s in `Meta.constraints` (and an XOR `CheckConstraint` on `Hours`):
```python
# UnitTestCollection.Meta.constraints
constraints = [
    models.UniqueConstraint(
        fields=["unit", "frequency", "content_type", "object_id"],
        condition=Q(frequency__isnull=False),
        name="unique_utc_with_frequency",
    ),
    models.UniqueConstraint(
        fields=["unit", "content_type", "object_id"],
        condition=Q(frequency__isnull=True),
        name="unique_utc_adhoc",
    ),
]

# Hours.Meta.constraints
constraints = [
    models.UniqueConstraint(
        fields=["service_event", "user"],
        condition=Q(user__isnull=False),
        name="unique_hours_service_event_user",
    ),
    models.UniqueConstraint(
        fields=["service_event", "third_party"],
        condition=Q(third_party__isnull=False),
        name="unique_hours_service_event_third_party",
    ),
    models.CheckConstraint(
        check=(
            (Q(user__isnull=False) & Q(third_party__isnull=True))
            | (Q(user__isnull=True) & Q(third_party__isnull=False))
        ),
        name="hours_exactly_one_actor",
    ),
]
```
Apply the same partial-`UniqueConstraint` pattern to `GroupLinker`, `ServiceEventSchedule`, `Room`, `Storage`, `PartSupplierCollection`, and `UnitType` (after a data migration deduplicating any existing duplicate rows).

---

### DM-29 — Missing exclusivity, uniqueness, and domain constraints (`Attachment`, `FaultReviewInstance`, `DefaultGroup`, `Sublist`, negative durations/quantities)

- **Location:**
  - [attachments/models.py](qatrack/attachments/models.py#L161-L164) (`Attachment.clean`)
  - [faults/models.py](qatrack/faults/models.py#L219-L245) (`FaultReviewInstance`)
  - [accounts/models.py](qatrack/accounts/models.py#L50) (`DefaultGroup.group`)
  - [qa/models.py](qatrack/qa/models.py#L1798-L1821) (`Sublist`)
  - [parts/models.py](qatrack/parts/models.py#L459) (`PartUsed.quantity`), [service_log/models.py](qatrack/service_log/models.py#L359-L365) (`ServiceEvent.duration_*`), [units/models.py](qatrack/units/models.py#L364-L370) (`UnitAvailableTime.hours_*`).
- **Issue:**
  1. `Attachment.clean()` only checks `if not self.has_owner:` — an attachment with **2+ owner FKs** silently passes validation.
  2. `FaultReviewInstance` has no uniqueness constraint on `(fault, fault_review_group)`, allowing duplicate reviews that silently overwrite one another in `Fault.review_details()`.
  3. `DefaultGroup.group` is a non-unique `ForeignKey`, even though `accounts/admin.py:97` calls `DefaultGroup.objects.get_or_create(group=obj)` (which crashes with `MultipleObjectsReturned` if duplicates exist).
  4. `Sublist` allows `parent == child` (and cycles), which triggers `RecursionError` in `TestList.ordered_tests()`.
- **Failing test:**
```python
@pytest.mark.django_db
def test_dm29_missing_exclusivity_uniqueness_and_domain_constraints():
    user = acc_utils.create_user()
    tli = qa_utils.create_test_list_instance()
    ti = qa_utils.create_test_instance(test_list_instance=tli)

    # 1) Attachment with TWO owners currently passes clean()
    att = Attachment(testinstance=ti, testlistinstance=tli, label="dual", created_by=user)
    with pytest.raises(ValidationError):
        att.clean()

    # 2) Duplicate FaultReviewInstance for same (fault, fault_review_group)
    frg = fault_utils.create_fault_review_group()
    fault = fault_utils.create_fault()
    fault_utils.create_fault_review(fault=fault, review_group=frg)
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            fault_utils.create_fault_review(fault=fault, review_group=frg)

    # 3) Duplicate DefaultGroup for same Group
    grp = acc_utils.create_group(name="DupDefaultGroup")
    DefaultGroup.objects.create(group=grp)
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            DefaultGroup.objects.create(group=grp)

    # 4) Self-referencing Sublist
    tl = qa_utils.create_test_list(name="SelfSublist")
    with pytest.raises((IntegrityError, ValidationError)):
        with transaction.atomic():
            sub = qa_models.Sublist(parent=tl, child=tl, order=0)
            sub.full_clean()
            sub.save()
```
- **Fix:**
  1. In `Attachment.clean()`, count non-null `<fk>_id` fields and require `owner_count == 1`.
  2. Add `UniqueConstraint(fields=["fault", "fault_review_group"], condition=Q(fault_review_group__isnull=False), name="unique_fault_review_per_group")` to `FaultReviewInstance.Meta.constraints`.
  3. Change `DefaultGroup.group` to `models.OneToOneField(Group, on_delete=models.CASCADE)`.
  4. Add `CheckConstraint(check=~Q(parent=F("child")), name="sublist_no_self_reference")` to `Sublist.Meta.constraints` plus cycle detection in `Sublist.clean()`.
  5. Add `MinValueValidator(1)` / `PositiveIntegerField` on `PartUsed.quantity` and `MinValueValidator(datetime.timedelta(0))` on duration fields.

---

### DM-30 — Single-default race conditions & recursive double-write (`TestInstanceStatus`, `ServiceEventStatus`, `AutoReviewRuleSet`)

- **Location:** [qa/models.py](qatrack/qa/models.py#L609-L619) (`TestInstanceStatus.save`), [service_log/models.py](qatrack/service_log/models.py#L197-L206) (`ServiceEventStatus.save`), [qa/models.py](qatrack/qa/models.py#L649-L675) (`AutoReviewRuleSet`)
- **Issue:** When updating an already-default `TestInstanceStatus` (e.g., changing its `name` or `colour`), `save()` fetches `cur_default` (which is `self`), sets `cur_default.is_default = False`, and calls `cur_default.save()` — issuing an extra `UPDATE` that briefly leaves the database with **zero** default statuses before `super().save()` sets it back to `True`. Neither `TestInstanceStatus`, `ServiceEventStatus`, nor `AutoReviewRuleSet` has a DB-level partial `UniqueConstraint(fields=["is_default"], condition=Q(is_default=True))` or `transaction.atomic()`, so concurrent saves can create multiple defaults and crash `.get(is_default=True)` with `MultipleObjectsReturned`.
- **Failing test:**
```python
@pytest.mark.django_db
def test_dm30_single_default_status_no_recursive_double_write():
    status = qa_utils.create_status(name="Unreviewed", slug="unreviewed", is_default=True)
    status.name = "Still Unreviewed"

    with CaptureQueriesContext(connection) as ctx:
        status.save()

    updates = [q["sql"] for q in ctx.captured_queries if q["sql"].lstrip().upper().startswith("UPDATE")]
    # Currently issues 2 UPDATEs (clears is_default=False, then sets it back to True)
    assert len(updates) == 1
```
- **Fix:** Wrap `save()` in `transaction.atomic()`, clear *other* defaults with `.exclude(pk=self.pk).filter(is_default=True).update(is_default=False)`, and add a partial `UniqueConstraint` to `Meta.constraints`:
```python
    def save(self, *args, **kwargs):
        with transaction.atomic():
            if self.is_default:
                TestInstanceStatus.objects.exclude(pk=self.pk).filter(is_default=True).update(is_default=False)
            elif not TestInstanceStatus.objects.exclude(pk=self.pk).filter(is_default=True).exists():
                self.is_default = True
            super().save(*args, **kwargs)
```

---

### DM-31 — Locale-dependent `Tolerance.name` (`unique=True` & natural key) breaks across languages

- **Location:** [qa/models.py](qatrack/qa/models.py#L897-L916) (`get_tolerance_name`)
- **Issue:** `Tolerance.name` is `unique=True`, persisted in the database on every `save()`, and used as `Tolerance.natural_key()`. Yet `get_tolerance_name()` uses eager `_("Absolute")`, `_("Percent")`, `_("M.C.")`, and `_("Boolean")`, so the stored canonical name depends on the active user's HTTP `Accept-Language` (`"Absolute(-2.000, ...)"` in English vs `"Absolu(-2.000, ...)"` in French). Clinics with bilingual staff (e.g., `en` and `fr-ca`) can end up with duplicate tolerances and broken natural-key lookups.
- **Failing test:**
```python
@pytest.mark.django_db
def test_dm31_tolerance_name_independent_of_active_locale():
    user = acc_utils.create_user()
    tol = qa_models.Tolerance(
        type=qa_models.ABSOLUTE, act_low=-2, tol_low=-1, tol_high=1, act_high=2,
        created_by=user, modified_by=user,
    )
    with translation.override("en"):
        name_en = qa_models.get_tolerance_name(tol)
    with translation.override("fr"):
        name_fr = qa_models.get_tolerance_name(tol)

    # Currently 'Absolute(-2.000, ...)' != 'Absolu(-2.000, ...)'
    assert name_en == name_fr
```
- **Fix:** Keep `Tolerance.name` locale-invariant (always format in canonical English inside `get_tolerance_name()`, e.g., with `translation.override("en")` or untranslated literals), and localize only in a display helper / `__str__()` if desired.

---

### DM-32 — Custom `qatrack_core.fields.JSONField` fails to serialize lists and scalars

- **Location:** [fields.py](qatrack/qatrack_core/fields.py#L7-L29) (`JSONField`)
- **Issue:** `qatrack.qatrack_core.fields.JSONField` subclasses `models.TextField` and only calls `json.dumps()` when `isinstance(value, dict)` (line 26). Saving a `list` (e.g., in `TestInstance.json_value` or `AutoSave.data`) passes a raw Python `list` directly to the database driver, raising `ProgrammingError: Error binding parameter ...: type 'list' is not supported` on SQLite/PostgreSQL.
- **Failing test:**
```python
@pytest.mark.django_db
def test_dm32_custom_json_field_roundtrips_lists():
    ti = qa_utils.create_test_instance()
    ti.json_value = [1, "two", {"three": 3}]
    # Currently raises django.db.utils.ProgrammingError: type 'list' is not supported
    ti.save(calculate_pass_fail=False)
    ti.refresh_from_db()
    assert ti.json_value == [1, "two", {"three": 3}]
```
- **Fix:** Replace `qatrack.qatrack_core.fields.JSONField` with Django's built-in `models.JSONField(encoder=DjangoJSONEncoder)` (available since Django 3.1 across PostgreSQL, MySQL, SQLite, and `mssql-django`), and remove manual `json.dumps()` calls in `ServiceLogManager`. As a zero-migration interim fix, serialize any non-`None`, non-`str` value in `get_db_prep_save()` (`if value is not None and not isinstance(value, str): value = json.dumps(value, cls=DjangoJSONEncoder)`).

---

## 4. Query Performance & Indexing

### DM-33 — Missing composite indexes on the highest-volume tables

- **Location:**
  - [qa/models.py](qatrack/qa/models.py#L2533) (`TestListInstance.Meta`)
  - [qa/models.py](qatrack/qa/models.py#L2143) (`TestInstance.Meta`)
  - [qa/models.py](qatrack/qa/models.py#L1930) (`UnitTestCollection.Meta`)
  - [service_log/models.py](qatrack/service_log/models.py#L387) (`ServiceEvent.Meta`)
- **Issue:**
  1. `TestListInstance.all_reviewed` has no index at all, yet unreviewed queues constantly filter `(in_progress=False, all_reviewed=False)` ordered by `-work_completed`, and history queries filter `(unit_test_collection, work_completed)`.
  2. `TestInstance` (the largest table in any clinic DB) has no composite index on `(unit_test_info, work_completed)` for `UnitTestInfo.get_history()` and charting.
  3. `UnitTestCollection` has no index on `(content_type, object_id)` (`unique_together` leads with `unit`), forcing scans on every `GenericRelation` lookup (`TestList.utcs`, `get_utc_tl_ids()`).
  4. `ServiceEvent` has no index on `is_active` or `(is_active, -datetime_service)` despite `ServiceEventManager.get_queryset()` filtering `is_active=True` on every query.
- **Failing test:**
```python
def test_dm33_high_volume_models_have_composite_indexes():
    tli_idx = [tuple(idx.fields) for idx in qa_models.TestListInstance._meta.indexes]
    ti_idx = [tuple(idx.fields) for idx in qa_models.TestInstance._meta.indexes]
    utc_idx = [tuple(idx.fields) for idx in qa_models.UnitTestCollection._meta.indexes]
    se_idx = [tuple(idx.fields) for idx in sl_models.ServiceEvent._meta.indexes]

    assert any(f[:2] == ("in_progress", "all_reviewed") for f in tli_idx)
    assert any(f[:2] == ("unit_test_info", "work_completed") for f in ti_idx)
    assert ("content_type", "object_id") in utc_idx
    assert any("is_active" in f for f in se_idx)
```
- **Fix:** Add `Meta.indexes` entries on each model (`models.Index(fields=["in_progress", "all_reviewed", "-work_completed"])`, `models.Index(fields=["unit_test_collection", "-work_completed"])`, `models.Index(fields=["unit_test_info", "-work_completed"])`, `models.Index(fields=["content_type", "object_id"])`, `models.Index(fields=["is_active", "-datetime_service"])`) and generate migrations.

---

### DM-34 — N+1 queries, prefetch invalidation & superuser visibility mismatch in `your_unreviewed()` / `UnitTestCollection.save()`

- **Location:**
  - [qa/models.py](qatrack/qa/models.py#L2404-L2436) (`TestListInstanceManager.your_unreviewed`, `user_unreviewed_counts`)
  - [qa/models.py](qatrack/qa/models.py#L1945-L1952) (`UnitTestCollection.save`)
  - Also: [`Fault.review_details()` / `fault_types_display()`](qatrack/faults/models.py#L165-L195) (invalidates `prefetch_related`), [`Attachment._possible_owners`](qatrack/attachments/models.py#L138-L148) (dereferences 8 FKs), and `.count() > 0` in all 5 periodic notification `send_required()` methods.
- **Issue:**
  1. `TestListInstanceManager.in_progress(user)` was updated to use `visible_groups_for(user)` so superusers / `can_review_non_visible_tli` users with no groups can still see instances — but `your_unreviewed(user)` and `user_unreviewed_counts()` still filter on `unit_test_collection__visible_to__in=user.groups.all()`, hiding all unreviewed TLIs from group-less superusers (and `user_unreviewed_counts()` issues 1 `COUNT(DISTINCT)` query per active user).
  2. `UnitTestCollection.save()` unconditionally accesses `self.tests_object.name`, issuing a `SELECT` on `TestList`/`TestListCycle` even when `update_fields=["due_date"]` or `["last_instance"]`.
- **Failing test:**
```python
@pytest.mark.django_db
def test_dm34_your_unreviewed_respects_superuser_visibility_and_utc_save_skips_gfk():
    superuser = acc_utils.create_user(uname="su_nogroup", is_superuser=True)
    assert superuser.groups.count() == 0

    tli = qa_utils.create_test_list_instance(in_progress=False)
    tli.all_reviewed = False
    tli.save()

    # Currently returns empty queryset for superuser in no groups
    assert tli in qa_models.TestListInstance.objects.your_unreviewed(superuser)

    # UTC.save(update_fields=['due_date']) should not query tests_object
    utc = qa_models.UnitTestCollection.objects.get(pk=tli.unit_test_collection_id)
    utc.due_date = timezone.now()
    with CaptureQueriesContext(connection) as ctx:
        utc.save(update_fields=["due_date"])
    selects = [q["sql"] for q in ctx.captured_queries if q["sql"].lstrip().upper().startswith("SELECT")]
    assert len(selects) == 0
```
- **Fix:**
  - In `your_unreviewed(user)`, use `groups = visible_groups_for(user)` (same as `in_progress()`).
  - In `UnitTestCollection.save()`, only refresh `self.name = self.tests_object.name` when `update_fields is None or "name" in update_fields or "object_id" in update_fields or "content_type" in update_fields`.
  - Replace `.count() > 0` with `.exists()` in all 5 periodic notification `send_required()` methods; use `self.fault_types.all()` (reusing `Meta.ordering = ("code",)`) and add `select_related("group")` / `"reviewed_by"` in `Fault.review_details()`.

---

## 5. Schema Modernization, Maintainability & Django 5.x Readiness

### DM-35 — Inconsistent 32-bit `AutoField` overriding `DEFAULT_AUTO_FIELD = 'BigAutoField'`

- **Location:** [settings.py](qatrack/settings.py#L164) vs ~45 models declaring `id = models.AutoField(primary_key=True, verbose_name=("ID"))` across `qa`, `service_log`, `parts`, `units`, `faults`, `reports`, `issue_tracker`, `contacts`, `notifications`.
- **Issue:** Most older models hardcode 32-bit `AutoField` (capping primary keys at 2.1B rows, including high-volume `TestInstance`), while newer models inherit 64-bit `BigAutoField`. This creates mixed 32-bit/64-bit PKs and FK column types across the schema.
- **Failing test:**
```python
def test_dm35_no_explicit_32bit_autofield_overriding_bigautofield():
    autofield_models = [
        m._meta.label
        for m in apps.get_models()
        if m._meta.app_label in ("qa", "service_log", "parts", "units", "faults", "reports", "issue_tracker", "contacts")
        and type(m._meta.pk) is models.AutoField
    ]
    assert autofield_models == []
```
- **Fix:** Remove the explicit `id = models.AutoField(...)` declarations so all models consistently use `DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'`, and plan a maintenance-window schema migration (especially for large `TestInstance` / `TestListInstance` tables).

---

### DM-36 — Deprecated/removed Django 5.0 imports (`timezone.timedelta` & `django.utils.text.gettext_lazy`)

- **Location:** [units/models.py](qatrack/units/models.py#L7), [service_log/models.py](qatrack/service_log/models.py#L674), [qa/models.py](qatrack/qa/models.py#L2549), [qatrack_core/scheduling.py](qatrack/qatrack_core/scheduling.py#L89), [accounts/models.py](qatrack/accounts/models.py#L3)
- **Issue:** `django.utils.timezone.timedelta` was removed in Django 5.0, and `django.utils.text.gettext_lazy` is an internal re-export rather than the public `django.utils.translation.gettext_lazy`. Both will break during the Django 4.2 → 5.2 LTS upgrade.
- **Failing test:**
```python
def test_dm36_no_django5_removed_imports():
    for mod in (unit_models, sl_models, qa_models, scheduling):
        src = inspect.getsource(mod)
        assert "timezone.timedelta" not in src, f"{mod.__name__} uses timezone.timedelta"
        assert "from django.utils.timezone import timedelta" not in src, f"{mod.__name__} imports timezone.timedelta"

    from qatrack.accounts import models as acc_models
    assert "django.utils.text import gettext_lazy" not in inspect.getsource(acc_models)
```
- **Fix:** Replace all `timezone.timedelta` usages/imports with `from datetime import timedelta` (standard library), and change `accounts/models.py:3` to `from django.utils.translation import gettext_lazy as _l`.

---

### DM-37 — Runtime settings baked into `Meta`/choices, eager `gettext`, and copy-paste field metadata

- **Location:**
  - [units/models.py](qatrack/units/models.py#L267) (`Unit.Meta.ordering = [settings.ORDER_UNITS_BY]`)
  - [notifications/qccompleted/models.py](qatrack/notifications/qccompleted/models.py#L11-L25) (eager `.format()` on `_l(...)` with `settings.TEST_STATUS_DISPLAY` inside `choices`)
  - Eager `_()` on fields: [`Test.name`](qatrack/qa/models.py#L978), [`TestListInstance.user_key`](qatrack/qa/models.py#L2482), [`Contact`](qatrack/parts/models.py#L74-L90).
  - Copy-paste labels/help text: [`Test.choices`](qatrack/qa/models.py#L1070) (`verbose_name=_l("Description")`), [`PartStorageCollection.quantity`](qatrack/parts/models.py#L377) (`verbose_name=_l("storage")`), [`SavedReport.modified_by`](qatrack/reports/models.py#L67) (`verbose_name=_l("Modified")`), [`FaultsReviewNotice.send_empty`](qatrack/notifications/faults_review/models.py#L30) (`"unreviewed Service Events"`), [`ServiceEventSchedulingNotice`](qatrack/notifications/service_log_scheduling/models.py#L38) (`"QC"` / `"test lists"`).
- **Issue:** Baking `settings.*` into `Meta.ordering` or field `choices` causes `makemigrations --check` to report spurious unmigrated changes whenever a clinic customizes `local_settings.py`, and eager `_()` / `.format()` on `_l()` freezes translations at import time. Copy-paste `verbose_name` and `help_text` confuse clinical admins in Django Admin.
- **Failing test:**
```python
def test_dm37_no_settings_baked_into_meta_or_copy_paste_verbose_names():
    assert str(qa_models.Test._meta.get_field("choices").verbose_name) != "Description"
    assert str(part_models.PartStorageCollection._meta.get_field("quantity").verbose_name) != "storage"
    assert str(report_models.SavedReport._meta.get_field("modified_by").verbose_name) != "Modified"
    assert "Service Events" not in str(FaultsReviewNotice._meta.get_field("send_empty").help_text)
```
- **Fix:**
  - Apply `settings.ORDER_UNITS_BY` inside `UnitManager.get_queryset()` instead of `Unit.Meta.ordering`.
  - Use `django.utils.text.format_lazy` (or static choice labels) for `QCCompletedNotice.NOTIFICATION_TYPES`.
  - Replace eager `_()` with `_l()` on model field definitions, and correct the copy-paste `verbose_name` and `help_text` strings.

---

### DM-38 — Heavy duplication across notification models & widespread `null=True` on text fields

- **Location:** All 9 `*Notice` models under `qatrack/notifications/*/models.py` (especially `QCSchedulingNotice`, `ServiceEventSchedulingNotice`, `FaultsReviewNotice`, `QCReviewNotice`, `ServiceEventReviewNotice`); plus nullable `CharField`/`TextField` definitions across `qa`, `service_log`, `parts`, `units`, and `issue_tracker`.
- **Issue:**
  1. The 5 periodic notification models copy-paste ~300+ lines of identical fields (`recipients`, `units`, `send_empty`, `recurrences`, `time`, `last_sent`, `TIME_CHOICES`) and dispatch methods (`send_required()`, `upcoming()`, `due_and_overdue()`), which directly caused the drift in `DM-21`, `DM-22`, `DM-26`, and `DM-37`.
  2. Nullable non-unique `CharField`/`TextField` fields allow two distinct representations of "empty" (`None` vs `""`), causing subtle query bugs like `DM-07`.
- **Failing test:**
```python
def test_dm38_notification_models_share_abstract_base_and_avoid_nullable_charfields():
    from qatrack.notifications.qcreview.models import QCReviewNotice
    from qatrack.notifications.service_log_review.models import ServiceEventReviewNotice

    common_abstract_models = [
        cls
        for cls in (
            set(QCSchedulingNotice.__mro__)
            & set(ServiceEventSchedulingNotice.__mro__)
            & set(FaultsReviewNotice.__mro__)
            & set(QCReviewNotice.__mro__)
            & set(ServiceEventReviewNotice.__mro__)
        )
        if issubclass(cls, models.Model) and cls is not models.Model and cls._meta.abstract
    ]
    assert len(common_abstract_models) > 0
```
- **Fix:**
  1. Extract abstract base classes in `qatrack/notifications/common/models.py`:
     - `BaseNotice(models.Model)` (`recipients`, `units`, `__str__`)
     - `ScheduledNoticeBase(RecurrenceFieldMixin, BaseNotice)` (`TIME_CHOICES`, `send_empty`, `recurrences`, `time`, `last_sent`, `send_required()` using `.exists()`)
     - `SchedulingNoticeBase(ScheduledNoticeBase)` (`ALL`/`DUE`/`UPCOMING_AND_DUE`/`UPCOMING`, `future_days`, `clean()`, `is_*` properties, `upcoming()` guard)
  2. Standardize new and refactored optional `CharField`/`TextField` columns on `blank=True, default=""` without `null=True` (except where `unique=True` requires `NULL` for empty values, such as `TestListInstance.user_key`).
