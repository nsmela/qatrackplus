"""Tests for qa migration 0063, which gives older Yes/No references the Boolean type.

The data is built with today's models: 0063 changes no schema, so the tables at
0062/0063 are the ones these models write. The migration's function is run with
the historical models of 0063, exactly as ``migrate`` runs it.
"""

import datetime
import importlib
import random
from types import SimpleNamespace

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.loader import MigrationLoader
from django.test import TestCase, TransactionTestCase

from qatrack.accounts.tests.utils import create_user
from qatrack.qa import models
from qatrack.qa.tests import utils

MIGRATION = ('qa', '0063_fix_legacy_boolean_references')
PREVIOUS = ('qa', '0062_alter_test_choices_alter_tolerance_mc_pass_choices_and_more')

migration_module = importlib.import_module('qatrack.qa.migrations.%s' % MIGRATION[1])

WHEN_CREATED = datetime.datetime(2015, 3, 1, 9, 30, tzinfo=datetime.UTC)
WHEN_MODIFIED = datetime.datetime(2016, 4, 2, 10, 45, tzinfo=datetime.UTC)


def historical_apps():
    return MigrationLoader(connection, ignore_no_migrations=True).project_state(MIGRATION).apps


def run_migration(batch_size=migration_module.BATCH_SIZE, log=None):
    # The function only asks the schema editor for its connection. SQLite will not
    # open a real one inside the transaction TestCase wraps each test in; the
    # TransactionTestCase below runs it through ``migrate`` with a real one.
    editor = SimpleNamespace(connection=connection)
    return migration_module.convert_legacy_boolean_references(
        historical_apps(),
        editor,
        log=log,
        batch_size=batch_size,
    )


class LegacyReferenceData:
    """Every kind of row the migration has to tell apart."""

    def build(self):
        self.creator = create_user(uname='creator')
        self.modifier = create_user(uname='modifier')
        self.bool_test = utils.create_test(name='interlock', test_type=models.BOOLEAN)
        self.other_bool_test = utils.create_test(name='door', test_type=models.BOOLEAN)
        self.num_test = utils.create_test(name='output', test_type=models.SIMPLE)
        self.unit_a = utils.create_unit()
        self.unit_b = utils.create_unit()

        # on a Boolean test, with results judged against it
        self.with_results = self.legacy(1)
        uti = utils.create_unit_test_info(unit=self.unit_a, test=self.bool_test, ref=self.with_results)
        self.result(uti, self.with_results)
        self.result(uti, self.with_results)

        # shared by two units' Boolean tests, as Copy References & Tolerances does
        self.shared_boolean = self.legacy(0)
        utils.create_unit_test_info(unit=self.unit_b, test=self.bool_test, ref=self.shared_boolean)
        utils.create_unit_test_info(unit=self.unit_a, test=self.other_bool_test, ref=self.shared_boolean)

        # only results point at it now: the test's current reference has moved on
        self.only_results = self.legacy(1)
        self.result(utils.create_unit_test_info(unit=self.unit_b, test=self.other_bool_test), self.only_results)

        # used by a Boolean test and a non-Boolean test
        self.mixed = self.legacy(1)
        utils.create_unit_test_info(unit=self.unit_a, test=self.num_test, ref=self.mixed)
        bool_uti_c = utils.create_unit_test_info(test=self.bool_test, ref=self.mixed)

        # on a Boolean test, but a non-Boolean test's history still names it
        self.in_other_history = self.legacy(0)
        utils.create_unit_test_info(test=self.other_bool_test, ref=self.in_other_history)
        num_uti = utils.create_unit_test_info(unit=self.unit_b, test=self.num_test)
        models.UnitTestInfoChange.objects.create(
            unit_test_info=num_uti,
            reference=self.in_other_history,
            reference_changed=True,
            tolerance=None,
            tolerance_changed=False,
            changed_by=self.creator,
            comment='',
        )

        # 0/1 numerical, but only ever results of a non-Boolean test
        self.non_boolean_results = self.legacy(1)
        self.result(num_uti, self.non_boolean_results)

        # on a Boolean test, but not a Yes/No value
        self.two = self.legacy(2)
        self.result(bool_uti_c, self.two)

        # already Boolean
        self.already = self.legacy(1, ref_type=models.BOOLEAN)
        utils.create_unit_test_info(test=self.bool_test, ref=self.already)

        # nothing points at it
        self.unused = self.legacy(1)

        self.expected = {'converted': 3, 'shared': 2, 'not_zero_or_one': 1}
        self.converted = [self.with_results, self.shared_boolean, self.only_results]
        self.untouched = [
            self.mixed,
            self.in_other_history,
            self.non_boolean_results,
            self.two,
            self.already,
            self.unused,
        ]

    def legacy(self, value, ref_type=models.NUMERICAL):
        """A reference set and changed by people some time ago."""
        ref = utils.create_reference(name=str(value), ref_type=ref_type, value=value, created_by=self.creator)
        models.Reference.objects.filter(pk=ref.pk).update(
            created=WHEN_CREATED,
            modified=WHEN_MODIFIED,
            modified_by=self.modifier,
        )
        return ref

    def result(self, uti, ref):
        ti = utils.create_test_instance(unit_test_info=uti, value=1, created_by=self.creator)
        models.TestInstance.objects.filter(pk=ti.pk).update(reference=ref)
        return ti

    def snapshot(self, refs):
        return {r.pk: r for r in models.Reference.objects.filter(pk__in=[ref.pk for ref in refs])}

    def assert_audit_fields_unchanged(self, refs):
        for ref in self.snapshot(refs).values():
            assert (ref.created, ref.created_by_id) == (WHEN_CREATED, self.creator.pk), ref
            assert (ref.modified, ref.modified_by_id) == (WHEN_MODIFIED, self.modifier.pk), ref


