"""The QC admin's "this request must change nothing" paths.

For each view that acts on which button or field was posted, this checks that
(a) a GET changes nothing, (b) a POST without the confirming field (or with it
empty or wrong) changes nothing, (c) a cancel / back changes nothing, (d) a user
who may only view gets a 403 (or the read-only page) and nothing changes, and
(e) the confirming POST does act, so none of the others can pass just because
the feature is broken.

"Changes nothing" means every row of every QC table, and the admin log, is the
same afterwards (see snapshot). Every check runs on both designs of the pages
where the view exists in both: the card pages and settings.QC_ADMIN_CLASSIC.

Cancel / back buttons that are plain links (most of them) or close a dialog in
the browser are checked as such: the link exists and goes somewhere that only
reads. What the JavaScript does when they are clicked can't be run here.
"""

import json

from bs4 import BeautifulSoup
from django.apps import apps
from django.contrib.admin.models import LogEntry
from django.contrib.auth.models import Permission
from django.contrib.messages import get_messages
from django.db import transaction
from django.test import TestCase, override_settings
from django.urls import reverse

from qatrack.accounts.tests.utils import create_user
from qatrack.qa import models
from qatrack.qa.tests import utils as qa_utils
from qatrack.qa.tests.test_admin_get_never_writes import qc_fixture
from qatrack.qa.tests.test_qc_admin_builder_row_errors import _form_data

SET_MULTIPLE = 'set_multiple_references_and_tolerances'


def snapshot():
    """Every row of every QC table and of the admin log, to compare before and after a request.

    include_auto_created: the many-to-many tables Django makes for a field (such as
    UnitTestCollection.visible_to and AutoReviewRuleSet.rules) are QC data too.
    """
    tables = {}
    models_ = list(apps.get_app_config('qa').get_models(include_auto_created=True)) + [LogEntry]
    for model in models_:
        tables[model._meta.label] = list(model._default_manager.order_by('pk').values())
    return tables


def soup_of(resp):
    return BeautifulSoup(resp.content.decode(), 'html.parser')


class NegativePathsBase:
    """The fixture and helpers shared by every view's checks."""

    classic = False

    def setUp(self):
        self.user, self.objects, _, _ = qc_fixture()
        self.client.force_login(self.user)
        self.test_list = self.objects[models.TestList]
        self.test = self.objects[models.Test]
        self.uti = self.objects[models.UnitTestInfo]
        self.utc = self.objects[models.UnitTestCollection]
        self.unit = self.uti.unit
        self.tol = self.uti.tolerance
        self.other_tol = qa_utils.create_tolerance(act_low=-9, tol_low=-8, tol_high=8, act_high=9)

    def viewer(self, *codenames, uname='viewer'):
        """Log in as a staff user with only these permissions (view ones, usually)."""
        user = create_user(is_superuser=False, is_staff=True, uname=uname, pwd='pwd')
        user.user_permissions.add(*Permission.objects.filter(codename__in=codenames))
        self.client.force_login(user)
        return user

    def assertUnchanged(self, before, msg=None):
        after = snapshot()
        for label in before:
            self.assertEqual(before[label], after[label], '%s changed%s' % (label, ': %s' % msg if msg else ''))

    def assertChanged(self, before, label):
        self.assertNotEqual(before[label], snapshot()[label], '%s was expected to change' % label)


class SnapshotChecks(NegativePathsBase):
    """snapshot() itself: it sees the many-to-many tables as well as the models' own."""

    def test_many_to_many_rows_are_in_the_snapshot(self):
        before = snapshot()
        self.utc.visible_to.clear()
        self.assertChanged(before, 'qa.UnitTestCollection_visible_to')
        before = snapshot()
        self.objects[models.AutoReviewRuleSet].rules.clear()
        self.assertChanged(before, 'qa.AutoReviewRuleSet_rules')


