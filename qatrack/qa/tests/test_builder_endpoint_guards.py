"""The Test List builder's helper endpoints: malformed ids."""

from django.test import TestCase
from django.urls import reverse

from qatrack.accounts.tests.utils import create_user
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
