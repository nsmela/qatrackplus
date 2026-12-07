"""History for the pages that change many references and tolerances at once.

Copy References & Tolerances and the Set References & Tolerances list action both
record their changes through the helper the single-test page uses: one history
entry per test that really changed, none for a test already on the new values, and
no new Reference row when the value typed is the one already set.
"""

from unittest import mock

from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse

from qatrack.accounts.tests.utils import create_user
from qatrack.qa import admin as qa_admin
from qatrack.qa import models
from qatrack.qa.forms.admin import CopyReferencesAndTolerancesForm
from qatrack.qa.tests import utils as qa_utils
from qatrack.qa.views import admin as admin_views


def messages_of(resp):
    return [str(m) for m in resp.wsgi_request._messages]


def legacy_yes():
    """A Yes stored with the numerical type, as older versions did, set by someone else.

    Migration 0063 gives most of these the Boolean type; one it skips (a row a
    non-Boolean test also uses, say) is saved over exactly like any other.
    """
    return qa_utils.create_reference(value=1, ref_type=models.NUMERICAL, created_by=create_user(uname='olduser'))


def assert_kept(testcase, uti, legacy):
    """``uti`` still has ``legacy``: same row, type, and who set it and when."""
    uti.refresh_from_db()
    testcase.assertEqual(uti.reference_id, legacy.pk)
    kept = models.Reference.objects.get(pk=legacy.pk)
    testcase.assertEqual(kept.type, models.NUMERICAL)
    testcase.assertEqual(kept.value, 1)
    testcase.assertEqual((kept.created_by.username, kept.modified_by.username), ('olduser', 'olduser'))
    testcase.assertEqual((kept.created, kept.modified), (legacy.created, legacy.modified))
    testcase.assertFalse(models.UnitTestInfoChange.objects.filter(unit_test_info=uti).exists())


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
        real = qa_admin.record_unit_test_info_change
        calls = []

        def fail_second(*args, **kwargs):
            calls.append(1)
            if len(calls) == 2:
                raise RuntimeError('boom')
            return real(*args, **kwargs)

        with mock.patch.object(qa_admin, 'record_unit_test_info_change', fail_second):
            with self.assertLogs('qatrack', level='ERROR') as logs:
                resp = self.copy()
        self.assertEqual(resp.status_code, 200)
        self.assertIn('Traceback', logs.output[0])
        self.assertIn('nothing was changed', resp.content.decode())
        self.assertEqual(len(calls), 2)
        self.assertFalse(models.UnitTestInfoChange.objects.exists())
        self.dest_output.refresh_from_db()
        self.dest_sym.refresh_from_db()
        self.assertIsNone(self.dest_output.reference)
        self.assertEqual(self.dest_sym.tolerance, self.tol_a)

    def test_save_returns_changed_and_matching(self):
        form = CopyReferencesAndTolerancesForm(self.data)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.save(self.user), (2, 1, 0))
        self.assertEqual(form.save(self.user), (0, 3, 0))

    def test_messages_give_the_real_numbers(self):
        self.assertIn(
            'Copied the references and tolerances to 2 tests on Linac 2. '
            '1 test already had the same reference and tolerance and was left as it was.',
            messages_of(self.copy()),
        )
        self.assertIn(
            'Nothing was changed: every test on Linac 2 already had the same reference and tolerance.',
            messages_of(self.copy()),
        )

    def test_user_without_change_permission_copies_nothing(self):
        viewer = create_user(uname='viewer', pwd='pwd', is_staff=True, is_superuser=False)
        viewer.user_permissions.add(Permission.objects.get(codename='view_unittestinfo'))
        self.client.logout()
        self.client.login(username='viewer', password='pwd')
        self.assertEqual(self.copy().status_code, 403)
        self.assertFalse(models.UnitTestInfoChange.objects.exists())
        self.dest_output.refresh_from_db()
        self.assertIsNone(self.dest_output.reference)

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

    def test_counts_changed_and_matching_in_the_message(self):
        resp = self.post(tolerance=self.new_tol.pk, reference='')
        self.assertIn(
            'Set the reference and tolerance for 1 test. 1 test already had these values and was left as it was.',
            messages_of(resp),
        )
        resp = self.post(tolerance=self.new_tol.pk, reference='')
        self.assertIn('Nothing was changed: every selected test already had these values.', messages_of(resp))

    def test_boolean_legacy_reference_is_kept_without_history(self):
        """Yes over an older Yes stored with the numerical type is the same value: nothing changes."""
        legacy = legacy_yes()
        door = qa_utils.create_unit_test_info(
            unit=self.unit,
            test=qa_utils.create_test(name='Door', test_type=models.BOOLEAN),
            ref=legacy,
        )
        # it has no tolerance, so "No tolerance" plus Yes changes no value at all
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
        assert_kept(self, door, legacy)
        self.assertIn('Nothing was changed: every selected test already had these values.', messages_of(resp))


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

    def test_boolean_legacy_reference_is_kept_without_history(self):
        legacy = legacy_yes()
        door = qa_utils.create_unit_test_info(
            test=qa_utils.create_test(name='Door', test_type=models.BOOLEAN),
            ref=legacy,
        )
        url = reverse('admin:qa_unittestinfo_change', args=[door.pk])
        resp = self.client.post(
            url,
            {'unit': door.unit_id, 'test': door.test_id, 'active': 'on', 'reference_value': '1', 'tolerance': ''},
        )
        self.assertEqual(resp.status_code, 302)
        assert_kept(self, door, legacy)
        # the page's "Set by" still names whoever set it, not whoever pressed Save
        form = self.client.get(url).context['adminform'].form
        self.assertEqual(str(form.fields['reference_set_by'].initial), 'olduser')