class SetMultipleChecks(NegativePathsBase):
    """Set References & Tolerances: the Unit Test Info list's action and its confirmation."""

    def url(self):
        return reverse('admin:qa_unittestinfo_changelist')

    def data(self, **extra):
        data = {
            'action': SET_MULTIPLE,
            '_selected_action': [self.uti.pk],
            'post': 'yes',
            'reference': '5',
            'tolerance': str(self.other_tol.pk),
            'comment': 'Annual recalibration',
        }
        data.update(extra)
        return {k: v for k, v in data.items() if v is not None}

    def test_a_get_changes_nothing(self):
        before = snapshot()
        self.client.get(self.url(), self.data())
        self.client.get(self.url())
        self.assertUnchanged(before)

    def test_choosing_the_action_only_shows_the_confirmation(self):
        before = snapshot()
        resp = self.client.post(self.url(), self.data(post=None))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'name="post" value="yes"')
        self.assertUnchanged(before)

    def test_a_missing_empty_or_wrong_confirmation_changes_nothing(self):
        before = snapshot()
        for extra in (
            {'post': None},
            {'post': ''},
            {'post': 'no'},
            {'post': 'YES'},
            {'post': ' yes'},
            # confirmed, but nothing to set
            {'reference': '', 'tolerance': ''},
            # confirmed, but nothing selected
            {'_selected_action': None},
            # confirmed, but no action named
            {'action': None},
            {'action': 'delete_selected'},
        ):
            with self.subTest(**{k: str(v) for k, v in extra.items()}):
                resp = self.client.post(self.url(), self.data(**extra))
                self.assertIn(resp.status_code, (200, 302))
                self.assertUnchanged(before)

    def test_cancel_is_a_link_back_to_the_list(self):
        resp = self.client.post(self.url(), self.data(post=None))
        form = soup_of(resp).find('input', attrs={'name': 'post'}).find_parent('form')
        # nothing in the form submits anything but the confirmation
        buttons = form.find_all(['button', 'input'], attrs={'type': 'submit'})
        self.assertTrue(all(not b.get('name') or b['name'] == 'apply' for b in buttons))
        if not self.classic:
            cancel = soup_of(resp).find(id='qcr-cancel-btn')
            self.assertEqual(cancel.name, 'a')
            self.assertEqual(cancel['href'], self.url())

    def test_a_viewer_changes_nothing(self):
        self.viewer('view_unittestinfo')
        before = snapshot()
        resp = self.client.post(self.url(), self.data())
        self.assertIn(resp.status_code, (200, 302, 403))
        self.assertUnchanged(before)

    def test_the_confirmation_sets_them(self):
        before = snapshot()
        resp = self.client.post(self.url(), self.data())
        self.assertEqual(resp.status_code, 302)
        self.uti.refresh_from_db()
        self.assertEqual(self.uti.reference.value, 5)
        self.assertEqual(self.uti.tolerance, self.other_tol)
        self.assertChanged(before, 'qa.UnitTestInfoChange')


class CopyPermissionChecks(NegativePathsBase):
    """Copy References & Tolerances: (d) only. The rest is test_copy_refs_tols_preview.py."""

    def test_a_viewer_gets_403_and_nothing_is_copied(self):
        other = qa_utils.create_unit(name='Linac 2')
        qa_utils.create_unit_test_collection(unit=other, test_collection=self.test_list)
        url = reverse('admin:qa_copy_refs_and_tols')
        data = {
            'content_type': 'testlist',
            'source_testlist': self.test_list.pk,
            'source_unit': self.unit.pk,
            'dest_unit': other.pk,
        }
        self.viewer('view_unittestinfo', 'view_testlist', 'view_unit')
        before = snapshot()
        self.assertEqual(self.client.get(url).status_code, 403)
        for stage in ({'stage': '1'}, {'stage': '2', 'confirm': 'Confirm'}):
            with self.subTest(**stage):
                self.assertEqual(self.client.post(url, dict(data, **stage)).status_code, 403)
        self.assertUnchanged(before)
        # and the same post copies for a user who may change them (so the 403 isn't a broken form)
        self.client.force_login(self.user)
        resp = self.client.post(url, dict(data, stage='2', confirm='Confirm'))
        self.assertEqual(resp.status_code, 302)
        self.assertChanged(before, 'qa.UnitTestInfoChange')


def browser_post(form):
    """What a browser would post from ``form`` (a BeautifulSoup <form>) as drawn, without the submit button."""
    data = {}
    for el in form.find_all(['input', 'textarea', 'select']):
        name = el.get('name')
        if not name or el.get('type') in ('submit', 'button', 'file') or el.has_attr('disabled'):
            continue
        if el.name == 'textarea':
            data[name] = el.get_text().lstrip('\n')
        elif el.name == 'select':
            if el.has_attr('multiple'):
                data[name] = [o.get('value', '') for o in el.find_all('option', selected=True)]
                continue
            opt = el.find('option', selected=True) or el.find('option')
            if opt is not None:
                data[name] = opt.get('value', '')
        elif el.get('type') in ('checkbox', 'radio'):
            if el.has_attr('checked'):
                data[name] = el.get('value', 'on')
        else:
            data[name] = el.get('value', '')
    return data


