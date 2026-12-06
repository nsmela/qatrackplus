"""History for the pages that change many references and tolerances at once.

Copy References & Tolerances and the Set References & Tolerances list action both
record their changes through the helper the single-test page uses: one history
entry per test that really changed, none for a test already on the new values, and
no new Reference row when the value typed is the one already set.
"""

from unittest import mock

from django.test import TestCase
from django.urls import reverse

from qatrack.accounts.tests.utils import create_user
from qatrack.qa import models
from qatrack.qa.tests import utils as qa_utils
from qatrack.qa.views import admin as admin_views


def history_html(client, uti):
    html = client.get(reverse('admin:qa_unittestinfo_change', args=[uti.pk])).content.decode()
    return html[html.index('id="change-history"') : html.index('</table>', html.index('id="change-history"'))]


class TestCopyHistory(TestCase):
    def setUp(self):
        self.user = create_user(is_superuser=True, uname='user', pwd='pwd')
        self.client.login(username='user', password='pwd')
        self.url = reverse('admin:qa_copy_refs_and_tols')
        self.tl = qa_utils.create_test_list(name='Daily')
        self.u1 = qa_utils.create_unit(name='Linac 1')
        self.u2 = qa_utils.create_unit(name='Linac 2')
        self.tol_a = qa_utils.create_tolerance(act_low=-3, tol_low=-2, tol_high=2, act_high=3)
        self.tol_b = qa_utils.create_tolerance(act_low=-5, tol_low=-4, tol_high=4, act_high=5)
        self.tests = {}
        for name in ('Output', 'Flatness', 'Symmetry'):
            self.tests[name] = qa_utils.create_test(name=name)
            qa_utils.create_test_list_membership(test_list=self.tl, test=self.tests[name])
        qa_utils.create_unit_test_collection(unit=self.u1, test_collection=self.tl)
        qa_utils.create_unit_test_collection(unit=self.u2, test_collection=self.tl)

        def uti(unit, name, value, tol):
            obj, _ = models.UnitTestInfo.objects.get_or_create(unit=unit, test=self.tests[name])
            obj.reference = qa_utils.create_reference(value=value) if value is not None else None
            obj.tolerance = tol
            obj.save()
            return obj

        # Output: nothing set on Linac 2, so both change
        self.src_output = uti(self.u1, 'Output', 42, self.tol_a)
        self.dest_output = uti(self.u2, 'Output', None, None)
        # Flatness: already the same on both, so nothing changes
        uti(self.u1, 'Flatness', 5, self.tol_a)
        self.dest_flat = uti(self.u2, 'Flatness', 5, self.tol_a)
        # Symmetry: same reference value, different tolerance
        uti(self.u1, 'Symmetry', 9, self.tol_b)
        self.dest_sym = uti(self.u2, 'Symmetry', 9, self.tol_a)
        self.flat_ref = self.dest_flat.reference_id
        self.sym_ref = self.dest_sym.reference_id

        self.data = {
            'content_type': 'testlist',
            'source_testlist': self.tl.pk,
            'source_unit': self.u1.pk,
            'dest_unit': self.u2.pk,
            'stage': '2',
            'confirm': 'Confirm',
        }

    def copy(self):
        return self.client.post(self.url, self.data)

    def test_changed_tests_get_one_entry_each(self):
        resp = self.copy()
        self.assertEqual(resp.status_code, 302)

        change = models.UnitTestInfoChange.objects.get(unit_test_info=self.dest_output)
        self.assertIsNone(change.reference)
        self.assertIsNone(change.tolerance)
        self.assertTrue(change.reference_changed)
        self.assertTrue(change.tolerance_changed)
        self.assertEqual(change.changed_by, self.user)
        self.assertEqual(change.comment, 'Copied from Linac 1 (Daily)')
        self.dest_output.refresh_from_db()
        self.assertEqual(self.dest_output.reference, self.src_output.reference)
        self.assertEqual(self.dest_output.tolerance, self.tol_a)

        change = models.UnitTestInfoChange.objects.get(unit_test_info=self.dest_sym)
        self.assertFalse(change.reference_changed)
        self.assertTrue(change.tolerance_changed)
        self.assertEqual(change.tolerance, self.tol_a)
        self.dest_sym.refresh_from_db()
        self.assertEqual(self.dest_sym.tolerance, self.tol_b)

    def test_unchanged_tests_get_no_entry_and_keep_their_reference(self):
        refs_before = models.Reference.objects.count()
        self.copy()
        self.assertFalse(models.UnitTestInfoChange.objects.filter(unit_test_info=self.dest_flat).exists())
        self.dest_flat.refresh_from_db()
        self.dest_sym.refresh_from_db()
        # an equal value keeps the destination's own Reference
        self.assertEqual(self.dest_flat.reference_id, self.flat_ref)
        self.assertEqual(self.dest_sym.reference_id, self.sym_ref)
        self.assertEqual(models.Reference.objects.count(), refs_before)

    def test_copying_again_records_nothing_more(self):
        self.copy()
        count = models.UnitTestInfoChange.objects.count()
        self.assertEqual(count, 2)
        self.copy()
        self.assertEqual(models.UnitTestInfoChange.objects.count(), count)

    def test_history_page_shows_the_copy(self):
        self.copy()
        table = history_html(self.client, self.dest_output)
        self.assertIn('Copied from Linac 1 (Daily)', table)
        self.assertIn(self.user.username, table)
        self.assertIn('uti-history-before', table)
        self.assertIn('42', table)

    def test_failure_part_way_changes_nothing(self):
        from qatrack.qa import admin as qa_admin

        real = qa_admin.record_unit_test_info_change
        calls = []

        def fail_second(*args, **kwargs):
            calls.append(1)
            if len(calls) == 2:
                raise RuntimeError('boom')
            return real(*args, **kwargs)

        with mock.patch.object(qa_admin, 'record_unit_test_info_change', fail_second):
            resp = self.copy()
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(calls), 2)
        self.assertFalse(models.UnitTestInfoChange.objects.exists())
        self.dest_output.refresh_from_db()
        self.dest_sym.refresh_from_db()
        self.assertIsNone(self.dest_output.reference)
        self.assertEqual(self.dest_sym.tolerance, self.tol_a)

    def test_live_view_still_works_without_the_old_form_preview(self):
        self.assertFalse(hasattr(admin_views, 'CopyReferencesAndTolerances'))
        self.assertEqual(self.client.get(self.url).status_code, 200)
        resp = self.client.post(self.url, dict(self.data, stage='1', confirm=''))
        self.assertEqual(resp.status_code, 200)
        self.assertIn('id="qcr-copy-preview"', resp.content.decode())
        self.assertFalse(models.UnitTestInfoChange.objects.exists())


