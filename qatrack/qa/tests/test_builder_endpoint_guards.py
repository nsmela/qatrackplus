"""The Test List builder's helper endpoints: malformed ids, permissions, and lazy form labels."""

from unittest import mock

from django.contrib.auth.models import Permission
from django.contrib.contenttypes.models import ContentType
from django.test import TestCase
from django.urls import reverse
from django.utils import translation
from django.utils.functional import Promise

from qatrack.accounts.tests.utils import create_user
from qatrack.qa import admin as qa_admin
from qatrack.qa import models as qa_models
from qatrack.qa.tests import utils as qa_utils


class TestBuilderEndpointsRejectMalformedIds(TestCase):
    """Ids come straight from the query string; anything that isn't a whole number is a 404, never a 500."""

    def setUp(self):
        create_user(is_superuser=True, uname='user', pwd='pwd')
        self.client.login(username='user', password='pwd')
        self.test = qa_utils.create_test(name='guard test')
        self.child = qa_utils.create_test_list(name='guard child')
        self.row_url = reverse('admin:qa_testlist_add_test_row')
        self.card_url = reverse('admin:qa_testlist_add_sublist_card')

    def test_add_test_row_non_numeric_test_id_404(self):
        for bad in ('abc', '1.5', '-1', '', ' '):
            with self.subTest(test_id=bad):
                self.assertEqual(self.client.get(self.row_url, {'test_id': bad}).status_code, 404)

    def test_add_test_row_missing_test_id_404(self):
        self.assertEqual(self.client.get(self.row_url).status_code, 404)

    def test_add_sublist_card_non_numeric_child_id_404(self):
        for bad in ('abc', '1.5', '-1', ''):
            with self.subTest(child_id=bad):
                self.assertEqual(self.client.get(self.card_url, {'child_id': bad}).status_code, 404)
        self.assertEqual(self.client.get(self.card_url, {'child_id': 'abc', 'swap': '1'}).status_code, 404)

    def test_add_test_row_non_numeric_index_uses_zero(self):
        """``index`` builds the row's form field names, so it's never echoed back as given."""
        resp = self.client.get(self.row_url, {'test_id': self.test.pk, 'index': '1-x" data-evil="1'})
        self.assertEqual(resp.status_code, 200)
        content = resp.content.decode()
        self.assertIn('name="testlistmembership_set-0-test"', content)
        self.assertNotIn('evil', content)

    def test_add_test_row_non_numeric_test_list_id_is_blank(self):
        resp = self.client.get(self.row_url, {'test_id': self.test.pk, 'index': 2, 'test_list_id': 'nope'})
        content = resp.content.decode()
        self.assertIn('name="testlistmembership_set-2-test_list"', content)
        self.assertNotIn('nope', content)

    def test_add_sublist_card_non_numeric_parent_id_is_blank(self):
        resp = self.client.get(self.card_url, {'child_id': self.child.pk, 'index': 1, 'parent_id': 'nope'})
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn('nope', resp.content.decode())

    def test_duplicate_test_dialog_non_numeric_index_uses_zero(self):
        resp = self.client.get(
            reverse('admin:qa_testlist_duplicate_test'),
            {'test_id': self.test.pk, 'index': 'x'},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn('name="index" value="0"', resp.content.decode())

    def test_swap_card_ignores_malformed_sublist_id_and_order(self):
        for bad in ('abc', '-1', '1.5', HUGE_IDS[0]):
            with self.subTest(value=bad):
                resp = self.client.get(
                    self.card_url,
                    {'child_id': self.child.pk, 'index': 2, 'swap': '1', 'sublist_id': bad, 'order': bad},
                )
                self.assertEqual(resp.status_code, 200)
                content = resp.content.decode()
                self.assertIn('name="children-2-id" id="id_children-2-id" value=""', content)
                self.assertNotIn(bad, content)

    def test_search_sublists_ignores_malformed_current_id(self):
        url = reverse('admin:qa_testlist_search_sublists')
        for bad in ('abc', '-1', '1.5', *HUGE_IDS):
            with self.subTest(current_id=bad):
                resp = self.client.get(url, {'current_id': bad})
                self.assertEqual(resp.status_code, 200)
                self.assertIn('data-child-id="%d"' % self.child.pk, resp.content.decode())

    def test_duplicate_test_post_malformed_index_and_test_list_id(self):
        resp = self.client.post(
            reverse('admin:qa_testlist_duplicate_test'),
            {'source_test_id': self.test.pk, 'new_name': 'guard copy', 'index': 'x"y', 'test_list_id': 'nope'},
        )
        self.assertEqual(resp.status_code, 200)
        content = resp.content.decode()
        self.assertIn('name="testlistmembership_set-0-test_list"', content)
        self.assertIn('id="id_testlistmembership_set-0-test_list" value=""', content)
        self.assertNotIn('nope', content)


# Larger than any database integer column: 2**63 + 5, and forty nines.
HUGE_IDS = ('9223372036854775813', '9' * 40)


class TestBuilderEndpointsRejectOversizedIds(TestCase):
    """An id too big for the database is not found, rather than an overflow error (a 500)."""

    def setUp(self):
        create_user(is_superuser=True, uname='user', pwd='pwd')
        self.client.login(username='user', password='pwd')
        self.test = qa_utils.create_test(name='big id test')
        self.child = qa_utils.create_test_list(name='big id child')
        self.unit = qa_utils.create_unit()

    def _assert_status(self, expected, method, url, data_for):
        for huge in HUGE_IDS:
            with self.subTest(url=url, id=huge):
                self.assertEqual(getattr(self.client, method)(url, data_for(huge)).status_code, expected)

    def test_add_test_row(self):
        self._assert_status(404, 'get', reverse('admin:qa_testlist_add_test_row'), lambda h: {'test_id': h})

    def test_add_sublist_card(self):
        url = reverse('admin:qa_testlist_add_sublist_card')
        self._assert_status(404, 'get', url, lambda h: {'child_id': h})
        self._assert_status(404, 'get', url, lambda h: {'child_id': h, 'swap': '1'})

    def test_duplicate_test(self):
        url = reverse('admin:qa_testlist_duplicate_test')
        self._assert_status(404, 'get', url, lambda h: {'test_id': h})
        before = qa_models.Test.objects.count()
        self._assert_status(404, 'post', url, lambda h: {'source_test_id': h, 'new_name': 'big copy'})
        self.assertEqual(qa_models.Test.objects.count(), before)

    def test_machine_values(self):
        url = reverse('admin:qa_testlist_machine_values')
        self._assert_status(404, 'get', url, lambda h: {'unit': h})
        # oversized test and test list ids are simply left out
        self._assert_status(200, 'get', url, lambda h: {'unit': self.unit.pk, 'tests': h, 'test_list': h})
        resp = self.client.get(url, {'unit': self.unit.pk, 'tests': '%s,%d' % (HUGE_IDS[0], self.test.pk)})
        self.assertEqual(list(resp.json()['tests']), [str(self.test.pk)])

    def test_machine_ref_tol(self):
        for huge in HUGE_IDS:
            with self.subTest(id=huge):
                url = '%s%s/' % (reverse('admin:qa_testlist_machine_ref_tol', args=[1])[:-2], huge)
                self.assertEqual(self.client.get(url).status_code, 404)

    def test_assign_machine(self):
        url = reverse('admin:qa_testlist_assign_machine')
        self._assert_status(404, 'get', url, lambda h: {'test_list': h})
        self._assert_status(404, 'post', url, lambda h: {'test_list': h})

    def test_new_tolerance(self):
        url = reverse('admin:qa_testlist_new_tolerance')
        self._assert_status(404, 'get', url, lambda h: {'uti': h})
        self._assert_status(404, 'post', url, lambda h: {'uti': h})


class TestIdParam(TestCase):
    """The one parser every builder id goes through."""

    def test_only_plain_digits_count(self):
        for raw in ('+1', ' 5 ', '1_0', '\u0661\u0662', '-1', '1.5', '', None, True, 1.0):
            with self.subTest(raw=raw):
                self.assertIsNone(qa_admin._int_param(raw))
        self.assertEqual(qa_admin._int_param('12'), 12)
        self.assertEqual(qa_admin._int_param(12), 12)
        # ints from a form's cleaned value or a saved row: negative ones aren't ids either
        self.assertIsNone(qa_admin._int_param(-1))
        self.assertEqual(qa_admin._int_param(-1, 0), 0)
        self.assertIsNone(qa_admin._id_param(-1, qa_models.Test))

    def test_bounded_by_the_databases_column_range(self):
        """PostgreSQL's integer primary keys stop at 2**31 - 1; a larger id is not found, not a DataError."""
        with mock.patch.object(qa_admin.connection.ops, 'integer_field_range', return_value=(-(2**31), 2**31 - 1)):
            self.assertEqual(qa_admin._id_param(str(2**31 - 1), qa_models.Test), 2**31 - 1)
            self.assertIsNone(qa_admin._id_param(str(2**31), qa_models.Test))
        # SQLite reports no range: the 64-bit limit applies
        with mock.patch.object(qa_admin.connection.ops, 'integer_field_range', return_value=(None, None)):
            self.assertEqual(qa_admin._id_param(str(2**63 - 1), qa_models.Test), 2**63 - 1)
            self.assertIsNone(qa_admin._id_param(str(2**63), qa_models.Test))


class TestDescriptionPreviewIsPostOnly(TestCase):
    """The preview echoes HTML back, so a GET link must not be able to make it run someone else's script."""

    def setUp(self):
        self.user = create_user(is_superuser=False, uname='previewer', pwd='pwd')
        self.client.login(username='previewer', password='pwd')
        self.url = reverse('admin:qa_testlist_desc_preview')

    def _grant(self, model, codename):
        ct = ContentType.objects.get_for_model(model)
        self.user.user_permissions.add(Permission.objects.get(content_type=ct, codename=codename))

    def test_get_refused(self):
        self._grant(qa_models.TestList, 'add_testlist')
        resp = self.client.get(self.url, {'description': '<script>alert(1)</script>'})
        self.assertEqual(resp.status_code, 405)
        self.assertNotIn('<script>', resp.content.decode())

    def test_post_works_for_both_callers(self):
        """The Test List builder and the Test change form both post to it."""
        for model, codename in ((qa_models.TestList, 'change_testlist'), (qa_models.Test, 'change_test')):
            with self.subTest(codename=codename):
                self.user.user_permissions.clear()
                self._grant(model, codename)
                self.user = type(self.user).objects.get(pk=self.user.pk)  # drop the permission cache
                resp = self.client.post(self.url, {'description': '<b>x</b>'})
                self.assertEqual(resp.status_code, 200)
                self.assertEqual(resp.content.decode(), '<b>x</b>')

    def test_post_still_needs_the_csrf_token(self):
        self._grant(qa_models.TestList, 'add_testlist')
        client = type(self.client)(enforce_csrf_checks=True)
        client.login(username='previewer', password='pwd')
        self.assertEqual(client.post(self.url, {'description': 'x'}).status_code, 403)


class TestBuilderEndpointPermissions(TestCase):
    """The builder's read-only helpers need the same permissions as the page that calls them."""

    def setUp(self):
        self.test = qa_utils.create_test(name='perm test')
        self.child = qa_utils.create_test_list(name='perm child')
        self.user = create_user(is_superuser=False, uname='staffer', pwd='pwd')
        self.client.login(username='staffer', password='pwd')
        self.builder_requests = [
            ('description preview', 'post', reverse('admin:qa_testlist_desc_preview'), {'description': '<b>x</b>'}),
            ('search tests', 'get', reverse('admin:qa_testlist_search_tests'), {'q': 'perm'}),
            ('search sublists', 'get', reverse('admin:qa_testlist_search_sublists'), {'q': 'perm'}),
            ('add test row', 'get', reverse('admin:qa_testlist_add_test_row'), {'test_id': self.test.pk}),
            ('add sublist card', 'get', reverse('admin:qa_testlist_add_sublist_card'), {'child_id': self.child.pk}),
        ]
        self.slug_url = reverse('admin:qa_testlist_slug_available')

    def _grant(self, model, *codenames):
        ct = ContentType.objects.get_for_model(model)
        self.user.user_permissions.add(*Permission.objects.filter(content_type=ct, codename__in=codenames))

    def _status(self, method, url, data):
        return getattr(self.client, method)(url, data).status_code

    def _assert_builder_endpoints(self, expected):
        for name, method, url, data in self.builder_requests:
            with self.subTest(endpoint=name):
                self.assertEqual(self._status(method, url, data), expected)

    def test_staff_without_qa_permissions_forbidden(self):
        self._assert_builder_endpoints(403)
        self.assertEqual(self._status('get', self.slug_url, {'slug': 'anything'}), 403)

    def test_forbidden_search_lists_nothing(self):
        resp = self.client.get(reverse('admin:qa_testlist_search_tests'), {'q': 'perm'})
        self.assertNotIn('perm test', resp.content.decode())

    def test_add_testlist_allowed(self):
        self._grant(qa_models.TestList, 'add_testlist')
        self._assert_builder_endpoints(200)
        self.assertEqual(self._status('get', self.slug_url, {'slug': 'anything'}), 200)

    def test_change_testlist_allowed_but_not_save_as_slug_check(self):
        """The Save As dialog (and its slug check) is only offered to users who can add test lists."""
        self._grant(qa_models.TestList, 'change_testlist')
        self._assert_builder_endpoints(200)
        self.assertEqual(self._status('get', self.slug_url, {'slug': 'anything'}), 403)

    def test_view_testlist_allowed_for_read_only_page(self):
        self._grant(qa_models.TestList, 'view_testlist')
        self._assert_builder_endpoints(200)
        self.assertEqual(self._status('get', self.slug_url, {'slug': 'anything'}), 403)

    def test_test_permissions_open_only_the_description_preview(self):
        """The Test change form uses the description preview too, but not the builder's searches."""
        self._grant(qa_models.Test, 'add_test', 'change_test', 'view_test')
        statuses = {name: self._status(method, url, data) for name, method, url, data in self.builder_requests}
        self.assertEqual(statuses.pop('description preview'), 200)
        self.assertEqual(set(statuses.values()), {403})

    def test_view_test_alone_opens_the_description_preview(self):
        """The Test change page opens read-only with view permission, preview included."""
        self._grant(qa_models.Test, 'view_test')
        name, method, url, data = self.builder_requests[0]
        self.assertEqual(self._status(method, url, data), 200)
        self.assertEqual(self._status('get', reverse('admin:qa_testlist_search_tests'), {}), 403)

    def test_non_staff_permission_holder_still_redirected(self):
        """admin_view still applies on top: a non-staff user is redirected to the login page."""
        self._grant(qa_models.TestList, 'add_testlist')
        self.user.is_staff = False
        self.user.save()
        resp = self.client.get(reverse('admin:qa_testlist_search_tests'))
        self.assertEqual(resp.status_code, 302)


class TestModuleLevelLabelsAreLazy(TestCase):
    """Labels evaluated at import would stay in whatever language was active then."""

    def test_unit_test_info_form_labels_follow_active_language(self):
        expected = {
            'reference_value': ('New reference value', 'Nouvelle valeur de référence'),
            'reference_set_by': ('Set by', 'Défini par'),
        }
        for field, (english, french) in expected.items():
            with self.subTest(field=field):
                with translation.override('fr'):
                    self.assertEqual(str(qa_admin.UnitTestInfoForm().fields[field].label), french)
                with translation.override('en'):
                    self.assertEqual(str(qa_admin.UnitTestInfoForm().fields[field].label), english)

    def test_class_level_strings_are_lazy(self):
        base_fields = qa_admin.UnitTestInfoForm.base_fields
        lazy = [
            base_fields['reference_value'].label,
            base_fields['reference_set_by'].label,
            base_fields['reference_set'].label,
            base_fields['comment'].label,
            base_fields['comment'].help_text,
            qa_admin.ActiveUnitTestInfoFilter.title,
            *(name for name, opts in qa_admin.UnitTestInfoAdmin.fieldsets if name is not None),
            qa_admin.UnitTestInfoAdmin.history.short_description,
        ]
        for value in lazy:
            with self.subTest(value=str(value)):
                self.assertIsInstance(value, Promise)

    def test_unit_test_info_admin_strings_follow_active_language(self):
        with translation.override('fr'):
            self.assertEqual(str(qa_admin.ActiveUnitTestInfoFilter.title), "Affectations d'unités actives")
            names = [str(name) for name, opts in qa_admin.UnitTestInfoAdmin.fieldsets if name is not None]
        self.assertEqual(names, ['Référence et tolérance', 'Historique'])


class TestTestListFormRejectsBadPostedIds(TestCase):
    """The change form's whole-list checks skip ids that can't exist; the row's own field reports them.

    An id too large for the database is a 400 instead (OversizedIdMiddleware), with nothing changed.
    """

    def setUp(self):
        create_user(is_superuser=True, uname='user', pwd='pwd')
        self.client.login(username='user', password='pwd')
        self.tl = qa_utils.create_test_list(name='Posted ids')
        self.test = qa_utils.create_test(name='posted test')
        self.membership = qa_utils.create_test_list_membership(test_list=self.tl, test=self.test, order=0)
        self.child = qa_utils.create_test_list(name='Posted child')
        qa_utils.create_test_list_membership(test_list=self.child, test=qa_utils.create_test(name='child test'))
        self.sublist = qa_utils.create_sublist(parent_test_list=self.tl, child_test_list=self.child, order=1)
        self.url = reverse('admin:qa_testlist_change', args=(self.tl.pk,))

    def _post_data(self, **extra):
        data = {
            'name': self.tl.name,
            'slug': self.tl.slug,
            'description': '',
            'warning_message': '',
            'javascript': '',
            'attachment_set-TOTAL_FORMS': 0,
            'attachment_set-INITIAL_FORMS': 0,
            'attachment_set-MIN_NUM_FORMS': 0,
            'attachment_set-MAX_NUM_FORMS': 1000,
            'testlistmembership_set-TOTAL_FORMS': 1,
            'testlistmembership_set-INITIAL_FORMS': 1,
            'testlistmembership_set-MIN_NUM_FORMS': 0,
            'testlistmembership_set-MAX_NUM_FORMS': 1000,
            'testlistmembership_set-0-id': self.membership.pk,
            'testlistmembership_set-0-test_list': self.tl.pk,
            'testlistmembership_set-0-test': self.test.pk,
            'testlistmembership_set-0-order': 0,
            'children-TOTAL_FORMS': 1,
            'children-INITIAL_FORMS': 1,
            'children-MIN_NUM_FORMS': 0,
            'children-MAX_NUM_FORMS': 1000,
            'children-0-id': self.sublist.pk,
            'children-0-parent': self.tl.pk,
            'children-0-child': self.child.pk,
            'children-0-order': 1,
        }
        data.update(extra)
        return data

    def _assert_rerendered_with_error(self, field, value):
        resp = self.client.post(self.url, self._post_data(**{field: value}))
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.context['errors'])
        self.membership.refresh_from_db()
        self.sublist.refresh_from_db()
        self.assertEqual((self.membership.test_id, self.sublist.child_id), (self.test.pk, self.child.pk))

    def _assert_bad_request(self, field, value):
        resp = self.client.post(self.url, self._post_data(name='Renamed', **{field: value}))
        self.assertEqual(resp.status_code, 400)
        self.tl.refresh_from_db()
        self.membership.refresh_from_db()
        self.sublist.refresh_from_db()
        self.assertEqual(self.tl.name, 'Posted ids')
        self.assertEqual((self.membership.test_id, self.sublist.child_id), (self.test.pk, self.child.pk))

    def test_bad_test_ids(self):
        for bad in ('abc', '-1'):
            with self.subTest(test=bad):
                self._assert_rerendered_with_error('testlistmembership_set-0-test', bad)
        for huge in HUGE_IDS:
            with self.subTest(test=huge):
                self._assert_bad_request('testlistmembership_set-0-test', huge)

    def test_bad_child_ids(self):
        """Also re-renders the saved sublist row with its posted child, which must not be looked up."""
        for bad in ('abc', '-1'):
            with self.subTest(child=bad):
                self._assert_rerendered_with_error('children-0-child', bad)
        for huge in HUGE_IDS:
            with self.subTest(child=huge):
                self._assert_bad_request('children-0-child', huge)

    def test_save_as_with_oversized_source(self):
        """The Save As source is only used for the message; an id that can't exist is simply no source."""
        data = self._post_data(name='Posted ids copy', slug='posted-ids-copy', _saveasnew='1')
        data['_saveas_source'] = HUGE_IDS[1]
        resp = self.client.post(self.url, data)
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(qa_models.TestList.objects.filter(slug='posted-ids-copy').exists())