class DeleteChecks(NegativePathsBase):
    """Django's delete confirmation for every QC model (the Test List Instance one is QC's own page)."""

    POPUP = '?_popup=1&_to_field=id'

    def setUp(self):
        super().setUp()
        self.deletable = self.unreferenced_objects()

    def unreferenced_objects(self):
        """One object of every QC model that nothing protects, so its delete really happens.

        The shared fixture's tolerance, category, test list, test, unit test info,
        assignment and status are all in use (Django refuses to delete them), so
        each of those gets a fresh one here; the others' fixture objects are free.
        """
        unit = qa_utils.create_unit(name='Spare unit')
        spare_test = qa_utils.create_test(name='Spare test', category=qa_utils.create_category(name='Other', slug='o'))
        utc_list = qa_utils.create_test_list(name='Unassigned soon')
        fresh = {
            models.Tolerance: qa_utils.create_tolerance(act_low=-30, tol_low=-20, tol_high=20, act_high=30),
            models.Category: qa_utils.create_category(name='Unused', slug='unused', description='unused'),
            models.TestList: qa_utils.create_test_list(name='Unused list'),
            models.Test: qa_utils.create_test(name='Unused test'),
            models.UnitTestInfo: qa_utils.create_unit_test_info(unit=unit, test=spare_test),
            models.UnitTestCollection: qa_utils.create_unit_test_collection(unit=unit, test_collection=utc_list),
            models.TestInstanceStatus: qa_utils.create_status(name='Unused', slug='unused', is_default=False),
        }
        return {model: fresh.get(model, obj) for model, obj in self.objects.items()}

    def delete_url(self, model, obj):
        return reverse('admin:qa_%s_delete' % model._meta.model_name, args=[obj.pk])

    def drawn_form(self, url):
        """The confirmation page at ``url`` and what its form posts (the one with post=yes)."""
        page = self.client.get(url)
        self.assertEqual(page.status_code, 200, url)
        self.assertFalse(page.context.get('protected'), url)
        hidden = soup_of(page).find('input', attrs={'name': 'post'})
        self.assertIsNotNone(hidden, url)
        form = hidden.find_parent('form')
        self.assertEqual((form.get('method') or '').lower(), 'post')
        # both designs post to the page itself
        self.assertIn(form.get('action') or '', ('', url))
        return page, browser_post(form)

    def test_a_get_changes_nothing(self):
        before = snapshot()
        for model, obj in self.deletable.items():
            with self.subTest(model=model.__name__):
                resp = self.client.get(self.delete_url(model, obj), {'post': 'yes'})
                self.assertEqual(resp.status_code, 200)
                self.assertFalse(resp.context.get('protected'))
        self.assertUnchanged(before)

    def test_a_post_without_the_confirmation_goes_back_and_changes_nothing(self):
        before = snapshot()
        for model, obj in self.deletable.items():
            url = self.delete_url(model, obj)
            _, drawn = self.drawn_form(url)
            drawn.pop('post')
            for data in ({}, {'post': ''}, {'post': 'no'}, {'post': 'YES'}, {'other': 'field'}, drawn):
                with self.subTest(model=model.__name__, data=data):
                    resp = self.client.post(url, data)
                    # back to the confirmation page, which says why
                    self.assertEqual(resp.status_code, 302)
                    self.assertEqual(resp['Location'], url)
                    page = self.client.get(url)
                    self.assertContains(page, 'Nothing was deleted.')
        self.assertUnchanged(before)

    def test_an_unconfirmed_post_to_a_popup_goes_back_once_and_stays_a_popup(self):
        before = snapshot()
        for model, obj in self.deletable.items():
            url = self.delete_url(model, obj) + self.POPUP
            with self.subTest(model=model.__name__):
                resp = self.client.post(url, {'csrfmiddlewaretoken': 'x', '_popup': '1'}, follow=True)
                self.assertEqual(resp.redirect_chain, [(url, 302)])
                self.assertEqual(resp.status_code, 200)
                self.assertTrue(resp.context['is_popup'])
        self.assertUnchanged(before)

    def test_cancel_is_a_link(self):
        tli = self.objects[models.TestListInstance]
        soup = soup_of(self.client.get(self.delete_url(models.TestListInstance, tli)))
        form = soup.find('input', attrs={'name': 'post'}).find_parent('form')
        self.assertEqual(len(form.find_all(['button', 'input'], attrs={'type': 'submit'})), 1)
        if not self.classic:
            cancel = soup.find(id='qci-delete-back-btn')
            self.assertEqual(cancel.name, 'a')

    def test_a_viewer_gets_403(self):
        codenames = ['view_%s' % model._meta.model_name for model in self.deletable]
        self.viewer(*codenames)
        before = snapshot()
        for model, obj in self.deletable.items():
            with self.subTest(model=model.__name__):
                url = self.delete_url(model, obj)
                self.assertEqual(self.client.get(url).status_code, 403)
                self.assertEqual(self.client.post(url, {'post': 'yes'}).status_code, 403)
        self.assertUnchanged(before)

    def test_the_drawn_confirmation_deletes(self):
        for popup in ('', self.POPUP):
            for model, obj in self.deletable.items():
                with self.subTest(model=model.__name__, popup=bool(popup)):
                    url = self.delete_url(model, obj) + popup
                    with transaction.atomic():
                        _, data = self.drawn_form(url)
                        self.assertEqual(data.get('post'), 'yes')
                        resp = self.client.post(url, data)
                        self.assertIn(resp.status_code, (200, 302))
                        self.assertFalse(model.objects.filter(pk=obj.pk).exists())
                        transaction.set_rollback(True)

    def test_the_shared_fixtures_protected_objects_are_refused(self):
        """The fixture's in-use objects: Django refuses, and the confirmation post deletes nothing."""
        before = snapshot()
        protected = [m for m, obj in self.objects.items() if self.deletable[m] is not obj]
        self.assertEqual(len(protected), 7)
        for model in protected:
            obj = self.objects[model]
            with self.subTest(model=model.__name__):
                resp = self.client.post(self.delete_url(model, obj), {'post': 'yes'})
                self.assertEqual(resp.status_code, 200)
                self.assertTrue(resp.context['protected'])
        self.assertUnchanged(before)