class TestBuilderDialogBoolean(TestCase):
    """The builder's Reference and Tolerance dialog on a Boolean test, which posts the shown Yes/No back."""

    def setUp(self):
        create_user(is_superuser=True, uname='user', pwd='pwd')
        self.client.login(username='user', password='pwd')
        self.test = qa_utils.create_test(name='Door', test_type=models.BOOLEAN)

    def post(self, uti, **data):
        resp = self.client.post(reverse('admin:qa_testlist_machine_ref_tol', args=[uti.pk]), data)
        self.assertEqual(resp.status_code, 200)
        uti.refresh_from_db()

    def test_same_value_keeps_the_reference(self):
        ref = qa_utils.create_reference(value=1, ref_type=models.BOOLEAN)
        uti = qa_utils.create_unit_test_info(test=self.test, ref=ref)
        refs_before = models.Reference.objects.count()
        self.post(uti, reference_value='1', tolerance='')
        self.assertEqual(uti.reference_id, ref.pk)
        self.assertEqual(models.Reference.objects.count(), refs_before)
        self.assertFalse(models.UnitTestInfoChange.objects.exists())

    def test_legacy_reference_is_kept_without_history(self):
        legacy = legacy_yes()
        uti = qa_utils.create_unit_test_info(test=self.test, ref=legacy)
        self.post(uti, reference_value='1', tolerance='')
        assert_kept(self, uti, legacy)

    def test_changed_value_is_recorded(self):
        uti = qa_utils.create_unit_test_info(
            test=self.test,
            ref=qa_utils.create_reference(value=1, ref_type=models.NUMERICAL),
        )
        self.post(uti, reference_value='0', tolerance='')
        self.assertEqual(uti.reference.value, 0)
        self.assertTrue(models.UnitTestInfoChange.objects.get(unit_test_info=uti).reference_changed)


