"""Classic mode for the QC admin pages (settings.QC_ADMIN_CLASSIC).

With the setting on, every QC admin page (lists, add/change pages, delete
confirmation and the action pages) renders the way it did before the redesign:
Django's own pages or the restored ones under admin/qa/classic/, never the card
templates. The forms behind them are the same as in card mode, so saving goes
through the same validation. With the setting off (the default) nothing changes.

Saves are posted from the page itself (form_data reads every input the way a
browser submits the form), so they exercise the stock widgets classic mode draws.
"""

import json
from unittest import mock

from bs4 import BeautifulSoup
from django.contrib import admin
from django.contrib.auth.models import Group, Permission, User
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ImproperlyConfigured
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify

from qatrack.accounts.tests.utils import create_user
from qatrack.qa import admin as qa_admin
from qatrack.qa import models
from qatrack.qa.tests import utils as qa_utils
from qatrack.qa.utils import qc_admin_classic
from qatrack.qatrack_core.checks import check_qc_admin_classic

# Markup only the card templates draw: the title row and the cards.
CARD_MARKERS = ('tl-header-title', 'tl-card-title', 'qc-card')

# A template under admin/qa/ that classic mode still uses: unchanged since before the
# redesign (the Test List page's inline table).
OLD_QA_TEMPLATES = {'admin/qa/testlistmembership/edit_inline/tabular.html'}
# plain-markup partials both designs of Copy References & Tolerances include (no card markup)
SHARED_WITH_CLASSIC = {'admin/qa/shared/_copy_row_result.html', 'admin/qa/shared/_copy_missing_dest.html'}

QC_MODELS = [
    models.Category,
    models.UnitTestInfo,
    models.TestList,
    models.Test,
    models.UnitTestCollection,
    models.TestListCycle,
    models.Frequency,
    models.TestInstanceStatus,
    models.TestListInstance,
    models.TestInstance,
    models.Tolerance,
    models.AutoReviewRule,
    models.AutoReviewRuleSet,
    models.AutoSave,
]

# Models whose admin has no add page (QATrack+ creates them itself).
NO_ADD = {models.UnitTestInfo, models.TestListInstance, models.TestInstance, models.AutoSave}

# Endpoints of features only the card pages have. They stay registered, but no classic
# page may link to them.
CARD_ONLY_URL_NAMES = [
    'admin:qa_testlist_slug_available',
    'admin:qa_testlist_desc_preview',
    'admin:qa_testlist_search_tests',
    'admin:qa_testlist_search_sublists',
    'admin:qa_testlist_add_test_row',
    'admin:qa_testlist_add_sublist_card',
    'admin:qa_testlist_duplicate_test',
    'admin:qa_testlist_machine_values',
    'admin:qa_testlist_new_tolerance',
    'admin:qa_testlist_assign_machine',
    'admin:qa_test_format_preview',
    'admin:qa_unittestcollection_search',
    'admin:qa_unittestcollection_preview',
    'admin:qa_testlistcycle_search_lists',
    'admin:qa_testlistcycle_add_row',
    'admin:qa_frequency_next_due',
]

# The two scripts the redesign retired and classic mode brought back
RESTORED_SCRIPTS = {
    models.Test: 'js/test_admin.js',
    models.TestList: 'js/m2m_drag_admin_testlist.js',
}


def admin_url(model, view, *args):
    return reverse('admin:qa_%s_%s' % (model._meta.model_name, view), args=args)


def card_templates(response):
    """The QC card templates a response rendered (none, for a classic page)."""
    names = {t.name for t in response.templates if t.name}
    return sorted(
        n
        for n in names
        if n.startswith('admin/qa/')
        and not n.startswith('admin/qa/classic/')
        and n not in OLD_QA_TEMPLATES
        and n not in SHARED_WITH_CLASSIC
    )


def form_data(response, form_id):
    """What a browser would post for the form ``form_id`` as the page drew it."""
    soup = BeautifulSoup(response.content.decode(), 'html.parser')
    form = soup.find('form', id=form_id)
    assert form is not None, form_id
    data = {}
    for el in form.find_all(['input', 'select', 'textarea']):
        name = el.get('name')
        if not name or '__prefix__' in name:
            continue
        if el.name == 'input':
            kind = el.get('type', 'text')
            if kind in ('submit', 'button', 'file', 'image', 'reset'):
                continue
            if kind in ('checkbox', 'radio'):
                if el.has_attr('checked'):
                    data.setdefault(name, []).append(el.get('value', 'on'))
                continue
            data.setdefault(name, []).append(el.get('value', ''))
        elif el.name == 'select':
            options = el.find_all('option')
            chosen = [o.get('value', o.text) for o in options if o.has_attr('selected')]
            if not chosen and options and not el.has_attr('multiple'):
                chosen = [options[0].get('value', options[0].text)]
            data.setdefault(name, []).extend(chosen)
        else:
            data.setdefault(name, []).append(el.text.lstrip('\n'))
    return data