class TestSetMultipleHistory(TestCase):
    ACTION = 'set_multiple_references_and_tolerances'

    def setUp(self):
        self.user = create_user(is_superuser=True, uname='user', pwd='pwd')
        self.client.login(username='user', password='pwd')
        self.url = reverse('admin:qa_unittestinfo_changelist')
        self.unit = qa_utils.create_unit(name='Linac 3')
        self.old_tol = qa_utils.create_tolerance(act_low=-3, tol_low=-2, tol_high=2, act_high=3)
        self.new_tol = qa_utils.create_tolerance(act_low=-5, tol_low=-4, tol_high=4, act_high=5)
        self.a = qa_utils.create_unit_test_info(
            unit=self.unit,
            test=qa_utils.create_test(name='Output A'),
            ref=qa_utils.create_reference(value=10),
            tol=self.old_tol,
        )
        self.b = qa_utils.create_unit_test_info(
            unit=self.unit,
            test=qa_utils.create_test(name='Output B'),
            ref=qa_utils.create_reference(value=20),
            tol=self.new_tol,
        )
        self.a_ref, self.b_ref = self.a.reference, self.b.reference

    def post(self, **data):
        payload = {'action': self.ACTION, '_selected_action': [self.a.pk, self.b.pk], 'post': 'yes'}
        payload.update(data)
        resp = self.client.post(self.url, payload)
        self.assertEqual(resp.status_code, 302)
        self.a.refresh_from_db()
        self.b.refresh_from_db()
        return resp

    def test_only_the_test_whose_tolerance_changed_gets_an_entry(self):
        self.post(tolerance=self.new_tol.pk, reference='', comment='New chamber')
        change = models.UnitTestInfoChange.objects.get(unit_test_info=self.a)
        self.assertEqual(change.tolerance, self.old_tol)
        self.assertTrue(change.tolerance_changed)
        self.assertFalse(change.reference_changed)
        self.assertEqual(change.changed_by, self.user)
        self.assertEqual(change.comment, 'New chamber')
        # B already had that tolerance: no entry, even with a comment
        self.assertFalse(models.UnitTestInfoChange.objects.filter(unit_test_info=self.b).exists())

    def test_same_reference_value_keeps_the_reference_and_records_nothing_for_it(self):
        refs_before = models.Reference.objects.count()
        self.post(tolerance='', reference='10.0', comment='Recheck')
        self.assertEqual(self.a.reference_id, self.a_ref.pk)
        self.assertFalse(models.UnitTestInfoChange.objects.filter(unit_test_info=self.a).exists())
        # B's value really changed: one new Reference and one entry, before 20, after 10
        self.assertEqual(models.Reference.objects.count(), refs_before + 1)
        self.assertEqual(self.b.reference.value, 10)
        change = models.UnitTestInfoChange.objects.get(unit_test_info=self.b)
        self.assertEqual(change.reference, self.b_ref)
        self.assertTrue(change.reference_changed)
        self.assertFalse(change.tolerance_changed)

    def test_history_page_shows_before_and_after(self):
        self.post(tolerance='', reference='10', comment='Recheck')
        table = history_html(self.client, self.b)
        self.assertIn('Recheck', table)
        self.assertIn(self.user.username, table)
        before = table.index('class="uti-history-before">20<')
        after = table.index('class="uti-history-after"', before)
        self.assertIn('10', table[after : table.index('</td>', after)])

    def test_boolean_legacy_reference_is_kept(self):
        """An older Yes stored with the numerical type is the same reference as a new Yes."""
        legacy = qa_utils.create_reference(value=1, ref_type=models.NUMERICAL)
        door = qa_utils.create_unit_test_info(
            unit=self.unit,
            test=qa_utils.create_test(name='Door', test_type=models.BOOLEAN),
            ref=legacy,
        )
        # it has no tolerance, so "No tolerance" plus Yes changes nothing at all
        resp = self.client.post(
            self.url,
            {
                'action': self.ACTION,
                '_selected_action': [door.pk],
                'post': 'yes',
                'tolerance': 'none',
                'reference': '1',
            },
        )
        self.assertEqual(resp.status_code, 302)
        door.refresh_from_db()
        self.assertEqual(door.reference_id, legacy.pk)
        self.assertFalse(models.UnitTestInfoChange.objects.filter(unit_test_info=door).exists())