class PackChecks(NegativePathsBase):
    """Import and export test packs."""

    def export(self):
        resp = self.client.post(
            reverse('admin:qa_export_testpack'),
            {
                'name': 'pack',
                'description': '',
                'testlists': str(self.test_list.pk),
                'testlistcycles': '',
                'tests': '',
            },
        )
        self.assertEqual(resp.status_code, 200)
        return resp.content.decode()

    def import_data(self, pack, **extra):
        data = {
            'testpack_data': pack,
            'testlists': json.dumps([list(self.test_list.natural_key())]),
            'testlistcycles': '[]',
            'tests': '[]',
        }
        data.update(extra)
        return {k: v for k, v in data.items() if v is not None}

    def test_export_never_writes(self):
        before = snapshot()
        self.client.get(reverse('admin:qa_export_testpack'), {'name': 'pack', 'testlists': 'all'})
        pack = self.export()
        self.assertIn(self.test_list.name, pack)
        # an export with nothing chosen, or without the page's hidden inputs, is a form error
        for data in (
            {'name': 'pack'},
            {'name': 'pack', 'tests': '', 'testlists': '', 'testlistcycles': ''},
            # ids that aren't whole numbers (the page's script only writes ids or "all")
            {'name': 'pack', 'testlists': 'abc'},
            {'name': 'pack', 'tests': '1,x'},
            {'name': 'pack', 'testlistcycles': '-1'},
            {'name': 'pack', 'testlists': '9' * 5000},
        ):
            with self.subTest(data=data):
                resp = self.client.post(reverse('admin:qa_export_testpack'), data)
                self.assertEqual(resp.status_code, 200)
                self.assertTrue(resp.context['form'].errors)
        self.assertUnchanged(before)

    def test_import_get_changes_nothing(self):
        pack = self.export()
        before = snapshot()
        resp = self.client.get(reverse('admin:qa_import_testpack'), self.import_data(pack))
        self.assertEqual(resp.status_code, 200)
        self.assertUnchanged(before)

    def test_import_without_a_pack_changes_nothing(self):
        before = snapshot()
        for pack in (None, '', '   '):
            with self.subTest(pack=pack):
                resp = self.client.post(reverse('admin:qa_import_testpack'), self.import_data(pack))
                self.assertEqual(resp.status_code, 200)
        self.assertUnchanged(before)

    def test_import_with_nothing_selected_changes_nothing(self):
        pack = self.export()
        before = snapshot()
        blank = {'testlists': '', 'testlistcycles': '', 'tests': ''}
        for extra in (
            {'testlists': '[]'},
            # left blank (the page's script never ran) or missing: nothing chosen, not "all"
            blank,
            {'testlists': None, 'testlistcycles': None, 'tests': None},
            dict(blank, testlists='not json'),
            dict(blank, testlists='5'),
            dict(blank, testlists='{}'),
        ):
            with self.subTest(**{k: str(v) for k, v in extra.items()}):
                resp = self.client.post(reverse('admin:qa_import_testpack'), self.import_data(pack, **extra))
                # back to the import page, warning that nothing was imported
                self.assertEqual(resp.status_code, 302)
                self.assertEqual(resp['Location'], reverse('admin:qa_import_testpack'))
                sent = [(m.level_tag, str(m)) for m in get_messages(resp.wsgi_request)]
                # (messages not yet shown pile up, as no redirect is followed here)
                self.assertTrue(sent)
                for level, text in sent:
                    self.assertEqual(level, 'warning')
                    self.assertIn('Nothing was imported', text)
                self.assertUnchanged(before)

    def test_after_an_import_next_only_goes_to_this_site(self):
        pack = self.export()
        url = reverse('admin:qa_import_testpack')
        data = self.import_data(pack, testlists='[]')
        for next_, expected in (
            ('/admin/qa/testlist/', '/admin/qa/testlist/'),
            ('https://example.com/', url),
            ('//example.com/', url),
            ('javascript:alert(1)', url),
            ('', url),
        ):
            with self.subTest(next=next_):
                resp = self.client.post('%s?next=%s' % (url, next_), data)
                self.assertEqual(resp.status_code, 302)
                self.assertEqual(resp['Location'], expected)

    def test_cancel_is_a_link(self):
        soup = soup_of(self.client.get(reverse('admin:qa_import_testpack')))
        form = soup.find('input', attrs={'name': 'testpack_data'}).find_parent('form')
        submits = form.find_all(['button', 'input'], attrs={'type': 'submit'})
        submits += soup.find_all('button', attrs={'type': 'submit', 'form': form.get('id') or '-'})
        self.assertEqual(len(submits), 1)
        self.assertFalse(submits[0].get('name'))
        if not self.classic:
            self.assertEqual(soup.find(id='qtp-cancel-btn').name, 'a')

    def test_a_viewer_gets_403(self):
        pack = self.export()
        self.viewer('view_testlist', 'view_test', 'view_testlistcycle')
        before = snapshot()
        for name in ('admin:qa_import_testpack', 'admin:qa_export_testpack'):
            with self.subTest(name=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 403)
        resp = self.client.post(reverse('admin:qa_import_testpack'), self.import_data(pack))
        self.assertEqual(resp.status_code, 403)
        self.assertUnchanged(before)

    def test_the_import_imports(self):
        pack = self.export()
        before = snapshot()
        resp = self.client.post(reverse('admin:qa_import_testpack'), self.import_data(pack))
        self.assertEqual(resp.status_code, 302)
        self.assertChanged(before, 'qa.TestList')
        sent = [(m.level_tag, str(m)) for m in get_messages(resp.wsgi_request)]
        self.assertEqual(sent, [('success', 'Test pack imported: 1 of 1 test lists.')])
        self.assertEqual(models.TestList.objects.filter(name__startswith=self.test_list.name).count(), 2)