class ClassicData:
    """One of everything the QC admin pages show."""

    def make_data(self):
        self.user = create_user(is_superuser=True, uname='classic', pwd='pwd')
        self.group = Group.objects.create(name='Physics')
        self.status = qa_utils.create_status(name='Approved', slug='approved')
        self.category = qa_utils.create_category(name='Dosimetry', slug='dosimetry')
        self.unit = qa_utils.create_unit(name='Linac One')
        self.unit_2 = qa_utils.create_unit(name='Linac Two')
        self.frequency = qa_utils.create_frequency(name='Daily', slug='daily')

        self.test = qa_utils.create_test(name='Output', test_type=models.SIMPLE)
        self.test_2 = qa_utils.create_test(name='Door', test_type=models.BOOLEAN)
        self.test_3 = qa_utils.create_test(name='Symmetry', test_type=models.SIMPLE)
        self.test_4 = qa_utils.create_test(name='Flatness', test_type=models.SIMPLE)
        self.test_list = qa_utils.create_test_list(name='Morning QC')
        qa_utils.create_test_list_membership(self.test_list, self.test, order=0)
        qa_utils.create_test_list_membership(self.test_list, self.test_2, order=1)
        self.sublist = qa_utils.create_test_list(name='Monthly Extra')
        qa_utils.create_test_list_membership(self.sublist, self.test_3, order=0)
        qa_utils.create_sublist(self.test_list, self.sublist, order=2)
        self.other_list = qa_utils.create_test_list(name='Weekly Mechanical')
        self.cycle = qa_utils.create_cycle(test_lists=[self.test_list, self.sublist], name='Weekly Cycle')
        # (the helpers use the name as the slug, which the forms would refuse)
        for obj in (self.test_list, self.sublist, self.other_list, self.cycle):
            obj.slug = slugify(obj.name)
            obj.save()

        self.utc = qa_utils.create_unit_test_collection(
            unit=self.unit,
            frequency=self.frequency,
            test_collection=self.test_list,
            assigned_to=self.group,
        )
        self.utc_2 = qa_utils.create_unit_test_collection(
            unit=self.unit_2,
            frequency=self.frequency,
            test_collection=self.test_list,
            assigned_to=self.group,
        )
        self.tolerance = qa_utils.create_tolerance(created_by=self.user)
        self.uti = models.UnitTestInfo.objects.get(unit=self.unit, test=self.test)
        self.uti.tolerance = self.tolerance
        self.uti.reference = qa_utils.create_reference(value=100, created_by=self.user)
        self.uti.save()

        self.tli = qa_utils.create_test_list_instance(unit_test_collection=self.utc, created_by=self.user)
        self.ti = qa_utils.create_test_instance(
            self.tli,
            unit_test_info=self.uti,
            created_by=self.user,
            status=self.status,
        )
        self.rule = models.AutoReviewRule.objects.create(pass_fail=models.OK, status=self.status)
        self.rule_2 = models.AutoReviewRule.objects.create(pass_fail=models.TOLERANCE, status=self.status)
        self.ruleset = models.AutoReviewRuleSet.objects.create(name='Default', is_default=False)
        self.ruleset.rules.add(self.rule)
        self.autosave_data = {'tests': {'output': 1}, 'comments': {}, 'skips': {}}
        self.autosave = models.AutoSave.objects.create(
            unit_test_collection=self.utc,
            test_list=self.test_list,
            created_by=self.user,
            modified_by=self.user,
            data=self.autosave_data,
            work_started=timezone.now(),
            work_completed=timezone.now(),
        )
        self.objects = {
            models.Category: self.category,
            models.UnitTestInfo: self.uti,
            models.TestList: self.test_list,
            models.Test: self.test,
            models.UnitTestCollection: self.utc,
            models.TestListCycle: self.cycle,
            models.Frequency: self.frequency,
            models.TestInstanceStatus: self.status,
            models.TestListInstance: self.tli,
            models.TestInstance: self.ti,
            models.Tolerance: self.tolerance,
            models.AutoReviewRule: self.rule,
            models.AutoReviewRuleSet: self.ruleset,
            models.AutoSave: self.autosave,
        }

    def make_view_only_user(self):
        user = create_user(is_superuser=False, uname='viewer', pwd='pwd')
        perms = Permission.objects.filter(content_type__app_label='qa', codename__startswith='view_')
        user.user_permissions.add(*perms)
        return User.objects.get(pk=user.pk)

    def pages(self, include_add=True):
        for model in QC_MODELS:
            yield admin_url(model, 'changelist')
            yield admin_url(model, 'change', self.objects[model].pk)
            yield admin_url(model, 'history', self.objects[model].pk)
            if include_add and model not in NO_ADD:
                yield admin_url(model, 'add')


@override_settings(QC_ADMIN_CLASSIC=True)
class TestClassicPagesRender(ClassicData, TestCase):
    """Every QC list, add, change and history page is a classic page, for a superuser and
    for a view-only user, and none links to a card-only feature."""

    def setUp(self):
        self.make_data()

    def assert_classic(self, response, url):
        self.assertEqual(response.status_code, 200, url)
        self.assertEqual(card_templates(response), [], url)
        html = response.content.decode()
        for marker in CARD_MARKERS:
            self.assertNotIn(marker, html, '%s: %s' % (url, marker))
        for name in CARD_ONLY_URL_NAMES:
            self.assertNotIn(reverse(name), html, '%s links to %s' % (url, name))
        self.assertNotIn(reverse('admin:qa_testlist_machine_ref_tol', args=[self.uti.pk]), html, url)

    def test_superuser(self):
        self.client.force_login(self.user)
        for url in self.pages():
            with self.subTest(url=url):
                self.assert_classic(self.client.get(url), url)

    def test_view_only_user(self):
        self.client.force_login(self.make_view_only_user())
        for url in self.pages(include_add=False):
            with self.subTest(url=url):
                self.assert_classic(self.client.get(url), url)

    def test_classic_templates(self):
        """The pages that had a template of their own before the redesign get it back."""
        self.client.force_login(self.user)
        expected = {
            admin_url(models.Test, 'change', self.test.pk): 'admin/qa/classic/test/change_form.html',
            admin_url(models.TestList, 'change', self.test_list.pk): 'admin/qa/classic/testlist/change_form.html',
            admin_url(models.TestList, 'changelist'): 'admin/qa/classic/testlist/change_list.html',
            admin_url(models.Frequency, 'change', self.frequency.pk): 'admin/qa/classic/frequency/change_form.html',
            admin_url(models.UnitTestInfo, 'changelist'): 'admin/qa/classic/unittestinfo/change_list.html',
            admin_url(models.UnitTestCollection, 'change', self.utc.pk): 'admin/treenav/menuitem/change_form.html',
            admin_url(models.Category, 'changelist'): 'django_mptt_admin/change_list.html',
            admin_url(models.Category, 'changelist') + 'grid/': 'django_mptt_admin/grid_view.html',
            admin_url(models.TestInstanceStatus, 'change', self.status.pk): 'admin/change_form.html',
        }
        for url, template in expected.items():
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertTemplateUsed(response, template)
                self.assertEqual(card_templates(response), [])

    def test_list_columns_and_filters(self):
        """The lists' columns and filters are the old ones."""
        self.client.force_login(self.user)
        request = self.client.get(admin_url(models.TestList, 'changelist')).wsgi_request
        tl_admin = admin.site._registry[models.TestList]
        self.assertEqual(
            list(tl_admin.get_list_display(request)),
            ['name', 'id', 'slug', 'parent_of', 'child_of', 'modified', 'modified_by'],
        )
        self.assertEqual(len(tl_admin.get_list_filter(request)), 4)
        uti_admin = admin.site._registry[models.UnitTestInfo]
        self.assertNotIn('set_ref_tol', uti_admin.get_list_display(request))
        utc_admin = admin.site._registry[models.UnitTestCollection]
        self.assertIn(qa_admin.freq_name, utc_admin.get_list_display(request))
        # the Test List list's sublist links, and Django's own filter template
        response = self.client.get(admin_url(models.TestList, 'changelist'))
        self.assertContains(response, reverse('admin:qa_testlist_change', args=[self.sublist.pk]))
        self.assertTemplateUsed(response, 'admin/filter.html')
        self.assertTemplateNotUsed(response, 'admin/qa/shared/filter.html')