class TestCopyCases(TestCase):
    """Copy References & Tolerances for each kind of source: what's copied and what's recorded."""

    def setUp(self):
        self.user = create_user(is_superuser=True, uname='user', pwd='pwd')
        self.u1 = qa_utils.create_unit(name='Linac 1')
        self.u2 = qa_utils.create_unit(name='Linac 2')
        self.tol = qa_utils.create_tolerance(act_low=-3, tol_low=-2, tol_high=2, act_high=3)

    def assign(self, collection, unit):
        qa_utils.create_unit_test_collection(unit=unit, test_collection=collection)

    def set(self, unit, test, ref=None, tol=None):
        uti, _ = models.UnitTestInfo.objects.get_or_create(unit=unit, test=test)
        uti.reference = ref
        uti.tolerance = tol
        uti.save()
        return uti

    def copy(self, collection, content_type='testlist'):
        form = CopyReferencesAndTolerancesForm(
            {
                'content_type': content_type,
                'source_testlist': collection.pk,
                'source_unit': self.u1.pk,
                'dest_unit': self.u2.pk,
            }
        )
        self.assertTrue(form.is_valid(), form.errors)
        return form.save(self.user)

    def one_test_list(self, test):
        tl = qa_utils.create_test_list(name='Weekly')
        qa_utils.create_test_list_membership(test_list=tl, test=test)
        self.assign(tl, self.u1)
        self.assign(tl, self.u2)
        return tl

    def test_source_with_neither_clears_the_destination(self):
        test = qa_utils.create_test(name='Output')
        tl = self.one_test_list(test)
        self.set(self.u1, test)
        old_ref = qa_utils.create_reference(value=3)
        dest = self.set(self.u2, test, old_ref, self.tol)
        self.assertEqual(self.copy(tl), (1, 0, 0))
        dest.refresh_from_db()
        self.assertIsNone(dest.reference)
        self.assertIsNone(dest.tolerance)
        change = models.UnitTestInfoChange.objects.get(unit_test_info=dest)
        self.assertEqual((change.reference, change.tolerance), (old_ref, self.tol))
        self.assertTrue(change.reference_changed and change.tolerance_changed)

    def test_reference_only_source(self):
        test = qa_utils.create_test(name='Output')
        tl = self.one_test_list(test)
        src = self.set(self.u1, test, qa_utils.create_reference(value=7))
        dest = self.set(self.u2, test)
        self.assertEqual(self.copy(tl), (1, 0, 0))
        dest.refresh_from_db()
        self.assertEqual(dest.reference, src.reference)
        self.assertIsNone(dest.tolerance)
        change = models.UnitTestInfoChange.objects.get(unit_test_info=dest)
        self.assertTrue(change.reference_changed)
        self.assertFalse(change.tolerance_changed)

    def test_tolerance_only_source(self):
        test = qa_utils.create_test(name='Output')
        tl = self.one_test_list(test)
        self.set(self.u1, test, tol=self.tol)
        dest = self.set(self.u2, test)
        self.assertEqual(self.copy(tl), (1, 0, 0))
        dest.refresh_from_db()
        self.assertIsNone(dest.reference)
        self.assertEqual(dest.tolerance, self.tol)
        change = models.UnitTestInfoChange.objects.get(unit_test_info=dest)
        self.assertFalse(change.reference_changed)
        self.assertTrue(change.tolerance_changed)

    def test_cycle_source_copies_every_list(self):
        t1, t2 = qa_utils.create_test(name='Output'), qa_utils.create_test(name='Energy')
        tl1, tl2 = qa_utils.create_test_list(name='Day 1'), qa_utils.create_test_list(name='Day 2')
        qa_utils.create_test_list_membership(test_list=tl1, test=t1)
        qa_utils.create_test_list_membership(test_list=tl2, test=t2)
        cycle = qa_utils.create_cycle(test_lists=[tl1, tl2], name='Monthly')
        self.assign(cycle, self.u1)
        self.assign(cycle, self.u2)
        for test in (t1, t2):
            self.set(self.u1, test, qa_utils.create_reference(value=5), self.tol)
        self.assertEqual(self.copy(cycle, 'testlistcycle'), (2, 0, 0))
        for test in (t1, t2):
            dest = models.UnitTestInfo.objects.get(unit=self.u2, test=test)
            self.assertEqual(dest.tolerance, self.tol)
            change = models.UnitTestInfoChange.objects.get(unit_test_info=dest)
            self.assertEqual(change.comment, 'Copied from Linac 1 (Monthly)')

    def test_sublist_tests_are_copied(self):
        parent_test, child_test = qa_utils.create_test(name='Output'), qa_utils.create_test(name='Energy')
        parent = qa_utils.create_test_list(name='Parent')
        child = qa_utils.create_test_list(name='Child')
        qa_utils.create_test_list_membership(test_list=parent, test=parent_test)
        qa_utils.create_test_list_membership(test_list=child, test=child_test)
        qa_utils.create_sublist(parent_test_list=parent, child_test_list=child)
        self.assign(parent, self.u1)
        self.assign(parent, self.u2)
        self.set(self.u1, child_test, qa_utils.create_reference(value=8), self.tol)
        self.assertEqual(self.copy(parent), (1, 1, 0))
        dest = models.UnitTestInfo.objects.get(unit=self.u2, test=child_test)
        self.assertEqual(dest.reference.value, 8)
        self.assertEqual(models.UnitTestInfoChange.objects.get().unit_test_info, dest)

    def test_boolean_and_string_tests(self):
        door = qa_utils.create_test(name='Door', test_type=models.BOOLEAN)
        choice = qa_utils.create_test(name='Choice', test_type=models.MULTIPLE_CHOICE, choices='a,b,c')
        tl = qa_utils.create_test_list(name='Checks')
        for test in (door, choice):
            qa_utils.create_test_list_membership(test_list=tl, test=test)
        self.assign(tl, self.u1)
        self.assign(tl, self.u2)
        mc_tol = qa_utils.create_tolerance(tol_type=models.MULTIPLE_CHOICE, mc_pass_choices='a,b', mc_tol_choices='c')
        yes = qa_utils.create_reference(value=1, ref_type=models.BOOLEAN)
        self.set(self.u1, door, yes)
        self.set(self.u1, choice, tol=mc_tol)
        self.assertEqual(self.copy(tl), (2, 0, 0))
        dest_door = models.UnitTestInfo.objects.get(unit=self.u2, test=door)
        dest_choice = models.UnitTestInfo.objects.get(unit=self.u2, test=choice)
        self.assertEqual(dest_door.reference, yes)
        self.assertEqual(dest_choice.tolerance, mc_tol)
        self.assertIsNone(dest_choice.reference)
        self.assertEqual(models.UnitTestInfoChange.objects.count(), 2)

    def test_destination_only_test_is_left_alone(self):
        test = qa_utils.create_test(name='Output')
        tl = self.one_test_list(test)
        self.set(self.u1, test, qa_utils.create_reference(value=7), self.tol)
        other = qa_utils.create_test(name='Only on Linac 2')
        other_ref = qa_utils.create_reference(value=99)
        other_dest = self.set(self.u2, other, other_ref)
        self.copy(tl)
        other_dest.refresh_from_db()
        self.assertEqual(other_dest.reference, other_ref)
        self.assertIsNone(other_dest.tolerance)
        self.assertFalse(models.UnitTestInfoChange.objects.filter(unit_test_info=other_dest).exists())

    def test_legacy_boolean_destination_keeps_its_own_reference(self):
        door = qa_utils.create_test(name='Door', test_type=models.BOOLEAN)
        tl = self.one_test_list(door)
        yes = qa_utils.create_reference(value=1, ref_type=models.BOOLEAN)
        self.set(self.u1, door, yes)
        legacy = legacy_yes()
        dest = self.set(self.u2, door, legacy)
        # the same Yes: counted as matching, the destination's row kept, no history
        self.assertEqual(self.copy(tl), (0, 1, 0))
        assert_kept(self, dest, legacy)
        self.assertFalse(models.UnitTestInfoChange.objects.exists())

    def test_a_change_without_a_history_entry_copies_nothing(self):
        """If the history helper ever stopped recording a change the plan made, nothing is copied."""
        test = qa_utils.create_test(name='Output')
        tl = self.one_test_list(test)
        self.set(self.u1, test, qa_utils.create_reference(value=7), self.tol)
        dest = self.set(self.u2, test)
        with mock.patch.object(qa_admin, 'record_unit_test_info_change', return_value=None):
            with self.assertRaises(RuntimeError):
                self.copy(tl)
        dest.refresh_from_db()
        self.assertIsNone(dest.reference)
        self.assertIsNone(dest.tolerance)

    def test_boolean_destination_keeps_its_reference_over_a_legacy_source(self):
        door = qa_utils.create_test(name='Door', test_type=models.BOOLEAN)
        tl = self.one_test_list(door)
        self.set(self.u1, door, qa_utils.create_reference(value=1, ref_type=models.NUMERICAL))
        yes = qa_utils.create_reference(value=1, ref_type=models.BOOLEAN)
        dest = self.set(self.u2, door, yes)
        self.assertEqual(self.copy(tl), (0, 1, 0))
        dest.refresh_from_db()
        self.assertEqual(dest.reference, yes)