class SaveAsChecks(NegativePathsBase):
    """The Test List builder's Save As… (cards) and Django's Save as new (classic): both post _saveasnew."""

    def change_url(self):
        return reverse('admin:qa_testlist_change', args=[self.test_list.pk])

    def save_as_data(self, **changes):
        soup = soup_of(self.client.get(self.change_url()))
        data = _form_data(soup)
        data.update({'name': 'Daily copy', 'slug': 'daily-copy', '_saveasnew': '1'})
        if not self.classic:
            data['_saveas_source'] = str(self.test_list.pk)
        data.update(changes)
        return {k: v for k, v in data.items() if v is not None}

    def test_a_get_changes_nothing(self):
        before = snapshot()
        self.client.get(self.change_url(), {'_saveasnew': '1', 'name': 'Copy', 'slug': 'copy'})
        self.client.get(reverse('admin:qa_testlist_slug_available'), {'slug': 'daily-copy'})
        self.assertUnchanged(before)

    def test_a_save_as_that_fails_validation_changes_nothing(self):
        data = self.save_as_data()
        before = snapshot()
        for changes in (
            {'name': ''},
            {'slug': ''},
            {'slug': self.test_list.slug},
            {'slug': 'not a slug!'},
        ):
            with self.subTest(**changes):
                resp = self.client.post(self.change_url(), dict(data, **changes))
                self.assertEqual(resp.status_code, 200, changes)
                self.assertTrue(resp.context['errors'])
        self.assertUnchanged(before)

    def test_the_failed_save_as_page_keeps_saving_a_copy(self):
        if self.classic:
            # Django's own page: the failed Save as new comes back offering "Save as new" again
            resp = self.client.post(self.change_url(), self.save_as_data(name=''))
            self.assertContains(resp, 'name="_saveasnew"')
            self.assertNotContains(resp, 'name="_save"')
            return
        resp = self.client.post(self.change_url(), self.save_as_data(name=''))
        self.assertContains(resp, '<input type="hidden" name="_saveasnew" value="1">', html=True)

    def test_a_save_as_dialogs_cancel_posts_nothing(self):
        if self.classic:
            return  # no dialog: Save as new is a submit button of the page
        soup = soup_of(self.client.get(self.change_url()))
        modal = soup.find(id='tl-saveas-modal')
        self.assertIsNotNone(modal)
        for close in modal.select('[data-saveas-close]'):
            # closing the dialog is a plain button, never a submit
            self.assertNotEqual(close.get('type'), 'submit')
        # the page itself has no _saveasnew until the dialog's submit adds it
        self.assertIsNone(soup.find('input', attrs={'name': '_saveasnew'}))

    def test_a_viewer_or_a_user_who_cannot_add_creates_nothing(self):
        data = self.save_as_data()
        before = snapshot()
        for codenames in (('view_testlist',), ('view_testlist', 'change_testlist')):
            with self.subTest(perms=codenames):
                self.viewer(*codenames, uname='u_%d' % len(codenames))
                resp = self.client.post(self.change_url(), data)
                self.assertEqual(resp.status_code, 403)
        self.assertUnchanged(before)

    def test_save_as_creates_a_copy_and_leaves_the_original(self):
        original = list(models.TestList.objects.filter(pk=self.test_list.pk).values())
        members = list(self.test_list.testlistmembership_set.values_list('test_id', flat=True))
        resp = self.client.post(self.change_url(), self.save_as_data())
        self.assertEqual(resp.status_code, 302)
        copy = models.TestList.objects.get(slug='daily-copy')
        self.assertEqual(list(copy.testlistmembership_set.values_list('test_id', flat=True)), members)
        self.assertEqual(list(models.TestList.objects.filter(pk=self.test_list.pk).values()), original)