@override_settings(QC_ADMIN_CLASSIC=True)
class TestClassicMedia(ClassicData, TestCase):
    """The old pages' scripts, the two restored ones included, load in classic mode only."""

    def setUp(self):
        self.make_data()
        self.client.force_login(self.user)

    def test_restored_scripts_load(self):
        for model, script in RESTORED_SCRIPTS.items():
            with self.subTest(model=model.__name__):
                response = self.client.get(admin_url(model, 'change', self.objects[model].pk))
                self.assertContains(response, script)

    def test_old_scripts_per_page(self):
        expected = {
            models.UnitTestCollection: 'js/select2.min.js',
            models.TestListCycle: 'js/m2m_drag_admin.js',
            models.Tolerance: 'js/tolerance_admin.js',
            models.Frequency: 'js/frequency_admin.js',
        }
        for model, script in expected.items():
            with self.subTest(model=model.__name__):
                response = self.client.get(admin_url(model, 'change', self.objects[model].pk))
                self.assertContains(response, script)
                self.assertNotContains(response, 'htmx/js/htmx.min.js')

    def test_card_mode_does_not_load_them(self):
        with self.settings(QC_ADMIN_CLASSIC=False):
            for model, script in RESTORED_SCRIPTS.items():
                with self.subTest(model=model.__name__):
                    response = self.client.get(admin_url(model, 'change', self.objects[model].pk))
                    self.assertNotContains(response, script)


class TestDefaultModeUnchanged(ClassicData, TestCase):
    """With the setting off (the default), every page is the card page."""

    def setUp(self):
        self.make_data()
        self.client.force_login(self.user)

    def test_card_templates(self):
        for setting in ({}, {'QC_ADMIN_CLASSIC': False}):
            with self.settings(**setting):
                for model in QC_MODELS:
                    for url in (admin_url(model, 'changelist'), admin_url(model, 'change', self.objects[model].pk)):
                        with self.subTest(url=url, setting=setting):
                            response = self.client.get(url)
                            self.assertEqual(response.status_code, 200)
                            self.assertNotEqual(card_templates(response), [])
                            self.assertFalse(
                                any(t.name.startswith('admin/qa/classic/') for t in response.templates if t.name)
                            )

    def test_card_admin_values(self):
        tl_admin = admin.site._registry[models.TestList]
        self.assertIs(tl_admin.save_as, False)
        self.assertEqual(tl_admin.change_form_template, 'admin/qa/testlist/change_form.html')
        self.assertIsNone(admin.site._registry[models.Test].change_form_template)
        self.assertIs(admin.site._registry[models.UnitTestCollection].form, qa_admin.UnitTestCollectionAdminForm)
        with self.settings(QC_ADMIN_CLASSIC=True):
            # read on the class (not a request's admin) it stays the card value
            self.assertIs(qa_admin.TestListAdmin.save_as, False)
            self.assertIs(tl_admin.save_as, True)
            self.assertEqual(tl_admin.change_form_template, 'admin/qa/classic/testlist/change_form.html')
            self.assertIs(admin.site._registry[models.UnitTestCollection].form, qa_admin.UnitTestCollectionForm)


