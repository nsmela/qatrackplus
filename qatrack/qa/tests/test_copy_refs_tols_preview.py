"""Copy References & Tolerances: the preview lists exactly what the copy does.

Every test runs on both designs of the page (the card page, and the classic one
chosen by settings.QC_ADMIN_CLASSIC).
"""

from unittest import mock

from bs4 import BeautifulSoup
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from qatrack.accounts.tests.utils import create_user
from qatrack.qa import admin as qa_admin
from qatrack.qa import models
from qatrack.qa.forms.admin import COPY_CHANGE, COPY_MATCH, COPY_NO_SOURCE, CopyReferencesAndTolerancesForm
from qatrack.qa.tests import utils as qa_utils


def messages_of(resp):
    return [str(m) for m in resp.wsgi_request._messages]


class CopyPreviewTests:
    """The checks, for either design (see the two classes at the bottom)."""

    classic = False

    def setUp(self):
        self.user = create_user(is_superuser=True, uname='user', pwd='pwd')
        self.client.login(username='user', password='pwd')
        self.url = reverse('admin:qa_copy_refs_and_tols')
        self.u1 = qa_utils.create_unit(name='Linac 1')
        self.u2 = qa_utils.create_unit(name='Linac 2')
        self.tol_a = qa_utils.create_tolerance(act_low=-3, tol_low=-2, tol_high=2, act_high=3)
        self.tol_b = qa_utils.create_tolerance(act_low=-5, tol_low=-4, tol_high=4, act_high=5)
        self.tl = qa_utils.create_test_list(name='Daily')
        self.tests = {}
        for name in ('Output', 'Flatness', 'Symmetry', 'Energy'):
            self.tests[name] = qa_utils.create_test(name=name)
            qa_utils.create_test_list_membership(test_list=self.tl, test=self.tests[name])
        # assigning the list creates every test's UnitTestInfo on both units
        qa_utils.create_unit_test_collection(unit=self.u1, test_collection=self.tl)
        qa_utils.create_unit_test_collection(unit=self.u2, test_collection=self.tl)

        # Output changes; Flatness already matches
        self.set(self.u1, 'Output', 42, self.tol_a)
        self.dest_output = self.set(self.u2, 'Output', None, None)
        self.set(self.u1, 'Flatness', 5, self.tol_a)
        self.dest_flat = self.set(self.u2, 'Flatness', 5, self.tol_a)
        # Symmetry has no settings on the source unit at all: its row is gone
        self.dest_sym = self.set(self.u2, 'Symmetry', 9, self.tol_b)
        models.UnitTestInfo.objects.filter(unit=self.u1, test=self.tests['Symmetry']).delete()
        # and the mirror case: Energy is set on the source but isn't on the destination
        self.set(self.u1, 'Energy', 6, self.tol_b)
        models.UnitTestInfo.objects.filter(unit=self.u2, test=self.tests['Energy']).delete()

        self.data = {
            'content_type': 'testlist',
            'source_testlist': self.tl.pk,
            'source_unit': self.u1.pk,
            'dest_unit': self.u2.pk,
        }

    def set(self, unit, name, value, tol):
        uti = models.UnitTestInfo.objects.get(unit=unit, test=self.tests[name])
        uti.reference = qa_utils.create_reference(value=value) if value is not None else None
        uti.tolerance = tol
        uti.save()
        return uti

    def template(self):
        if self.classic:
            return 'admin/qa/classic/unittestinfo/copy_refs_tols.html'
        return 'admin/qa/unittestinfo/copy_refs_and_tols.html'

    def preview(self, **extra):
        resp = self.client.post(self.url, dict(self.data, stage='1', **extra))
        self.assertEqual(resp.status_code, 200)
        self.assertTemplateUsed(resp, self.template())
        return resp

    def rows(self, resp):
        soup = BeautifulSoup(resp.content.decode(), 'html.parser')
        table = soup.find('table', id='copy-preview' if self.classic else 'qcr-copy-preview')
        self.assertIsNotNone(table)
        return {
            tr.find('td').get_text(strip=True): [td.get_text(' ', strip=True) for td in tr.find_all('td')[1:]]
            for tr in table.find('tbody').find_all('tr')
        }

    def confirm_data(self, resp):
        """What the confirmation's Confirm / Copy button posts, as the page drew it."""
        soup = BeautifulSoup(resp.content.decode(), 'html.parser')
        button = soup.find('button', attrs={'name': 'stage', 'value': '2'})
        self.assertIsNotNone(button)
        form = button.find_parent('form')
        data = {}
        for field in form.find_all(['input', 'select', 'textarea']):
            name = field.get('name')
            if not name or field.get('type') in ('submit', 'button'):
                continue
            if field.name == 'select':
                selected = field.find('option', selected=True)
                data[name] = selected.get('value') if selected else ''
            else:
                data[name] = field.get('value', '')
        data[button['name']] = button['value']
        return data

    def test_preview_lists_a_test_the_source_has_no_settings_for(self):
        rows = self.rows(self.preview())
        self.assertEqual(set(rows), {'Output', 'Flatness', 'Symmetry'})
        self.assertEqual(rows['Output'][-1], 'Will change')
        self.assertEqual(rows['Flatness'][-1], 'Already the same')
        self.assertIn('No settings on Linac 1', rows['Symmetry'])
        self.assertEqual(rows['Symmetry'][-1], 'Left as it is')

    def test_preview_notes_tests_that_are_not_on_the_destination(self):
        html = self.preview().content.decode()
        self.assertIn("1 test in this list isn't on Linac 2, so nothing is copied to it.", html)
        self.assertIn('(Energy)', html)

    def test_confirm_copies_the_others_and_leaves_it_alone(self):
        sym_ref = self.dest_sym.reference_id
        resp = self.client.post(self.url, self.confirm_data(self.preview()))
        self.assertEqual(resp.status_code, 302)
        self.dest_output.refresh_from_db()
        self.assertEqual(self.dest_output.reference.value, 42)
        self.assertEqual(self.dest_output.tolerance, self.tol_a)
        self.dest_sym.refresh_from_db()
        self.assertEqual((self.dest_sym.reference_id, self.dest_sym.tolerance), (sym_ref, self.tol_b))
        self.assertFalse(models.UnitTestInfoChange.objects.filter(unit_test_info=self.dest_sym).exists())
        self.assertFalse(models.UnitTestInfoChange.objects.filter(unit_test_info=self.dest_flat).exists())
        self.assertFalse(models.UnitTestInfo.objects.filter(unit=self.u2, test=self.tests['Energy']).exists())
        self.assertEqual(models.UnitTestInfoChange.objects.count(), 1)
        self.assertIn(
            'Copied the reference and tolerance to 1 test on Linac 2. '
            '1 test already had the same reference and tolerance and was left as it was. '
            '1 test has no settings on Linac 1 to copy, so it was left as it was.',
            messages_of(resp),
        )

    def test_preview_and_save_agree(self):
        form = CopyReferencesAndTolerancesForm(self.data)
        self.assertTrue(form.is_valid(), form.errors)
        rows, missing_dest = form.plan()
        statuses = {row.test.name: row.status for row in rows}
        self.assertEqual(statuses, {'Output': COPY_CHANGE, 'Flatness': COPY_MATCH, 'Symmetry': COPY_NO_SOURCE})
        self.assertEqual([t.name for t in missing_dest], ['Energy'])
        self.assertEqual(form.save(self.user), (1, 1, 1))
        self.assertEqual(
            {row.test.name: row.status for row in form.plan()[0]},
            {'Output': COPY_MATCH, 'Flatness': COPY_MATCH, 'Symmetry': COPY_NO_SOURCE},
        )

    def test_legacy_yes_no_destination_is_already_the_same(self):
        """An older Yes stored with the numerical type matches the source's Boolean Yes.

        The preview says so, and the copy keeps the destination's own Reference row
        (and who set it and when) with no history entry: a test only changes when
        the history says so, and every change gets exactly one entry.
        """
        door = qa_utils.create_test(name='Door', test_type=models.BOOLEAN)
        qa_utils.create_test_list_membership(test_list=self.tl, test=door)
        src = models.UnitTestInfo.objects.get(unit=self.u1, test=door)
        src.reference = qa_utils.create_reference(value=1, ref_type=models.BOOLEAN)
        src.save()
        dest = models.UnitTestInfo.objects.get(unit=self.u2, test=door)
        legacy = qa_utils.create_reference(value=1, ref_type=models.NUMERICAL)
        dest.reference = legacy
        dest.save()

        rows = self.rows(self.preview())
        self.assertEqual(rows['Door'][-1], 'Already the same')
        form = CopyReferencesAndTolerancesForm(self.data)
        self.assertTrue(form.is_valid(), form.errors)
        will_change = {row.dest.pk for row in form.plan()[0] if row.status == COPY_CHANGE}
        resp = self.client.post(self.url, self.confirm_data(self.preview()))
        self.assertEqual(resp.status_code, 302)
        dest.refresh_from_db()
        self.assertEqual(dest.reference_id, legacy.pk)
        self.assertEqual(models.Reference.objects.get(pk=legacy.pk).type, models.NUMERICAL)
        self.assertFalse(models.UnitTestInfoChange.objects.filter(unit_test_info=dest).exists())
        # each test the preview said would change has exactly one entry, and no other test has one
        self.assertEqual(
            sorted(models.UnitTestInfoChange.objects.values_list('unit_test_info', flat=True)), sorted(will_change),
        )

    # -- the confirmation can't change the selection that was previewed

    def assert_nothing_copied(self):
        self.assertFalse(models.UnitTestInfoChange.objects.exists())
        self.dest_output.refresh_from_db()
        self.assertIsNone(self.dest_output.reference)
        self.assertIsNone(self.dest_output.tolerance)

    def test_confirmation_shows_the_selection_read_only(self):
        soup = BeautifulSoup(self.preview().content.decode(), 'html.parser')
        form = soup.find('button', attrs={'name': 'stage', 'value': '2'}).find_parent('form')
        # nothing to edit (so nothing to change, or to submit with Enter), only hidden fields
        self.assertEqual(form.find_all(['select', 'textarea']), [])
        self.assertEqual({i.get('type') for i in form.find_all('input')}, {'hidden'})
        self.assertIsNotNone(form.find('button', attrs={'name': 'stage', 'value': '0'}))

    def test_change_selection_goes_back_without_copying(self):
        data = dict(self.confirm_data(self.preview()), stage='0')
        resp = self.client.post(self.url, data)
        self.assertEqual(resp.status_code, 200)
        soup = BeautifulSoup(resp.content.decode(), 'html.parser')
        # back on the form (stage 1), with the previewed selection still chosen
        for name, value in self.data.items():
            select = soup.find('select', attrs={'name': name})
            self.assertEqual(select.find('option', selected=True)['value'], str(value), name)
        self.assertIsNone(soup.find('button', attrs={'name': 'stage', 'value': '2'}))
        self.assertIsNotNone(soup.find(attrs={'name': 'stage', 'value': '1'}))
        self.assert_nothing_copied()

    def test_cancel_copies_nothing(self):
        resp = self.client.post(self.url, dict(self.confirm_data(self.preview()), cancel='Cancel'))
        self.assertRedirects(resp, reverse('admin:qa_unittestinfo_changelist'), fetch_redirect_response=False)
        self.assert_nothing_copied()

    def test_no_or_a_wrong_confirm_copies_nothing(self):
        data = self.confirm_data(self.preview())
        for confirm in (None, '', 'confirm', 'Yes'):
            with self.subTest(confirm=confirm):
                post = dict(data)
                if confirm is None:
                    del post['confirm']
                else:
                    post['confirm'] = confirm
                resp = self.client.post(self.url, post)
                self.assertEqual(resp.status_code, 200)
                self.assert_nothing_copied()