class BuilderDialogChecks(NegativePathsBase):
    """The builder's Assign to Machine, Duplicate Test, Reference & Tolerance and New Tolerance dialogs.

    The same endpoints serve both designs (classic mode has no builder, but the
    endpoints are still there), so they're checked in both.
    """

    VIEW_PERMS = ('view_testlist', 'view_test', 'view_unittestinfo', 'view_unittestcollection', 'view_tolerance')

    def dialogs(self):
        """(name, url, GET params, a POST that acts, POSTs that must not act)."""
        group = self.utc.assigned_to
        return [
            (
                'assign machine',
                reverse('admin:qa_testlist_assign_machine'),
                {'test_list': self.test_list.pk},
                {
                    'test_list': self.test_list.pk,
                    'unit': self.unit.pk,
                    'frequency': '',
                    'active': 'on',
                    'assigned_to': group.pk,
                    'visible_to': [group.pk],
                },
                [
                    {'test_list': self.test_list.pk},
                    {'test_list': self.test_list.pk, 'unit': ''},
                    # the assignment that already exists
                    {
                        'test_list': self.test_list.pk,
                        'unit': self.unit.pk,
                        'frequency': self.utc.frequency_id,
                        'assigned_to': group.pk,
                    },
                ],
            ),
            (
                'duplicate test',
                reverse('admin:qa_testlist_duplicate_test'),
                {'test_id': self.test.pk},
                {'source_test_id': self.test.pk, 'new_name': 'Output copy'},
                [
                    {'source_test_id': self.test.pk},
                    {'source_test_id': self.test.pk, 'new_name': '   '},
                    {'source_test_id': self.test.pk, 'new_name': self.test.name},
                    {'new_name': 'Output copy'},
                ],
            ),
            (
                'reference and tolerance',
                reverse('admin:qa_testlist_machine_ref_tol', args=[self.uti.pk]),
                {},
                {'reference_value': '3', 'tolerance': self.other_tol.pk, 'comment': 'New output factor'},
                [
                    # fields missing: read as emptied, they would clear the reference and tolerance
                    {},
                    {'comment': 'Just a note'},
                    {'reference_value': '3'},
                    {'tolerance': self.other_tol.pk},
                    {'reference_value': 'not a number', 'tolerance': self.other_tol.pk},
                    {'reference_value': '3', 'tolerance': '999999'},
                ],
            ),
            (
                'new tolerance',
                reverse('admin:qa_testlist_new_tolerance'),
                {'uti': self.uti.pk},
                {
                    'uti': self.uti.pk,
                    'type': models.ABSOLUTE,
                    'act_low': -7,
                    'tol_low': -6,
                    'tol_high': 6,
                    'act_high': 7,
                },
                [
                    {'uti': self.uti.pk},
                    {'uti': self.uti.pk, 'type': models.ABSOLUTE},
                    # limits out of order
                    {
                        'uti': self.uti.pk,
                        'type': models.ABSOLUTE,
                        'act_low': 7,
                        'tol_low': 6,
                        'tol_high': -6,
                        'act_high': -7,
                    },
                    # the one that already exists
                    {
                        'uti': self.uti.pk,
                        'type': self.tol.type,
                        'act_low': self.tol.act_low,
                        'tol_low': self.tol.tol_low,
                        'tol_high': self.tol.tol_high,
                        'act_high': self.tol.act_high,
                    },
                ],
            ),
        ]

    def test_a_get_renders_the_dialog_and_changes_nothing(self):
        before = snapshot()
        for name, url, params, good, _ in self.dialogs():
            with self.subTest(dialog=name):
                resp = self.client.get(url, params)
                self.assertEqual(resp.status_code, 200)
                self.assertIn('<form', resp.content.decode())
                # the dialog's own fields in the query string don't act either
                self.assertEqual(self.client.get(url, dict(params, **good)).status_code, 200)
        self.assertUnchanged(before)

    def test_a_post_without_what_the_dialog_asks_for_changes_nothing(self):
        before = snapshot()
        for name, url, _, _, bad_posts in self.dialogs():
            for data in bad_posts:
                with self.subTest(dialog=name, data=data):
                    resp = self.client.post(url, data)
                    self.assertIn(resp.status_code, (400, 404, 422))
        self.assertUnchanged(before)

    def test_closing_a_dialog_is_not_a_submit(self):
        for name, url, params, _, _ in self.dialogs():
            with self.subTest(dialog=name):
                soup = soup_of(self.client.get(url, params))
                submits = soup.find_all(['button', 'input'], attrs={'type': 'submit'})
                # one way to act: the dialog's own submit; Cancel / close are type="button"
                self.assertLessEqual(len(submits), 1, [str(s) for s in submits])

    def test_a_viewer_gets_403(self):
        self.viewer(*self.VIEW_PERMS)
        before = snapshot()
        for name, url, params, good, _ in self.dialogs():
            with self.subTest(dialog=name):
                self.assertEqual(self.client.get(url, params).status_code, 403)
                self.assertEqual(self.client.post(url, good).status_code, 403)
        self.assertUnchanged(before)

    def test_the_dialogs_act(self):
        expected = {
            'assign machine': 'qa.UnitTestCollection',
            'duplicate test': 'qa.Test',
            'reference and tolerance': 'qa.UnitTestInfoChange',
            'new tolerance': 'qa.Tolerance',
        }
        for name, url, _, good, _ in self.dialogs():
            with self.subTest(dialog=name):
                before = snapshot()
                resp = self.client.post(url, good)
                self.assertEqual(resp.status_code, 200, resp.content[:300])
                self.assertChanged(before, expected[name])