@override_settings(QC_ADMIN_CLASSIC=True)
class TestClassicSaves(ClassicData, TestCase):
    """Saving from the classic pages: the stock widgets post what the forms expect, and
    the same validation applies as in card mode."""

    def setUp(self):
        self.make_data()
        self.client.force_login(self.user)

    def get_form(self, model, obj=None):
        url = admin_url(model, 'change', obj.pk) if obj else admin_url(model, 'add')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        return url, form_data(response, '%s_form' % model._meta.model_name)

    def post(self, url, data, ok=True):
        response = self.client.post(url, data)
        if ok:
            errors = response.context['adminform'].form.errors if response.status_code == 200 else None
            self.assertEqual(response.status_code, 302, errors)
        else:
            self.assertEqual(response.status_code, 200)
        return response

    def test_test_type_change(self):
        """Simple -> Multiple Choice: the old type-only fields are cleared (TestForm.clean)."""
        test = self.test_4
        test.wrap_low, test.wrap_high = 0, 360
        models.Test.objects.filter(pk=test.pk).update(wrap_low=0, wrap_high=360)
        url, data = self.get_form(models.Test, test)
        self.assertEqual(data['type'], [models.SIMPLE])
        data.update({'type': models.MULTIPLE_CHOICE, 'choices': 'Pass,Fail', '_save': 'Save'})
        self.post(url, data)
        test.refresh_from_db()
        self.assertEqual(test.type, models.MULTIPLE_CHOICE)
        self.assertEqual(test.choices, 'Pass,Fail')
        self.assertIsNone(test.wrap_low)
        self.assertIsNone(test.wrap_high)

    def test_test_list_add_and_reorder_tests(self):
        url, data = self.get_form(models.TestList, self.test_list)
        # two saved rows (0, 1) and five blank ones (2-6), as before the redesign
        self.assertEqual(data['testlistmembership_set-TOTAL_FORMS'], ['7'])
        data['testlistmembership_set-0-order'] = ['1']
        data['testlistmembership_set-1-order'] = ['0']
        data['testlistmembership_set-2-test'] = [str(self.test_4.pk)]
        data['testlistmembership_set-2-order'] = ['2']
        data['_save'] = ['Save']
        self.post(url, data)
        orders = dict(models.TestListMembership.objects.filter(test_list=self.test_list).values_list('test', 'order'))
        self.assertEqual(orders, {self.test.pk: 1, self.test_2.pk: 0, self.test_4.pk: 2})

    def test_test_list_duplicate_refused(self):
        """A test already in a sublist can't be added again (TestListAdminForm.clean)."""
        url, data = self.get_form(models.TestList, self.test_list)
        data['testlistmembership_set-2-test'] = [str(self.test_3.pk)]
        data['testlistmembership_set-2-order'] = ['2']
        response = self.post(url, data, ok=False)
        self.assertContains(response, 'appear more than once')
        self.assertFalse(models.TestListMembership.objects.filter(test_list=self.test_list, test=self.test_3).exists())

    def test_test_list_save_as_new(self):
        url, data = self.get_form(models.TestList, self.test_list)
        response = self.client.get(url)
        self.assertContains(response, 'name="_saveasnew"')
        data.update({'name': 'Morning QC Copy', 'slug': 'morning-qc-copy', '_saveasnew': 'Save as new'})
        response = self.post(url, data)
        copy = models.TestList.objects.get(slug='morning-qc-copy')
        self.assertEqual(response['Location'], admin_url(models.TestList, 'change', copy.pk))
        self.assertEqual(set(copy.tests.all()), {self.test, self.test_2})
        self.assertEqual(list(copy.children.values_list('child', flat=True)), [self.sublist.pk])
        # the original is untouched
        self.assertEqual(self.test_list.testlistmembership_set.count(), 2)

    def test_test_list_cycle(self):
        url, data = self.get_form(models.TestListCycle, self.cycle)
        data['testlistcyclemembership_set-0-order'] = ['1']
        data['testlistcyclemembership_set-1-order'] = ['0']
        data['testlistcyclemembership_set-2-test_list'] = [str(self.other_list.pk)]
        data['testlistcyclemembership_set-2-order'] = ['2']
        data['_save'] = ['Save']
        self.post(url, data)
        lists = list(self.cycle.testlistcyclemembership_set.order_by('order').values_list('test_list', flat=True))
        self.assertEqual(lists, [self.sublist.pk, self.test_list.pk, self.other_list.pk])

    def test_assign_test_list_to_unit(self):
        url, data = self.get_form(models.UnitTestCollection)
        data.update(
            {
                'unit': str(self.unit.pk),
                'frequency': str(self.frequency.pk),
                'assigned_to': str(self.group.pk),
                'visible_to': [str(self.group.pk)],
                'content_type': str(ContentType.objects.get_for_model(models.TestList).pk),
                'object_id': str(self.other_list.pk),
                '_save': 'Save',
            }
        )
        self.post(url, data)
        self.assertTrue(models.UnitTestCollection.objects.filter(unit=self.unit, object_id=self.other_list.pk).exists())

    def test_assignment_unit_cannot_change(self):
        url, data = self.get_form(models.UnitTestCollection, self.utc_2)
        data['unit'] = [str(self.unit.pk)]
        response = self.post(url, data, ok=False)
        self.assertContains(response, 'To prevent data loss')
        self.utc_2.refresh_from_db()
        self.assertEqual(self.utc_2.unit, self.unit_2)

    def test_tolerance(self):
        url, data = self.get_form(models.Tolerance)
        data.update({'type': models.ABSOLUTE, 'act_low': '-3', 'tol_low': '-2', 'tol_high': '2', 'act_high': '3'})
        self.post(url, data)
        self.assertTrue(models.Tolerance.objects.filter(act_low=-3, act_high=3).exists())

    def test_tolerance_limit_order_refused(self):
        url, data = self.get_form(models.Tolerance)
        data.update({'type': models.ABSOLUTE, 'act_low': '3', 'tol_low': '-2', 'tol_high': '2', 'act_high': '4'})
        self.post(url, data, ok=False)
        self.assertFalse(models.Tolerance.objects.filter(act_low=3).exists())

    def test_status(self):
        url, data = self.get_form(models.TestInstanceStatus, self.status)
        data.update({'name': 'Approved by Physics', 'colour': 'rgba(0,166,90,1)'})
        self.post(url, data)
        self.status.refresh_from_db()
        self.assertEqual(self.status.name, 'Approved by Physics')

    def test_frequency(self):
        url, data = self.get_form(models.Frequency, self.frequency)
        data.update({'name': 'Every Day', 'window_end': '2'})
        self.post(url, data)
        self.frequency.refresh_from_db()
        self.assertEqual((self.frequency.name, self.frequency.window_end), ('Every Day', 2))

    def test_category(self):
        url, data = self.get_form(models.Category)
        data.update({'name': 'Imaging', 'slug': 'imaging', 'description': 'Imaging tests'})
        self.post(url, data)
        self.assertTrue(models.Category.objects.filter(slug='imaging').exists())

    def test_auto_review_rule_set(self):
        url, data = self.get_form(models.AutoReviewRuleSet, self.ruleset)
        data['rules'] = [str(self.rule.pk), str(self.rule_2.pk)]
        self.post(url, data)
        self.assertEqual(set(self.ruleset.rules.all()), {self.rule, self.rule_2})

    def test_auto_save_data_read_only(self):
        url, data = self.get_form(models.AutoSave, self.autosave)
        self.assertNotIn('data', data)
        data['data'] = ['{"tests": {"output": 999}}']
        self.post(url, data)
        self.autosave.refresh_from_db()
        self.assertEqual(self.autosave.data, self.autosave_data)

    def test_unit_test_info_reference_with_history(self):
        url, data = self.get_form(models.UnitTestInfo, self.uti)
        data.update({'reference_value': '101', 'comment': 'New chamber'})
        self.post(url, data)
        self.uti.refresh_from_db()
        self.assertEqual(self.uti.reference.value, 101)
        change = models.UnitTestInfoChange.objects.get(unit_test_info=self.uti)
        self.assertEqual(change.comment, 'New chamber')
        self.assertTrue(change.reference_changed)
        # the classic history table shows the change, before -> after
        response = self.client.get(url)
        self.assertTemplateUsed(response, 'admin/qa/classic/unittestinfo/history.html')
        self.assertContains(response, 'New chamber')
        self.assertContains(response, '→')

    def test_unit_test_info_blank_reference_kept(self):
        url, data = self.get_form(models.UnitTestInfo, self.uti)
        self.assertEqual(data['reference_value'], [''])
        data['comment'] = 'Only a comment'
        self.post(url, data)
        self.uti.refresh_from_db()
        self.assertEqual(self.uti.reference.value, 100)


