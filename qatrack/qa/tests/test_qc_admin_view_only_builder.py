"""The Test and Test List change forms for view-only users.

- A user who may only view a test or test list sees "View …" and a Back button, as
  the other QC admin pages do (admin/qa/change_form.html), and no save buttons.
"""

from bs4 import BeautifulSoup
from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse

from qatrack.accounts.tests.utils import create_user
from qatrack.qa.tests import utils as qa_utils


def _soup(resp):
    assert resp.status_code == 200
    return BeautifulSoup(resp.content.decode(), 'html.parser')


def _login(client, uname, *codenames):
    user = create_user(is_superuser=False, uname=uname, pwd='pwd')
    user.user_permissions.add(*Permission.objects.filter(content_type__app_label='qa', codename__in=codenames))
    client.logout()
    client.login(username=uname, password='pwd')
    return user


TL_VIEW = ['view_testlist', 'view_testlistmembership', 'view_sublist', 'view_test']
TL_CHANGE = TL_VIEW + [
    'change_testlist',
    'add_testlist',
    'add_testlistmembership',
    'change_testlistmembership',
    'delete_testlistmembership',
    'add_sublist',
    'change_sublist',
    'delete_sublist',
]


class TestTestListViewOnly(TestCase):
    def setUp(self):
        self.tl = qa_utils.create_test_list(name='Daily Linac QC')
        qa_utils.create_test_list_membership(test_list=self.tl, test=qa_utils.create_test(name='Output'))
        self.url = reverse('admin:qa_testlist_change', args=(self.tl.pk,))

    def test_view_only_user_sees_view_and_back(self):
        _login(self.client, 'viewer', *TL_VIEW)
        soup = _soup(self.client.get(self.url))
        assert soup.title.get_text().startswith('Daily Linac QC | View Test List |')
        assert soup.select_one('h1.tl-header-title').get_text(' ', strip=True).startswith('View Test List')
        assert 'Edit Test List' not in soup.get_text()
        assert soup.find(id='tl-cancel-btn').get_text(strip=True) == 'Back'
        assert '› View ›' in soup.select_one('.breadcrumbs').get_text(' ', strip=True)

    def test_view_only_user_gets_no_save_or_add_buttons(self):
        _login(self.client, 'viewer', *TL_VIEW, 'add_testlist')
        soup = _soup(self.client.get(self.url))
        assert not soup.select('.tl-header-actions button[type=submit]')
        # Save As… copies the form's values, and a view-only page has no inputs for them
        assert not soup.find(id='tl-saveas-open-btn')
        assert not soup.find(id='tl-saveas-modal')
        assert not soup.find(id='tl-header-add-test-btn')
        assert not soup.find(id='tl-header-add-sublist-btn')

    def test_user_who_can_change_still_sees_edit_and_cancel(self):
        _login(self.client, 'editor', *TL_CHANGE)
        soup = _soup(self.client.get(self.url))
        assert soup.title.get_text().startswith('Daily Linac QC | Edit Test List |')
        assert soup.select_one('h1.tl-header-title').get_text(' ', strip=True).startswith('Edit Test List')
        assert soup.find(id='tl-cancel-btn').get_text(strip=True) == 'Cancel'
        assert soup.select('.tl-header-actions button[name=_save]')
        assert soup.find(id='tl-saveas-open-btn')
        assert soup.find(id='tl-header-add-test-btn')
        assert soup.find(id='tl-header-add-sublist-btn')


class TestTestViewOnly(TestCase):
    def setUp(self):
        self.test = qa_utils.create_test(name='Output')
        self.url = reverse('admin:qa_test_change', args=(self.test.pk,))

    def test_view_only_user_sees_view_and_back(self):
        _login(self.client, 'viewer', 'view_test')
        soup = _soup(self.client.get(self.url))
        assert soup.title.get_text().startswith('Output | View Test |')
        assert soup.select_one('h1.tl-header-title').get_text(' ', strip=True).startswith('View Test')
        assert 'Edit Test' not in soup.get_text()
        assert soup.find(id='tst-cancel-btn').get_text(strip=True) == 'Back'
        assert not soup.select('.tl-header-actions button[type=submit]')

    def test_user_who_can_change_still_sees_edit_and_cancel(self):
        _login(self.client, 'editor', 'view_test', 'change_test')
        soup = _soup(self.client.get(self.url))
        assert soup.title.get_text().startswith('Output | Edit Test |')
        assert soup.select_one('h1.tl-header-title').get_text(' ', strip=True).startswith('Edit Test')
        assert soup.find(id='tst-cancel-btn').get_text(strip=True) == 'Cancel'
        assert soup.select('.tl-header-actions button[name=_save]')