class TestSingleSameValue(TestCase):
    """The single-test page keeps the Reference when the same value is typed again."""

    def setUp(self):
        self.user = create_user(is_superuser=True, uname='user', pwd='pwd')
        self.client.login(username='user', password='pwd')
        self.tol = qa_utils.create_tolerance()
        self.ref = qa_utils.create_reference(value=100)
        self.uti = qa_utils.create_unit_test_info(ref=self.ref, tol=self.tol)

    def test_same_value_keeps_reference_and_still_records_the_comment(self):
        refs_before = models.Reference.objects.count()
        resp = self.client.post(
            reverse('admin:qa_unittestinfo_change', args=[self.uti.pk]),
            {
                'unit': self.uti.unit_id,
                'test': self.uti.test_id,
                'active': 'on',
                'reference_value': '100',
                'tolerance': self.tol.pk,
                'comment': 'Checked again',
            },
        )
        self.assertEqual(resp.status_code, 302)
        self.uti.refresh_from_db()
        self.assertEqual(self.uti.reference_id, self.ref.pk)
        self.assertEqual(models.Reference.objects.count(), refs_before)
        change = models.UnitTestInfoChange.objects.get(unit_test_info=self.uti)
        self.assertFalse(change.reference_changed)
        self.assertEqual(change.comment, 'Checked again')