@override_settings(QC_ADMIN_CLASSIC=True)
class TestClassicActionPages(ClassicData, TestCase):
    """The action pages render their classic template and work."""

    def setUp(self):
        self.make_data()
        self.client.force_login(self.user)
        self.uti_list = admin_url(models.UnitTestInfo, 'changelist')

    def set_multiple(self, **extra):
        data = {'action': 'set_multiple_references_and_tolerances', '_selected_action': [str(self.uti.pk)]}
        data.update(extra)
        return self.client.post(self.uti_list, data)

    def test_set_multiple(self):
        response = self.set_multiple()
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'admin/qa/classic/unittestinfo/set_multiple_refs_and_tols.html')
        self.assertEqual(card_templates(response), [])
        response = self.set_multiple(post='yes', tolerance='', reference='102', comment='Bulk')
        self.assertEqual(response.status_code, 302)
        self.uti.refresh_from_db()
        self.assertEqual(self.uti.reference.value, 102)
        self.assertTrue(models.UnitTestInfoChange.objects.filter(unit_test_info=self.uti, comment='Bulk').exists())

    def test_set_multiple_shows_errors(self):
        response = self.set_multiple(post='yes', tolerance='', reference='')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'leaving both as they are would change nothing')
        response = self.set_multiple(post='yes', tolerance='', reference='abc')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'class="errorlist')
        self.uti.refresh_from_db()
        self.assertEqual(self.uti.reference.value, 100)

    def copy_data(self):
        return {
            'source_unit': self.unit.pk,
            'content_type': 'testlist',
            'source_testlist': self.test_list.pk,
            'dest_unit': self.unit_2.pk,
        }

    def test_copy_references(self):
        url = reverse('admin:qa_copy_refs_and_tols')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'admin/qa/classic/unittestinfo/copy_refs_tols.html')
        self.assertEqual(card_templates(response), [])
        response = self.client.post(url, dict(self.copy_data(), stage='1'))
        self.assertEqual(response.status_code, 200)
        # the confirmation lists what will change: the test, then 100 and the tolerance from Linac One
        soup = BeautifulSoup(response.content.decode(), 'html.parser')
        rows = [[td.get_text(strip=True) for td in tr.find_all('td')] for tr in soup.select('#copy-preview tbody tr')]
        self.assertIn(['Output', '--', '--', '100', str(self.tolerance), 'Will change'], rows)
        # the selection is shown read-only (no editable fields), Confirm posts stage=2 and
        # Change Selection stage=0, and Cancel is a link back to the list
        soup = BeautifulSoup(response.content.decode(), 'html.parser')
        form = soup.find('form', id='copy-form')
        self.assertEqual(form.find_all('select'), [])
        self.assertEqual({i.get('type') for i in form.find_all('input')}, {'hidden'})
        self.assertIsNotNone(form.find('button', attrs={'name': 'stage', 'value': '2'}))
        self.assertIsNotNone(form.find('button', attrs={'name': 'stage', 'value': '0'}))
        self.assertContains(response, 'href="%s"' % admin_url(models.UnitTestInfo, 'changelist'))
        self.assertNotContains(response, 'name="cancel"')
        data = form_data(response, 'copy-form')
        self.assertEqual(data['confirm'], ['Confirm'])
        self.assertEqual(data['dest_unit'], [str(self.unit_2.pk)])
        response = self.client.post(url, dict(data, stage='2'))
        self.assertEqual(response.status_code, 302)
        dest = models.UnitTestInfo.objects.get(unit=self.unit_2, test=self.test)
        self.assertEqual(dest.tolerance, self.tolerance)
        self.assertEqual(dest.reference.value, 100)
        # and the classic history page shows the copy, before -> after
        response = self.client.get(admin_url(models.UnitTestInfo, 'change', dest.pk))
        self.assertTemplateUsed(response, 'admin/qa/classic/unittestinfo/history.html')
        soup = BeautifulSoup(response.content.decode(), 'html.parser')
        cells = [td.get_text(' ', strip=True) for td in soup.select('#change-history tbody td')]
        self.assertIn('-- → 100', cells)
        self.assertIn('-- → %s' % self.tolerance, cells)
        self.assertIn('Copied from Linac One (Morning QC)', cells)

    def test_copy_failure_shows_the_error(self):
        url = reverse('admin:qa_copy_refs_and_tols')
        with mock.patch('qatrack.qa.forms.admin.CopyReferencesAndTolerancesForm.save', side_effect=RuntimeError):
            response = self.client.post(url, dict(self.copy_data(), stage='2', confirm='Confirm'))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'admin/qa/classic/unittestinfo/copy_refs_tols.html')
        self.assertContains(response, 'nothing was changed')
        dest = models.UnitTestInfo.objects.get(unit=self.unit_2, test=self.test)
        self.assertIsNone(dest.reference)
        self.assertFalse(models.UnitTestInfoChange.objects.exists())

    def test_set_multiple_history(self):
        self.set_multiple(post='yes', tolerance='', reference='105', comment='Bulk')
        response = self.client.get(admin_url(models.UnitTestInfo, 'change', self.uti.pk))
        soup = BeautifulSoup(response.content.decode(), 'html.parser')
        cells = [td.get_text(' ', strip=True) for td in soup.select('#change-history tbody td')]
        self.assertIn('100 → 105', cells)
        self.assertIn(str(self.tolerance), cells)  # unchanged: shown on its own
        self.assertIn('Bulk', cells)

    def test_test_pack_export_and_import(self):
        export_url = reverse('admin:qa_export_testpack')
        response = self.client.get(export_url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'admin/qa/classic/testpack/export.html')
        self.assertEqual(card_templates(response), [])
        qa_utils.create_test_list_membership(self.other_list, self.test_4)
        response = self.client.post(
            export_url,
            {
                'name': 'weekly',
                'description': '',
                'testlists': str(self.other_list.pk),
                'testlistcycles': '',
                'tests': '',
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn('attachment', response['Content-Disposition'])
        pack = response.content.decode()

        import_url = reverse('admin:qa_import_testpack')
        response = self.client.get(import_url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'admin/qa/classic/testpack/import.html')
        self.assertEqual(card_templates(response), [])
        # the same script as card mode: it escapes the pack's text before showing it
        self.assertContains(response, 'js/testpack-import.js')
        self.assertTrue(json.loads(pack)['objects']['testlists'])
        self.other_list.delete()  # imported again from the pack
        response = self.client.post(
            import_url,
            {
                'testpack_data': pack,
                'testlists': 'all',
                'testlistcycles': 'all',
                'tests': 'all',
            },
        )
        self.assertEqual(response.status_code, 302)
        imported = models.TestList.objects.get(name='Weekly Mechanical')
        self.assertEqual(imported.tests.count(), 1)

    def test_test_list_instance_delete(self):
        url = admin_url(models.TestListInstance, 'delete', self.tli.pk)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'admin/qa/classic/testlistinstance/delete_confirmation.html')
        self.assertEqual(card_templates(response), [])
        self.assertContains(response, 'Output')  # the test instance deleted with it
        response = self.client.post(url, {'post': 'yes'})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(models.TestListInstance.objects.filter(pk=self.tli.pk).exists())


class TestUpdateCombo(ClassicData, TestCase):
    """The classic Assign Test Lists to Units page's object picker (genericdropdown)."""

    def setUp(self):
        self.make_data()

    def url(self, model):
        return reverse('updatecombo', kwargs={'id': ContentType.objects.get_for_model(model).pk})

    def test_lists_test_lists_escaped(self):
        self.test_list.name = '<b>Morning</b>'
        self.test_list.save()
        self.client.force_login(self.user)
        response = self.client.get(self.url(models.TestList))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '&lt;b&gt;Morning&lt;/b&gt;')
        self.assertNotContains(response, '<b>')
        self.assertContains(response, "<option value='%d'>" % self.other_list.pk)

    def test_only_test_lists_and_cycles(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(self.url(models.TestListCycle)).status_code, 200)
        self.assertEqual(self.client.get(self.url(User)).status_code, 404)

    def test_needs_assignment_permission(self):
        user = create_user(is_superuser=False, uname='nobody', pwd='pwd')
        self.client.force_login(user)
        self.assertEqual(self.client.get(self.url(models.TestList)).status_code, 403)

    def test_anonymous_redirected_to_login(self):
        response = self.client.get(self.url(models.TestList))
        self.assertEqual(response.status_code, 302)
        self.assertIn('login', response['Location'])

    def test_missing_content_type(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse('updatecombo', kwargs={'id': 999999})).status_code, 404)
        self.assertEqual(self.client.get(reverse('updatecombo')).status_code, 404)

    def test_view_only_user(self):
        user = create_user(is_superuser=False, uname='viewer', pwd='pwd')
        user.user_permissions.add(Permission.objects.get(codename='view_unittestcollection'))
        self.client.force_login(user)
        self.assertEqual(self.client.get(self.url(models.TestList)).status_code, 200)