class TestConvertLegacyBooleanReferences(LegacyReferenceData, TestCase):
    def setUp(self):
        self.build()

    def test_converts_only_references_used_by_boolean_tests_alone(self):
        assert run_migration() == self.expected
        after = self.snapshot(self.converted + self.untouched)
        for ref in self.converted:
            assert after[ref.pk].type == models.BOOLEAN, ref.name
            assert after[ref.pk].value == ref.value
        for ref in self.untouched:
            assert after[ref.pk].type == ref.type, ref.name
            assert after[ref.pk].value == ref.value

    def test_who_set_it_and_when_are_unchanged(self):
        run_migration()
        self.assert_audit_fields_unchanged(self.converted + self.untouched)

    def test_results_keep_pointing_at_the_same_row(self):
        before = dict(models.TestInstance.objects.values_list('pk', 'reference_id'))
        run_migration()
        assert dict(models.TestInstance.objects.values_list('pk', 'reference_id')) == before
        converted = models.Reference.objects.get(pk=self.with_results.pk)
        assert converted.value_display() == 'Yes'

    def test_shared_row_is_converted_once_in_place(self):
        references = models.Reference.objects.count()
        run_migration()
        assert models.Reference.objects.count() == references
        assert set(
            models.UnitTestInfo.objects.filter(reference=self.shared_boolean).values_list('reference__type', flat=True)
        ) == {models.BOOLEAN}

    def test_small_batches_give_the_same_result(self):
        assert run_migration(batch_size=1) == self.expected
        assert set(models.Reference.objects.filter(type=models.BOOLEAN).values_list('pk', flat=True)) == {
            r.pk for r in self.converted + [self.already]
        }

    def test_running_twice_changes_nothing_more(self):
        run_migration()
        before = {r.pk: (r.type, r.modified) for r in models.Reference.objects.all()}
        assert run_migration() == {'converted': 0, 'shared': 2, 'not_zero_or_one': 1}
        assert {r.pk: (r.type, r.modified) for r in models.Reference.objects.all()} == before

    def test_prints_a_summary(self):
        lines = []
        run_migration(log=lines.append)
        assert len(lines) == 1
        assert '3 converted' in lines[0]
        assert '2 left as they were because a non-Boolean test also uses them' in lines[0]
        assert '1 on Boolean tests left as they were because their value is not 0 or 1' in lines[0]


class TestConvertLegacyBooleanReferencesEmpty(TestCase):
    def test_empty_database(self):
        models.TestInstance.objects.all().delete()
        models.UnitTestInfoChange.objects.all().delete()
        models.UnitTestInfo.objects.all().delete()
        models.Reference.objects.all().delete()
        lines = []
        assert run_migration(log=lines.append) == {'converted': 0, 'shared': 0, 'not_zero_or_one': 0}
        # nothing to report, so nothing is printed (a fresh install migrates quietly)
        assert lines == []


