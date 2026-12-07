"""Tests for qa migration 0063, which gives older Yes/No references the Boolean type.

The data is built with today's models: 0063 changes no schema, so the tables at
0062/0063 are the ones these models write. The migration's function is run with
the historical models of 0063, exactly as ``migrate`` runs it.
"""

import datetime
import importlib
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
        assert run_migration() == {'converted': 0, 'shared': 0, 'not_zero_or_one': 0}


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