@override_settings(QC_ADMIN_CLASSIC=True)
class TestClassicFailedSaveAsNew(ClassicData, TestCase):
    """Django's own Save as new on the classic Test List page: a failed attempt comes
    back offering Save as new again, and correcting it creates the copy."""

    def setUp(self):
        self.make_data()
        self.client.force_login(self.user)

    def test_failed_then_corrected(self):
        url = admin_url(models.TestList, 'change', self.test_list.pk)
        data = form_data(self.client.get(url), 'testlist_form')
        # a slug another list already has: refused
        data.update({'name': 'Morning QC Copy', 'slug': self.other_list.slug, '_saveasnew': 'Save as new'})
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'already exists')
        self.assertEqual(card_templates(response), [])
        self.assertContains(response, 'name="_saveasnew"')
        self.assertNotContains(response, 'name="_save"')
        self.assertNotContains(response, 'name="_addanother"')
        # the page as drawn, corrected, saved again with Save as new
        retry = form_data(response, 'testlist_form')
        retry.update({'slug': 'morning-qc-copy', '_saveasnew': 'Save as new'})
        response = self.client.post(url, retry)
        self.assertEqual(response.status_code, 302, response.content.decode()[:3000])
        copy = models.TestList.objects.get(slug='morning-qc-copy')
        self.assertEqual(set(copy.tests.all()), {self.test, self.test_2})
        self.assertEqual(list(copy.children.values_list('child', flat=True)), [self.sublist.pk])
        self.test_list.refresh_from_db()
        self.assertEqual(self.test_list.name, 'Morning QC')
        self.assertEqual(self.test_list.testlistmembership_set.count(), 2)


def classic_admin_class(model_admin):
    """A subclass of ``model_admin``'s class whose plain attributes are its classic-mode
    values, so Django's admin checks (which read the attributes) look at them."""
    names = (
        'fields',
        'list_display',
        'list_display_links',
        'list_filter',
        'fieldsets',
        'readonly_fields',
        'form',
        'save_as',
        'filter_horizontal',
    )
    attrs = {'__module__': __name__}
    for name in names:
        classic = getattr(model_admin, 'classic_%s' % name, qa_admin.QC_SAME_IN_BOTH)
        attrs[name] = getattr(model_admin, name) if classic is qa_admin.QC_SAME_IN_BOTH else classic
    return type('Classic%s' % type(model_admin).__name__, (type(model_admin),), attrs)


def qc_admins():
    return [(m, a) for m, a in admin.site._registry.items() if type(a).__module__ == 'qatrack.qa.admin']