def brute_force_rule():
    """The conversion rule, written out naively in Python: the pks that should be converted.

    A row is converted when it is not Boolean-typed, its value is exactly 0 or 1, a
    UnitTestInfo or TestInstance points at it, and every UnitTestInfo, TestInstance
    and UnitTestInfoChange that points at it belongs to a Boolean test.
    """
    out = set()
    for ref in models.Reference.objects.all():
        if ref.type == models.BOOLEAN or not (ref.value == 0 or ref.value == 1):
            continue
        utis = list(models.UnitTestInfo.objects.filter(reference=ref).select_related('test'))
        tis = list(models.TestInstance.objects.filter(reference=ref).select_related('unit_test_info__test'))
        changes = list(models.UnitTestInfoChange.objects.filter(reference=ref).select_related('unit_test_info__test'))
        if not utis and not tis:
            continue
        types = (
            [u.test.type for u in utis]
            + [t.unit_test_info.test.type for t in tis]
            + [c.unit_test_info.test.type for c in changes]
        )
        if all(t == models.BOOLEAN for t in types):
            out.add(ref.pk)
    return out


def boolean_pks():
    return set(models.Reference.objects.filter(type=models.BOOLEAN).values_list('pk', flat=True))


class TestConvertLegacyBooleanReferencesEdgeCases(TestCase):
    """Adversarial cases, each checked against the brute-force rule as well as by hand."""

    def setUp(self):
        self.user = create_user(uname='probe')
        self.status = utils.create_status()
        self.tli = utils.create_test_list_instance()

    def ref(self, value, ref_type=models.NUMERICAL):
        return utils.create_reference(name='r', ref_type=ref_type, value=value, created_by=self.user)

    def result(self, uti, ref):
        ti = utils.create_test_instance(
            test_list_instance=self.tli, unit_test_info=uti, value=1, created_by=self.user, status=self.status
        )
        models.TestInstance.objects.filter(pk=ti.pk).update(reference=ref)
        return ti

    def history(self, uti, ref):
        return models.UnitTestInfoChange.objects.create(
            unit_test_info=uti,
            reference=ref,
            reference_changed=True,
            tolerance=None,
            tolerance_changed=False,
            changed_by=self.user,
            comment='',
        )

    def test_every_test_type_as_current_reference_result_or_history(self):
        """Only a Boolean test's current reference or result is converted; history alone is not."""
        expect = set()
        unit = utils.create_unit()
        for i, (test_type, _) in enumerate(models.TEST_TYPE_CHOICES):
            uti = utils.create_unit_test_info(
                unit=unit, test=utils.create_test(name='t %s' % test_type, test_type=test_type)
            )
            for kind in ('current', 'result', 'history'):
                ref = self.ref(i % 2)
                if kind == 'current':
                    models.UnitTestInfo.objects.filter(pk=uti.pk).update(reference=ref)
                elif kind == 'result':
                    self.result(uti, ref)
                else:
                    self.history(uti, ref)
                if test_type == models.BOOLEAN and kind != 'history':
                    expect.add(ref.pk)
        assert brute_force_rule() == expect
        counts = run_migration()
        assert boolean_pks() == expect
        assert counts['converted'] == len(expect)

    def test_only_exact_zero_or_one_is_converted(self):
        uti = utils.create_unit_test_info(test=utils.create_test(name='b', test_type=models.BOOLEAN))
        converted = (0, 1, 0.0, 1.0, -0.0)
        left = (1.0000001, 0.9999999999999999, 1e-300, 2, -1, 0.5, float('inf'))
        pks = {}
        for value in converted + left:
            ref = self.ref(value)
            self.result(uti, ref)
            pks[repr(value)] = ref.pk
        counts = run_migration()
        types = {k: models.Reference.objects.get(pk=pk).type for k, pk in pks.items()}
        for value in converted:
            assert types[repr(value)] == models.BOOLEAN, value
        for value in left:
            assert types[repr(value)] == models.NUMERICAL, value
        assert counts == {'converted': len(converted), 'shared': 0, 'not_zero_or_one': len(left)}
        # every converted row is a valid Boolean reference
        for ref in models.Reference.objects.filter(type=models.BOOLEAN):
            ref.clean_fields()

    def test_inactive_and_shared_combinations(self):
        boolean = utils.create_test(name='b', test_type=models.BOOLEAN)
        numerical = utils.create_test(name='n', test_type=models.SIMPLE)
        inactive_unit = utils.create_unit(active=False)
        # an inactive unit's inactive assignment still counts as a Boolean use
        on_inactive = self.ref(1)
        utils.create_unit_test_info(unit=inactive_unit, test=boolean, ref=on_inactive, active=False)
        bool_uti = utils.create_unit_test_info(unit=utils.create_unit(), test=boolean)
        num_uti = utils.create_unit_test_info(unit=inactive_unit, test=numerical)
        # Boolean result + numerical history
        result_and_num_history = self.ref(1)
        self.result(bool_uti, result_and_num_history)
        self.history(num_uti, result_and_num_history)
        # Boolean current reference + numerical result
        current_and_num_result = self.ref(0)
        models.UnitTestInfo.objects.filter(pk=bool_uti.pk).update(reference=current_and_num_result)
        self.result(num_uti, current_and_num_result)
        # Boolean result + another Boolean test's history
        result_and_bool_history = self.ref(0)
        other_bool_uti = utils.create_unit_test_info(
            unit=inactive_unit, test=utils.create_test(name='b2', test_type=models.BOOLEAN)
        )
        self.result(bool_uti, result_and_bool_history)
        self.history(other_bool_uti, result_and_bool_history)
        # only a Boolean test's history names it: left alone, and not counted
        history_only = self.ref(1)
        self.history(other_bool_uti, history_only)

        expect = {on_inactive.pk, result_and_bool_history.pk}
        assert brute_force_rule() == expect
        assert run_migration() == {'converted': 2, 'shared': 2, 'not_zero_or_one': 0}
        assert boolean_pks() == expect

    def test_random_data_matches_the_brute_force_rule(self):
        rnd = random.Random(1234)
        all_types = [t for t, _ in models.TEST_TYPE_CHOICES]
        unit_a, unit_b = utils.create_unit(), utils.create_unit()
        tests = [
            utils.create_test(name='t%d' % i, test_type=rnd.choice(all_types + [models.BOOLEAN] * 8)) for i in range(14)
        ]
        utis = [utils.create_unit_test_info(unit=u, test=t) for t in tests for u in (unit_a, unit_b)]
        refs = [
            self.ref(
                rnd.choice([0, 1, 0, 1, 1.0, 2, 0.5, -0.0]),
                rnd.choice([models.NUMERICAL] * 4 + [models.BOOLEAN]),
            )
            for _ in range(120)
        ]
        for ref in refs:
            if ref.type == models.BOOLEAN and ref.value not in (0, 1):
                models.Reference.objects.filter(pk=ref.pk).update(value=1)
        for uti in utis:
            if rnd.random() < 0.7:
                models.UnitTestInfo.objects.filter(pk=uti.pk).update(reference=rnd.choice(refs))
        for _ in range(150):
            self.result(rnd.choice(utis), rnd.choice(refs))
        for _ in range(40):
            self.history(rnd.choice(utis), rnd.choice(refs))

        before = dict(models.Reference.objects.values_list('pk', 'type'))
        expect = brute_force_rule()
        assert expect, 'the random data should have something to convert'
        counts = run_migration(batch_size=7)
        after = dict(models.Reference.objects.values_list('pk', 'type'))
        assert {pk for pk in before if before[pk] != after[pk]} == expect
        assert counts['converted'] == len(expect)
        assert run_migration()['converted'] == 0


class TestMigration0063MigratesBothWays(LegacyReferenceData, TransactionTestCase):
    """Run 0063 through ``migrate`` itself: back to 0062 (a no-op) and forward again.

    A TransactionTestCase, because SQLite will not open a schema editor inside the
    transaction a TestCase wraps each test in.
    """

    def test_reverse_is_a_no_op_and_forward_converts(self):
        self.build()
        executor = MigrationExecutor(connection)
        executor.migrate([PREVIOUS])
        # reversing leaves the data alone
        after_reverse = self.snapshot(self.converted + self.untouched)
        assert all(after_reverse[r.pk].type == r.type for r in self.converted + self.untouched)

        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())
        after = self.snapshot(self.converted + self.untouched)
        assert all(after[r.pk].type == models.BOOLEAN for r in self.converted)
        assert all(after[r.pk].type == r.type for r in self.untouched)
        self.assert_audit_fields_unchanged(self.converted + self.untouched)

        # and back again: the conversion stays
        executor.loader.build_graph()
        executor.migrate([PREVIOUS])
        assert all(r.type == models.BOOLEAN for r in self.snapshot(self.converted).values())
        executor.loader.build_graph()
        executor.migrate(executor.loader.graph.leaf_nodes())