class RefTolDialogChecks(NegativePathsBase):
    """The Reference & Tolerance dialog posted as drawn: an untouched dialog changes nothing.

    The dialog refuses a post that leaves out the reference or the tolerance, so
    the page itself must always send both, for every test type.
    """

    TYPES = (
        (models.SIMPLE, {}),
        (models.BOOLEAN, {}),
        (models.CONSTANT, {'constant_value': 1}),
        (models.COMPOSITE, {'procedure': 'result = 1'}),
        (models.STRING, {}),
        (models.STRING_COMPOSITE, {'procedure': 'result = "a"'}),
        (models.MULTIPLE_CHOICE, {'choices': 'a,b,c'}),
        (models.UPLOAD, {'procedure': 'result = 1'}),
        (models.DATE, {}),
        (models.DATETIME, {}),
        (models.WRAPAROUND, {'wrap_low': 0, 'wrap_high': 360}),
    )

    def setUp(self):
        super().setUp()
        self.typed = {}
        test_list = qa_utils.create_test_list(name='Every type')
        for order, (test_type, extra) in enumerate(self.TYPES):
            test = qa_utils.create_test(name='type %s' % test_type, test_type=test_type, **extra)
            qa_utils.create_test_list_membership(test_list=test_list, test=test, order=order)
            self.typed[test_type] = test
        qa_utils.create_unit_test_collection(unit=self.unit, test_collection=test_list)

    def typed_uti(self, test_type):
        return models.UnitTestInfo.objects.get(unit=self.unit, test=self.typed[test_type])

    def drawn(self, uti):
        url = reverse('admin:qa_testlist_machine_ref_tol', args=[uti.pk])
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200)
        return url, browser_post(soup_of(resp).find('form', id='tl-reftol-form'))

    def give_values(self, test_type):
        uti = self.typed_uti(test_type)
        if test_type == models.BOOLEAN:
            uti.reference = qa_utils.create_reference(value=1, ref_type=models.BOOLEAN)
        elif test_type not in models.STRING_TYPES:
            uti.reference = qa_utils.create_reference(value=2)
            uti.tolerance = self.tol
        uti.save()
        return uti

    def test_an_untouched_dialog_posts_both_fields_and_changes_nothing(self):
        for test_type, _ in self.TYPES:
            for with_values in (False, True):
                with self.subTest(test_type=test_type, with_values=with_values):
                    uti = self.give_values(test_type) if with_values else self.typed_uti(test_type)
                    url, data = self.drawn(uti)
                    self.assertIn('reference_value', data)
                    self.assertIn('tolerance', data)
                    before = snapshot()
                    resp = self.client.post(url, data)
                    self.assertEqual(resp.status_code, 200, resp.content[:300])
                    self.assertTrue(resp.json()['ok'])
                    self.assertUnchanged(before)

    def test_a_comment_only_save_keeps_both_and_records_the_comment(self):
        uti = self.give_values(models.SIMPLE)
        url, data = self.drawn(uti)
        data['comment'] = 'Just a note'
        resp = self.client.post(url, data)
        self.assertEqual(resp.status_code, 200)
        fresh = self.typed_uti(models.SIMPLE)
        self.assertEqual((fresh.reference_id, fresh.tolerance_id), (uti.reference_id, uti.tolerance_id))
        change = models.UnitTestInfoChange.objects.get(unit_test_info=uti)
        self.assertEqual(change.comment, 'Just a note')
        self.assertFalse(change.reference_changed)
        self.assertFalse(change.tolerance_changed)

    def test_clearing_both_on_purpose_still_works(self):
        uti = self.give_values(models.SIMPLE)
        url, data = self.drawn(uti)
        data.update({'reference_value': '', 'tolerance': ''})
        resp = self.client.post(url, data)
        self.assertEqual(resp.status_code, 200, resp.content[:300])
        fresh = self.typed_uti(models.SIMPLE)
        self.assertEqual((fresh.reference_id, fresh.tolerance_id), (None, None))


