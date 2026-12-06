"""The Test List builder's helper endpoints: malformed ids, permissions, and lazy form labels."""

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
        ]
        for value in lazy:
            with self.subTest(value=str(value)):
                self.assertIsInstance(value, Promise)

    def test_unit_test_info_admin_strings_follow_active_language(self):
        with translation.override('fr'):
            self.assertEqual(str(qa_admin.ActiveUnitTestInfoFilter.title), "Affectations d'unités actives")
            names = [str(name) for name, opts in qa_admin.UnitTestInfoAdmin.fieldsets if name is not None]
        self.assertEqual(names, ['Référence et tolérance', 'Historique'])