@override_settings(QC_ADMIN_CLASSIC=True)
class TestClassicAdminValues(ClassicData, TestCase):
    """The classic values pass Django's admin checks and stay what the old pages had."""

    # The QATrack+ scripts each classic page loads, in order (Django's own admin
    # scripts are left out: their order is Django's).
    CLASSIC_JS = {
        models.Tolerance: ['jquery/js/jquery.min.js', 'js/tolerance_admin.js'],
        models.AutoReviewRule: [],
        models.AutoReviewRuleSet: [],
        models.AutoSave: [],
        models.Category: [],
        models.TestList: [
            'jquery/js/jquery.min.js',
            'js/jquery-ui.init.js',
            'js/jquery-ui.min.js',
            'js/m2m_drag_admin_testlist.js',
            'js/admin_description_editor.js',
            'ace/ace.js',
        ],
        models.Test: [
            'jquery/js/jquery.min.js',
            'js/test_admin.js',
            'js/admin_description_editor.js',
            'ace/ace.js',
            'select2/js/select2.js',
        ],
        models.UnitTestInfo: ['jquery/js/jquery.min.js', 'select2/js/select2.js', 'js/unittestinfo_admin.js'],
        models.UnitTestCollection: [
            'jquery/js/jquery.min.js',
            'js/jquery-ui.init.js',
            'js/jquery-ui.min.js',
            'js/select2.min.js',
        ],
        models.TestListCycle: [
            'jquery/js/jquery.min.js',
            'js/jquery-ui.init.js',
            'js/jquery-ui.min.js',
            'js/collapsed_stacked_inlines.js',
            'js/m2m_drag_admin.js',
            'js/admin_description_editor.js',
            'ace/ace.js',
        ],
        models.Frequency: [
            'jquery/js/jquery.min.js',
            'js/jquery-ui.min.js',
            'moment/js/moment.min.js',
            'moment/js/moment-timezone-with-data.min.js',
            'rrule/js/rrule-tz.min.js',
            'd3/js/d3-3.5.6.min.js',
            'cal-heatmap/js/cal-heatmap.min.js',
            'js/frequency_admin.js',
        ],
        models.TestInstanceStatus: [
            'jquery/js/jquery.min.js',
            'colorpicker/js/bootstrap-colorpicker.min.js',
            'qatrack_core/js/admin_colourpicker.js',
        ],
        models.TestInstance: [],
        models.TestListInstance: [],
    }

    CLASSIC_COLUMNS = {
        models.Tolerance: ['__str__'],
        models.AutoReviewRule: ['__str__', 'pass_fail', 'status'],
        models.AutoReviewRuleSet: ['__str__', 'is_default', 'rules_text'],
        models.AutoSave: [
            'created',
            'created_by',
            'modified',
            'modified_by',
            'unit',
            'unit_test_collection',
            'test_list',
            'recover',
        ],
        models.Category: ['name', 'get_description'],
        models.TestList: ['name', 'id', 'slug', 'parent_of', 'child_of', 'modified', 'modified_by'],
        models.Test: ['name', 'id', 'slug', 'category', 'type', 'obj_created', 'obj_modified'],
        models.UnitTestInfo: ['test_name', 'unit', 'test_type', 'reference', 'tolerance'],
        models.UnitTestCollection: [
            'name',
            'site_name',
            'unit_name',
            'freq_name',
            'assigned_to_name',
            'get_content_type',
            'active',
        ],
        models.TestListCycle: ['name', 'all_lists'],
        models.Frequency: ['name', 'get_recurrences', 'window_start', 'window_end'],
        models.TestInstanceStatus: ['name', 'is_default', 'requires_review', 'valid', 'colour_swatch'],
        models.TestInstance: [
            '__str__',
            'test_list_instance',
            'test_name',
            'unit_name',
            'test_list_name',
            'work_completed',
            'created_by',
        ],
        models.TestListInstance: ['__str__', 'utc_unit_name', 'test_list', 'work_completed', 'created_by'],
    }

    CLASSIC_FIELDSETS = {
        models.Tolerance: [
            (
                None,
                [
                    'type',
                    'act_low',
                    'tol_low',
                    'tol_high',
                    'act_high',
                    'mc_pass_choices',
                    'mc_tol_choices',
                    'bool_warning_only',
                ],
            ),
        ],
        models.AutoReviewRule: [(None, ['pass_fail', 'status'])],
        models.AutoReviewRuleSet: [(None, ['name', 'rules', 'is_default'])],
        models.AutoSave: [(None, ['work_started', 'work_completed', 'day', 'saved_data'])],
        models.Category: [(None, ['name', 'slug', 'description', 'parent'])],
        models.TestList: [
            ('Test List', ['id', 'name', 'slug', 'description', 'javascript', 'warning_message']),
            ('Sublist Memberships', []),
        ],
        models.Test: [
            ('Test ID', ['id']),
            ('Test options', ['name', 'display_name', 'slug', 'description', 'procedure', 'category']),
            (
                'Test type options',
                [
                    'type',
                    'flag_when',
                    'choices',
                    'constant_value',
                    'wrap_low',
                    'wrap_high',
                    'calculation_procedure',
                    'display_image',
                    'hidden',
                    'chart_visibility',
                    'skip_without_comment',
                    'require_comment',
                    'formatting',
                ],
            ),
            ('Autoreview Rules', ['autoreviewruleset']),
            ('Memberships & Assignments', []),
        ],
        models.UnitTestInfo: [
            (None, ['unit', 'test', 'reference', 'tolerance']),
            ('Reference Value', ['test_type', 'reference_value', 'reference_set_by', 'reference_set', 'comment']),
            ('History', ['history']),
        ],
        models.UnitTestCollection: [
            (
                None,
                [
                    'unit',
                    'frequency',
                    'due_date',
                    'auto_schedule',
                    'assigned_to',
                    'visible_to',
                    'active',
                    'content_type',
                    'object_id',
                ],
            ),
        ],
        models.TestListCycle: [
            (None, ['name', 'slug', 'description', 'javascript', 'drop_down_label', 'day_option_text']),
        ],
        models.Frequency: [(None, ['name', 'slug', 'window_start', 'window_end', 'recurrences'])],
        models.TestInstanceStatus: [
            (
                None,
                [
                    'name',
                    'slug',
                    'description',
                    'is_default',
                    'requires_review',
                    'export_by_default',
                    'valid',
                    'colour',
                ],
            ),
        ],
        models.TestInstance: [
            (
                None,
                [
                    'status',
                    'value',
                    'string_value',
                    'date_value',
                    'datetime_value',
                    'json_value',
                    'skipped',
                    'comment',
                    'work_completed',
                    'order',
                    'created',
                ],
            ),
        ],
        models.TestListInstance: [
            (
                None,
                [
                    'work_started',
                    'work_completed',
                    'due_date',
                    'in_progress',
                    'user_key',
                    'include_for_scheduling',
                    'reviewed',
                    'all_reviewed',
                    'day',
                    'modified',
                ],
            ),
        ],
    }

    def setUp(self):
        self.make_data()
        self.client.force_login(self.user)
        self.request = self.client.get(admin_url(models.Test, 'changelist')).wsgi_request

    def test_admin_checks(self):
        self.assertEqual(len(qc_admins()), 14)
        for model, model_admin in qc_admins():
            with self.subTest(admin=type(model_admin).__name__):
                checked = classic_admin_class(model_admin)(model, admin.site)
                self.assertEqual(checked.check(), [])

    def test_admin_checks_catch_a_typo(self):
        model_admin = admin.site._registry[models.Test]
        bad = type('BadTestAdmin', (type(model_admin),), {'classic_list_display': ['name', 'no_such_column']})
        errors = classic_admin_class(bad(models.Test, admin.site))(models.Test, admin.site).check()
        self.assertEqual([e.id for e in errors], ['admin.E108'])

    def test_media(self):
        for model, model_admin in qc_admins():
            with self.subTest(admin=type(model_admin).__name__):
                js = [str(p) for p in model_admin.media._js if not str(p).startswith('admin/')]
                self.assertEqual(js, self.CLASSIC_JS[model])

    CLASSIC_CSS = {
        models.Test: ['qatrack_core/css/admin.css', 'select2/css/select2.css'],
        models.UnitTestInfo: ['qatrack_core/css/admin.css', 'select2/css/select2.css'],
        models.Frequency: ['cal-heatmap/css/cal-heatmap.css'],
        models.TestInstanceStatus: ['colorpicker/css/bootstrap-colorpicker.min.css', 'qatrack_core/css/admin.css'],
    }

    def test_media_css(self):
        for model, model_admin in qc_admins():
            with self.subTest(admin=type(model_admin).__name__):
                css = [str(p) for p in model_admin.media._css.get('all', []) if not str(p).startswith('admin/')]
                self.assertEqual(css, self.CLASSIC_CSS.get(model, []))

    def test_inlines(self):
        """Blank rows and row forms of the classic pages' inlines."""
        expected = {
            qa_admin.TestListMembershipInline: (5, qa_admin.TestListMembershipForm),
            qa_admin.SublistInline: (1, qa_admin.SublistForm),
            qa_admin.TestListAttachmentInline: (3, None),
            qa_admin.TestListCycleMembershipInline: (3, None),
        }
        for inline_cls, (extra, form) in expected.items():
            with self.subTest(inline=inline_cls.__name__):
                parent = (
                    models.TestListCycle if inline_cls is qa_admin.TestListCycleMembershipInline else models.TestList
                )
                inline = inline_cls(parent, admin.site)
                self.assertEqual(inline.get_extra(self.request), extra)
                formset = inline.get_formset(self.request)
                self.assertEqual(formset.extra, extra)
                if form is not None:
                    self.assertTrue(issubclass(formset.form, form))
        cycle_form = (
            qa_admin.TestListCycleMembershipInline(models.TestListCycle, admin.site).get_formset(self.request).form
        )
        self.assertFalse(issubclass(cycle_form, qa_admin.TestListCycleMembershipForm))
        self.assertEqual(type(cycle_form.base_fields['test_list'].widget.widget).__name__, 'DynamicRawIDWidget')

    def test_list_columns(self):
        for model, model_admin in qc_admins():
            with self.subTest(admin=type(model_admin).__name__):
                columns = [getattr(c, '__name__', c) for c in model_admin.get_list_display(self.request)]
                self.assertEqual(columns, self.CLASSIC_COLUMNS[model])

    def test_fieldsets(self):
        for model, model_admin in qc_admins():
            with self.subTest(admin=type(model_admin).__name__):
                fieldsets = [
                    (str(name) if name else None, list(opts['fields']))
                    for name, opts in model_admin.get_fieldsets(self.request, self.objects[model])
                ]
                self.assertEqual(fieldsets, self.CLASSIC_FIELDSETS[model])

    def test_list_links(self):
        expected = {models.TestList: ('name',), models.TestListInstance: ('__str__',)}
        for model, links in expected.items():
            model_admin = admin.site._registry[model]
            list_display = model_admin.get_list_display(self.request)
            self.assertEqual(tuple(model_admin.get_list_display_links(self.request, list_display)), links)
        response = self.client.get(admin_url(models.TestList, 'changelist'))
        self.assertContains(response, 'href="%s' % admin_url(models.TestList, 'change', self.test_list.pk))

    def test_auto_save_has_no_card_classes(self):
        response = self.client.get(admin_url(models.AutoSave, 'change', self.autosave.pk))
        self.assertNotContains(response, 'qcas-')
        self.assertContains(response, '<pre>')