class UnitTestInfoPencilChecks(NegativePathsBase):
    """The Unit Test Info list's "set reference & tolerance" pencil (the builder's dialog, above)."""

    def test_the_pencil_opens_the_dialog_without_changing_anything(self):
        before = snapshot()
        resp = self.client.get(reverse('admin:qa_unittestinfo_changelist'))
        pencil_url = reverse('admin:qa_testlist_machine_ref_tol', args=[self.uti.pk])
        if self.classic:
            # classic mode's list has no pencil
            self.assertNotContains(resp, pencil_url)
        else:
            button = soup_of(resp).find('button', attrs={'data-reftol-url': pencil_url})
            self.assertIsNotNone(button)
            self.assertEqual(button['type'], 'button')
        self.assertEqual(self.client.get(pencil_url).status_code, 200)
        self.assertUnchanged(before)

    def test_a_viewer_has_no_pencil_and_gets_403(self):
        self.viewer('view_unittestinfo')
        before = snapshot()
        pencil_url = reverse('admin:qa_testlist_machine_ref_tol', args=[self.uti.pk])
        resp = self.client.get(reverse('admin:qa_unittestinfo_changelist'))
        self.assertNotContains(resp, pencil_url)
        self.assertEqual(self.client.get(pencil_url).status_code, 403)
        self.assertEqual(self.client.post(pencil_url, {'reference_value': '3'}).status_code, 403)
        self.assertUnchanged(before)


class AutoSaveRecoverChecks(NegativePathsBase):
    """An auto save's Recover link opens Perform QC with it loaded; following it changes nothing."""

    def test_following_recover_changes_nothing(self):
        autosave = self.objects[models.AutoSave]
        before = snapshot()
        resp = self.client.get(reverse('admin:qa_autosave_changelist'))
        links = [a['href'] for a in soup_of(resp).find_all('a', href=True) if 'autosave_id=' in a['href']]
        self.assertEqual(len(links), 1)
        recover = links[0]
        self.assertEqual(
            recover, reverse('perform_qa', kwargs={'pk': self.utc.pk}) + '?autosave_id=%d&day=1' % autosave.pk
        )
        self.assertEqual(self.client.get(recover).status_code, 200)
        # what the Perform QC page then fetches to fill itself in
        resp = self.client.get(reverse('autosave_load'), {'autosave_id': autosave.pk})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['data']['tests'], {'output': 1})
        self.assertUnchanged(before)


class ListEditableChecks(NegativePathsBase):
    """list_editable changelists: Assign Test Lists to Units (Active) and Auto Review Rules."""

    def cases(self):
        rule = self.objects[models.AutoReviewRule]
        other_status = qa_utils.create_status(name='Other', slug='other', is_default=False)
        return [
            (
                'qa.UnitTestCollection',
                reverse('admin:qa_unittestcollection_changelist'),
                {'form-0-id': self.utc.pk},  # Active unticked
                'view_unittestcollection',
            ),
            (
                'qa.AutoReviewRule',
                reverse('admin:qa_autoreviewrule_changelist'),
                {'form-0-id': rule.pk, 'form-0-pass_fail': models.TOLERANCE, 'form-0-status': other_status.pk},
                'view_autoreviewrule',
            ),
        ]

    def formset(self, rows):
        return dict(
            {
                'form-TOTAL_FORMS': '1',
                'form-INITIAL_FORMS': '1',
                'form-MIN_NUM_FORMS': '0',
                'form-MAX_NUM_FORMS': '1000',
            },
            **rows,
        )

    def test_a_post_without_save_changes_nothing(self):
        for label, url, rows, _ in self.cases():
            with self.subTest(model=label):
                before = snapshot()
                for extra in ({}, {'index': '0'}, {'action': ''}):
                    data = {k: v for k, v in dict(self.formset(rows), **extra).items() if v is not None}
                    self.assertIn(self.client.post(url, data).status_code, (200, 302))
                    self.client.get(url, dict(data, _save='Save'))
                self.assertUnchanged(before)

    def test_a_viewer_gets_403(self):
        for label, url, rows, perm in self.cases():
            with self.subTest(model=label):
                self.viewer(perm, uname='viewer_%s' % perm)
                before = snapshot()
                self.assertEqual(self.client.post(url, dict(self.formset(rows), _save='Save')).status_code, 403)
                self.assertUnchanged(before)

    def test_save_saves(self):
        for label, url, rows, _ in self.cases():
            with self.subTest(model=label):
                before = snapshot()
                resp = self.client.post(url, dict(self.formset(rows), _save='Save'))
                self.assertEqual(resp.status_code, 302)
                self.assertChanged(before, label)


ALL_CHECKS = (
    SnapshotChecks,
    SetMultipleChecks,
    CopyPermissionChecks,
    DeleteChecks,
    PackChecks,
    SaveAsChecks,
    BuilderDialogChecks,
    RefTolDialogChecks,
    UnitTestInfoPencilChecks,
    AutoSaveRecoverChecks,
    ListEditableChecks,
)


def _make(checks, classic):
    name = 'Test%s%s' % (checks.__name__.replace('Checks', ''), 'Classic' if classic else 'Cards')
    cls = type(name, (checks, TestCase), {'classic': classic, '__module__': __name__})
    return override_settings(QC_ADMIN_CLASSIC=True)(cls) if classic else cls


for _checks in ALL_CHECKS:
    for _classic in (False, True):
        _cls = _make(_checks, _classic)
        globals()[_cls.__name__] = _cls
del _checks, _classic, _cls
