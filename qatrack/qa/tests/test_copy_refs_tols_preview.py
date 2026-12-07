"""Copy References & Tolerances: the preview lists exactly what the copy does.

Every test runs on both designs of the page (the card page, and the classic one
chosen by settings.QC_ADMIN_CLASSIC).
"""

from bs4 import BeautifulSoup
from django.test import TestCase, override_settings
from django.urls import reverse

from qatrack.accounts.tests.utils import create_user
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
        button = soup.find('button', attrs={'name': 'stage', 'value': '2'}) or soup.find(
            'button', attrs={'name': 'confirm', 'value': 'Confirm'}
        )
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
            '1 test already had them and was left as it was. '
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


class TestCopyPreviewCards(CopyPreviewTests, TestCase):
    classic = False


@override_settings(QC_ADMIN_CLASSIC=True)
class TestCopyPreviewClassic(CopyPreviewTests, TestCase):
    classic = True