class TestClassicSettingValue(TestCase):
    """QC_ADMIN_CLASSIC is read as a yes or no, never by Python truthiness."""

    def test_values(self):
        cases = [
            (True, True),
            (False, False),
            (1, True),
            (0, False),
            (None, False),
            ('true', True),
            ('Yes', True),
            ('on', True),
            ('1', True),
            ('false', False),
            ('False', False),
            ('no', False),
            ('off', False),
            ('0', False),
            ('', False),
        ]
        for value, expected in cases:
            with self.subTest(value=value), self.settings(QC_ADMIN_CLASSIC=value):
                self.assertIs(qc_admin_classic(), expected)

    def test_nonsense_refused(self):
        for value in ('maybe', 2, [True]):
            with self.subTest(value=value), self.settings(QC_ADMIN_CLASSIC=value):
                with self.assertRaises(ImproperlyConfigured):
                    qc_admin_classic()
                self.assertEqual([e.id for e in check_qc_admin_classic(None)], ['qatrack.E005'])
        with self.settings(QC_ADMIN_CLASSIC=True):
            self.assertEqual(check_qc_admin_classic(None), [])


@override_settings(QC_ADMIN_CLASSIC=True)
class TestClassicPermissionsAndExtraPages(ClassicData, TestCase):
    """View-only users can't save from a classic page; delete pages, popups and links."""

    def setUp(self):
        self.make_data()

    def test_view_only_posts_refused(self):
        self.client.force_login(self.make_view_only_user())
        for model in QC_MODELS:
            url = admin_url(model, 'change', self.objects[model].pk)
            with self.subTest(url=url):
                self.assertEqual(self.client.post(url, {'name': 'x'}).status_code, 403)
        for name in ('admin:qa_export_testpack', 'admin:qa_import_testpack', 'admin:qa_copy_refs_and_tols'):
            with self.subTest(url=name):
                self.assertEqual(self.client.post(reverse(name), {}).status_code, 403)

    def test_action_links_only_for_users_who_can_use_them(self):
        self.client.force_login(self.make_view_only_user())
        response = self.client.get(admin_url(models.UnitTestInfo, 'changelist'))
        self.assertNotContains(response, reverse('admin:qa_copy_refs_and_tols'))
        response = self.client.get(admin_url(models.TestList, 'changelist'))
        self.assertNotContains(response, reverse('admin:qa_export_testpack'))
        self.assertNotContains(response, reverse('admin:qa_import_testpack'))
        self.client.force_login(self.user)
        response = self.client.get(admin_url(models.UnitTestInfo, 'changelist'))
        self.assertContains(response, reverse('admin:qa_copy_refs_and_tols'))
        response = self.client.get(admin_url(models.TestList, 'changelist'))
        self.assertContains(response, reverse('admin:qa_export_testpack'))

    def test_delete_pages(self):
        self.client.force_login(self.user)
        deletable = {
            models.Category: self.category,
            models.TestInstance: self.ti,
            models.Frequency: self.frequency,
            models.AutoReviewRule: self.rule_2,
            models.AutoReviewRuleSet: self.ruleset,
            models.AutoSave: self.autosave,
            models.Tolerance: self.tolerance,
            models.Test: self.test_4,
            models.TestList: self.other_list,
            models.TestListCycle: self.cycle,
            models.UnitTestCollection: self.utc_2,
            models.TestInstanceStatus: self.status,
            models.UnitTestInfo: self.uti,
            models.TestListInstance: self.tli,
        }
        self.assertEqual(set(deletable), set(QC_MODELS))
        for model, obj in deletable.items():
            url = admin_url(model, 'delete', obj.pk)
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(card_templates(response), [])
        response = self.client.post(admin_url(models.AutoSave, 'delete', self.autosave.pk), {'post': 'yes'})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(models.AutoSave.objects.filter(pk=self.autosave.pk).exists())

    def test_popups(self):
        self.client.force_login(self.user)
        for model in QC_MODELS:
            urls = [admin_url(model, 'change', self.objects[model].pk) + '?_popup=1']
            if model not in NO_ADD:
                urls.append(admin_url(model, 'add') + '?_popup=1')
            for url in urls:
                with self.subTest(url=url):
                    response = self.client.get(url)
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(card_templates(response), [])
                    self.assertContains(response, 'name="_popup"')


class TestCopyCancel(ClassicData, TestCase):
    """Cancel on Copy References & Tolerances never copies, in either mode, even when it
    is posted with confirm=Confirm (as the old classic page's Cancel button was)."""

    def setUp(self):
        self.make_data()
        self.client.force_login(self.user)

    def test_cancel_copies_nothing(self):
        url = reverse('admin:qa_copy_refs_and_tols')
        data = {
            'source_unit': None,
            'content_type': 'testlist',
            'stage': '2',
            'confirm': 'Confirm',
            'cancel': 'Cancel',
        }
        for classic in (False, True):
            with self.subTest(classic=classic), self.settings(QC_ADMIN_CLASSIC=classic):
                data.update(source_unit=self.unit.pk, source_testlist=self.test_list.pk, dest_unit=self.unit_2.pk)
                response = self.client.post(url, data)
                self.assertRedirects(
                    response, admin_url(models.UnitTestInfo, 'changelist'), fetch_redirect_response=False
                )
                dest = models.UnitTestInfo.objects.get(unit=self.unit_2, test=self.test)
                self.assertIsNone(dest.reference)
                self.assertIsNone(dest.tolerance)
                self.assertFalse(models.UnitTestInfoChange.objects.exists())

    def test_confirm_still_copies_in_card_mode(self):
        data = {
            'source_unit': self.unit.pk,
            'content_type': 'testlist',
            'source_testlist': self.test_list.pk,
            'dest_unit': self.unit_2.pk,
            'stage': '2',
            'confirm': 'Confirm',
        }
        response = self.client.post(reverse('admin:qa_copy_refs_and_tols'), data)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(models.UnitTestInfo.objects.get(unit=self.unit_2, test=self.test).reference.value, 100)