class TestCycleAndAssignmentPagesRejectOversizedIds(TestCase):
    """The cycle day builder and the unit assignment picker look ids up the same way."""

    def setUp(self):
        create_user(is_superuser=True, uname='user', pwd='pwd')
        self.client.login(username='user', password='pwd')
        self.tl = qa_utils.create_test_list(name='Cycle day')
        qa_utils.create_test_list_membership(test_list=self.tl, test=qa_utils.create_test(name='cycle test'))
        self.cycle = qa_utils.create_cycle(test_lists=[self.tl], name='Oversized cycle')
        self.tl_ct = ContentType.objects.get_for_model(qa_models.TestList)

    def test_cycle_add_row(self):
        url = reverse('admin:qa_testlistcycle_add_row')
        for huge in HUGE_IDS:
            with self.subTest(id=huge):
                # an unknown cycle is the add page; an unknown list is not found
                resp = self.client.get(url, {'test_list': self.tl.pk, 'index': 0, 'cycle': huge})
                self.assertEqual(resp.status_code, 200)
                self.assertEqual(self.client.get(url, {'test_list': huge, 'index': 0}).status_code, 404)

    def test_cycle_change_form_with_a_bad_day(self):
        """_cycle_rows reads each posted day's list id while re-rendering the form.

        A malformed id re-renders it with the row's error; one too large for the
        database is a 400 (OversizedIdMiddleware), with nothing changed.
        """
        prefix = 'testlistcyclemembership_set'
        membership = self.cycle.testlistcyclemembership_set.get()
        for bad in ('abc', *HUGE_IDS):
            with self.subTest(id=bad):
                data = {
                    'name': self.cycle.name,
                    'slug': self.cycle.slug,
                    'description': '',
                    'javascript': '',
                    'drop_down_label': 'Choose Day',
                    'day_option_text': 'day',
                    '%s-TOTAL_FORMS' % prefix: '1',
                    '%s-INITIAL_FORMS' % prefix: '1',
                    '%s-MIN_NUM_FORMS' % prefix: '0',
                    '%s-MAX_NUM_FORMS' % prefix: '1000',
                    '%s-0-id' % prefix: membership.pk,
                    '%s-0-cycle' % prefix: self.cycle.pk,
                    '%s-0-test_list' % prefix: bad,
                    '%s-0-order' % prefix: bad,
                    'attachment_set-TOTAL_FORMS': 0,
                    'attachment_set-INITIAL_FORMS': 0,
                    'attachment_set-MIN_NUM_FORMS': 0,
                    'attachment_set-MAX_NUM_FORMS': 1000,
                    '_save': 'Save',
                }
                resp = self.client.post(reverse('admin:qa_testlistcycle_change', args=(self.cycle.pk,)), data)
                if bad in HUGE_IDS:
                    self.assertEqual(resp.status_code, 400)
                else:
                    self.assertEqual(resp.status_code, 200)
                    self.assertTrue(resp.context['errors'])
                membership.refresh_from_db()
                self.assertEqual(membership.test_list_id, self.tl.pk)

    def test_assignment_picker(self):
        search = reverse('admin:qa_unittestcollection_search')
        preview = reverse('admin:qa_unittestcollection_preview')
        for huge in HUGE_IDS:
            with self.subTest(id=huge):
                # an unknown type is "choose a type first"; an unknown list previews nothing
                self.assertEqual(self.client.get(search, {'content_type': huge}).status_code, 400)
                self.assertEqual(self.client.get(preview, {'content_type': huge, 'object_id': 1}).status_code, 200)
                resp = self.client.get(preview, {'content_type': self.tl_ct.pk, 'object_id': huge})
                self.assertEqual(resp.status_code, 200)

    def test_assignment_form_with_bad_ids(self):
        """render_change_form looks up the posted type and list for the picker's preview.

        A malformed id re-renders the form with the field's error; one too large for
        the database is a 400 (OversizedIdMiddleware), and nothing is created.
        """
        unit = qa_utils.create_unit()
        freq = qa_utils.create_frequency()
        for field, bad in (('content_type', 'abc'), ('object_id', 'abc'), ('content_type', HUGE_IDS[1]),
                           ('object_id', HUGE_IDS[1])):
            with self.subTest(field=field, value=bad):
                data = {
                    'content_type': self.tl_ct.pk,
                    'object_id': self.tl.pk,
                    'unit': unit.pk,
                    'frequency': freq.pk,
                    'auto_schedule': 'on',
                    'active': 'on',
                    '_save': 'Save',
                }
                data[field] = bad
                resp = self.client.post(reverse('admin:qa_unittestcollection_add'), data)
                if bad in HUGE_IDS:
                    self.assertEqual(resp.status_code, 400)
                else:
                    self.assertEqual(resp.status_code, 200)
                    self.assertTrue(resp.context['errors'])
                self.assertFalse(qa_models.UnitTestCollection.objects.exists())