class CopyEdgeCaseTests:
    """Edge cases, each on its own small test list (from a review's probes)."""

    classic = False

    def setUp(self):
        self.user = create_user(is_superuser=True, uname='user', pwd='pwd')
        self.client.login(username='user', password='pwd')
        self.url = reverse('admin:qa_copy_refs_and_tols')
        self.u1 = qa_utils.create_unit(name='Linac 1')
        self.u2 = qa_utils.create_unit(name='Linac 2')
        self.tol = qa_utils.create_tolerance(act_low=-3, tol_low=-2, tol_high=2, act_high=3)
        self.n = 0

    def build(self, names):
        """A new test list of tests ``names``, assigned to both units."""
        self.n += 1
        tl = qa_utils.create_test_list(name='List %d' % self.n)
        tests = []
        for i, name in enumerate(names):
            test = qa_utils.create_test(name=name)
            qa_utils.create_test_list_membership(test_list=tl, test=test, order=i)
            tests.append(test)
        qa_utils.create_unit_test_collection(unit=self.u1, test_collection=tl)
        qa_utils.create_unit_test_collection(unit=self.u2, test_collection=tl)
        return tl, tests

    def set(self, unit, test, value=None, tol=None):
        uti = models.UnitTestInfo.objects.get(unit=unit, test=test)
        uti.reference = qa_utils.create_reference(value=value) if value is not None else None
        uti.tolerance = tol
        uti.save()
        return uti

    def data(self, collection, content_type='testlist', **extra):
        return dict(
            {
                'content_type': content_type,
                'source_testlist': collection.pk,
                'source_unit': self.u1.pk,
                'dest_unit': self.u2.pk,
            },
            **extra,
        )

    def soup(self, resp):
        return BeautifulSoup(resp.content.decode(), 'html.parser')

    def results(self, resp):
        table = self.soup(resp).find(id='copy-preview' if self.classic else 'qcr-copy-preview')
        return {
            tr.td.get_text(strip=True): tr.find_all('td')[-1].get_text(strip=True) for tr in table.tbody.find_all('tr')
        }

    def confirm_button(self, resp):
        return self.soup(resp).find('button', attrs={'name': 'stage', 'value': '2'})

    def test_nothing_to_copy_offers_no_confirm(self):
        tl, tests = self.build(['A', 'B'])
        models.UnitTestInfo.objects.filter(unit=self.u1).delete()
        dest = self.set(self.u2, tests[0], 9, self.tol)
        resp = self.client.post(self.url, self.data(tl, stage='1'))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(self.results(resp), {'A': 'Left as it is', 'B': 'Left as it is'})
        self.assertIsNone(self.confirm_button(resp))
        self.assertContains(resp, "There's nothing to copy: each test on Linac 2 already has the same")
        # a confirm posted anyway changes nothing
        resp = self.client.post(self.url, self.data(tl, stage='2', confirm='Confirm'))
        self.assertEqual(resp.status_code, 302)
        dest.refresh_from_db()
        self.assertEqual((dest.reference.value, dest.tolerance), (9, self.tol))
        self.assertFalse(models.UnitTestInfoChange.objects.exists())

    def test_all_matching_offers_no_confirm(self):
        tl, tests = self.build(['A'])
        self.set(self.u1, tests[0], 5, self.tol)
        self.set(self.u2, tests[0], 5, self.tol)
        resp = self.client.post(self.url, self.data(tl, stage='1'))
        self.assertEqual(self.results(resp), {'A': 'Already the same'})
        self.assertIsNone(self.confirm_button(resp))
        self.assertContains(resp, "There's nothing to copy")

    def test_something_to_copy_offers_confirm(self):
        tl, tests = self.build(['A', 'B'])
        self.set(self.u1, tests[0], 5, self.tol)
        models.UnitTestInfo.objects.filter(unit=self.u1, test=tests[1]).delete()
        resp = self.client.post(self.url, self.data(tl, stage='1'))
        self.assertEqual(self.results(resp), {'A': 'Will change', 'B': 'Left as it is'})
        self.assertIsNotNone(self.confirm_button(resp))
        self.assertNotContains(resp, "There's nothing to copy")

    def test_matching_and_skipped_message(self):
        tl, tests = self.build(['A', 'B'])
        self.set(self.u1, tests[0], 5, self.tol)
        self.set(self.u2, tests[0], 5, self.tol)
        models.UnitTestInfo.objects.filter(unit=self.u1, test=tests[1]).delete()
        resp = self.client.post(self.url, self.data(tl, stage='2', confirm='Confirm'))
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(
            messages_of(resp),
            [
                'Nothing was changed on Linac 2. '
                '1 test already had the same reference and tolerance and was left as it was. '
                '1 test has no settings on Linac 1 to copy, so it was left as it was.'
            ],
        )
        self.assertFalse(models.UnitTestInfoChange.objects.exists())

    def test_names_are_escaped(self):
        self.u1.name = 'Linac <b>1</b>'
        self.u1.save()
        self.u2.name = 'Linac <i>2</i>'
        self.u2.save()
        tl, tests = self.build(['<script>alert(1)</script>', 'B <img src=x>', 'C'])
        tl.name = 'List <u>x</u>'
        tl.save()
        self.set(self.u1, tests[0], 5, self.tol)
        # the first isn't on the destination (the note), the second has no source settings
        models.UnitTestInfo.objects.filter(unit=self.u2, test=tests[0]).delete()
        models.UnitTestInfo.objects.filter(unit=self.u1, test=tests[1]).delete()
        html = self.client.post(self.url, self.data(tl, stage='1')).content.decode()
        for raw in ('<script>alert(1)</script>', '<img src=x>', '<b>1</b>', '<i>2</i>', '<u>x</u>'):
            self.assertNotIn(raw, html)
        self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;', html)
        self.assertIn('B &lt;img src=x&gt;', html)
        self.assertIn('No settings on Linac &lt;b&gt;1&lt;/b&gt;', html)
        self.assertIn('List &lt;u&gt;x&lt;/u&gt;', html)

    def preview_queries(self, n):
        tl, tests = self.build(['%s-%03d' % (self.n, i) for i in range(n)])
        for i, test in enumerate(tests):
            self.set(self.u1, test, i, self.tol)
            if i % 2:
                self.set(self.u2, test, i + 1, None)
        with CaptureQueriesContext(connection) as ctx:
            resp = self.client.post(self.url, self.data(tl, stage='1'))
        self.assertEqual(resp.status_code, 200)
        return len(ctx)

    def test_preview_queries_do_not_grow_with_the_list(self):
        self.preview_queries(3)  # warm the caches (content types and the like)
        self.assertEqual(self.preview_queries(5), self.preview_queries(60))

    def test_failure_inside_save_rolls_back_and_shows_the_form(self):
        tl, tests = self.build(['A', 'B'])
        self.set(self.u1, tests[0], 5, self.tol)
        self.set(self.u1, tests[1], 6, self.tol)
        real = qa_admin.record_unit_test_info_change
        calls = []

        def disagree_on_second(*args, **kwargs):
            calls.append(1)
            # the history helper disagreeing with the plan makes save() give up
            return None if len(calls) == 2 else real(*args, **kwargs)

        with mock.patch.object(qa_admin, 'record_unit_test_info_change', disagree_on_second):
            with self.assertLogs('qatrack', level='ERROR'):
                resp = self.client.post(self.url, self.data(tl, stage='2', confirm='Confirm'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'nothing was changed')
        self.assertFalse(models.UnitTestInfoChange.objects.exists())
        for test in tests:
            dest = models.UnitTestInfo.objects.get(unit=self.u2, test=test)
            self.assertEqual((dest.reference, dest.tolerance), (None, None))
        self.assertIsNotNone(self.soup(resp).find('select', attrs={'name': 'dest_unit'}))
        self.assertIsNone(self.confirm_button(resp))

    def test_non_confirming_requests_copy_nothing(self):
        tl, tests = self.build(['A'])
        self.set(self.u1, tests[0], 5, self.tol)
        posts = (
            {'stage': '2'},
            {'stage': '2', 'confirm': 'confirm'},
            {'stage': '0', 'confirm': 'Confirm'},
            {'confirm': 'Confirm'},
            {'stage': '2', 'confirm': 'Confirm', 'cancel': '1'},
            {'stage': ' 2', 'confirm': 'Confirm'},
            {'stage': '1', 'confirm': 'Confirm'},
        )
        for extra in posts:
            with self.subTest(**extra):
                resp = self.client.post(self.url, self.data(tl, **extra))
                self.assertIn(resp.status_code, (200, 302))
                self.assertFalse(models.UnitTestInfoChange.objects.exists())
        resp = self.client.get(self.url, self.data(tl, stage='2', confirm='Confirm'))
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(models.UnitTestInfoChange.objects.exists())
        self.assertIsNone(models.UnitTestInfo.objects.get(unit=self.u2, test=tests[0]).reference)

    def test_list_assigned_twice_to_the_source_unit(self):
        tl, tests = self.build(['A'])
        other = qa_utils.create_frequency(name='Other', slug='other')
        qa_utils.create_unit_test_collection(unit=self.u1, test_collection=tl, frequency=other)
        qa_utils.create_unit_test_collection(unit=self.u2, test_collection=tl, frequency=other)
        self.set(self.u1, tests[0], 5, self.tol)
        resp = self.client.post(self.url, self.data(tl, stage='1'))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(self.results(resp), {'A': 'Will change'})
        resp = self.client.post(self.url, self.data(tl, stage='2', confirm='Confirm'))
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(models.UnitTestInfo.objects.get(unit=self.u2, test=tests[0]).reference.value, 5)

    def test_cycle_and_sublist_with_a_test_the_source_has_no_settings_for(self):
        t1, t2, t3 = (qa_utils.create_test(name=n) for n in ('Output', 'Energy', 'Sub'))
        day1, day2 = qa_utils.create_test_list(name='Day 1'), qa_utils.create_test_list(name='Day 2')
        sub = qa_utils.create_test_list(name='Sub list')
        qa_utils.create_test_list_membership(test_list=day1, test=t1)
        qa_utils.create_test_list_membership(test_list=day2, test=t2)
        qa_utils.create_test_list_membership(test_list=sub, test=t3)
        qa_utils.create_sublist(day2, sub)
        cycle = qa_utils.create_cycle(test_lists=[day1, day2], name='Monthly')
        qa_utils.create_unit_test_collection(unit=self.u1, test_collection=cycle)
        qa_utils.create_unit_test_collection(unit=self.u2, test_collection=cycle)
        for test in (t1, t2, t3):
            self.set(self.u1, test, 5, self.tol)
        models.UnitTestInfo.objects.filter(unit=self.u1, test__in=[t2, t3]).delete()
        dest_sub = self.set(self.u2, t3, 7, None)
        resp = self.client.post(self.url, self.data(cycle, 'testlistcycle', stage='1'))
        self.assertEqual(resp.status_code, 200)
        expected = {'Output': 'Will change', 'Energy': 'Left as it is', 'Sub': 'Left as it is'}
        self.assertEqual(self.results(resp), expected)
        resp = self.client.post(self.url, self.data(cycle, 'testlistcycle', stage='2', confirm='Confirm'))
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(models.UnitTestInfo.objects.get(unit=self.u2, test=t1).reference.value, 5)
        dest_sub.refresh_from_db()
        self.assertEqual(dest_sub.reference.value, 7)
        self.assertEqual(models.UnitTestInfoChange.objects.count(), 1)


class TestCopyPreviewCards(CopyPreviewTests, TestCase):
    classic = False


@override_settings(QC_ADMIN_CLASSIC=True)
class TestCopyPreviewClassic(CopyPreviewTests, TestCase):
    classic = True


class TestCopyEdgeCasesCards(CopyEdgeCaseTests, TestCase):
    classic = False


@override_settings(QC_ADMIN_CLASSIC=True)
class TestCopyEdgeCasesClassic(CopyEdgeCaseTests, TestCase):
    classic = True
