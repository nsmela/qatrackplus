"""The Test List builder shows each row's own errors after a failed save.

The builder's rows have no visible inputs, so a row's errors are listed with the
formset's errors above the table (div.tl-formset-errors), under the row's name,
and the row is marked and points at them. A row whose test or sublist can't be
found can't be drawn: it is dropped from its formset (renumbering the others, so
the rows drawn always match TOTAL_FORMS), and the errors say so, naming the row
by its position. Posting the page again as drawn then saves.
"""

from bs4 import BeautifulSoup
from django.test import TestCase
from django.urls import reverse

from qatrack.accounts.tests.utils import create_user
from qatrack.qa import models
from qatrack.qa.tests import utils as qa_utils

MEMBERS = 'testlistmembership_set'
CHILDREN = 'children'
MISSING_ID = 987654


def _soup(resp):
    assert resp.status_code == 200, resp.status_code
    return BeautifulSoup(resp.content.decode(), 'html.parser')


def _management(prefix, total, initial=0):
    return {
        '%s-TOTAL_FORMS' % prefix: total,
        '%s-INITIAL_FORMS' % prefix: initial,
        '%s-MIN_NUM_FORMS' % prefix: 0,
        '%s-MAX_NUM_FORMS' % prefix: 1000,
    }


def _rows(soup, prefix):
    """The builder's rows of one formset, in page order."""
    return soup.select('#tl-tests-tbody > tr.tl-member-item[data-prefix="%s"]' % prefix)


def _total(soup, prefix):
    return int(soup.find(id='id_%s-TOTAL_FORMS' % prefix)['value'])


def _banner(soup, prefix):
    box = soup.find(id='tl-%s-errors' % prefix)
    assert box is not None, prefix
    assert box['role'] == 'alert'
    return box


def _form_data(soup):
    """What a browser would post from the change form as drawn (no JavaScript run)."""
    form = soup.find('form', id='testlist_form')
    data = {}
    for el in form.find_all(['input', 'textarea', 'select']):
        name = el.get('name')
        if not name or el.get('type') in ('submit', 'button', 'file') or el.has_attr('disabled'):
            continue
        if el.name == 'textarea':
            data[name] = el.get_text()
        elif el.name == 'select':
            opt = el.find('option', selected=True) or el.find('option')
            data[name] = opt.get('value', '') if opt else ''
        elif el.get('type') == 'checkbox':
            if el.has_attr('checked'):
                data[name] = el.get('value', 'on')
        else:
            data[name] = el.get('value', '')
    return data


class BuilderRowErrorsMixin:
    def setUp(self):
        create_user(is_superuser=True, uname='super', pwd='pwd')
        self.client.login(username='super', password='pwd')
        self.a = qa_utils.create_test(name='Output A')
        self.b = qa_utils.create_test(name='Output B')
        self.c = qa_utils.create_test(name='Output C')
        self.child = qa_utils.create_test_list(name='Imaging')
        qa_utils.create_test_list_membership(test_list=self.child, test=qa_utils.create_test(name='Contrast'))

    def _details(self, name='New List', slug='new-list'):
        data = {'name': name, 'slug': slug, 'description': '', 'warning_message': '', 'javascript': ''}
        data.update(_management('attachment_set', 0))
        return data

    def assert_rows_match_total(self, soup):
        for prefix in (MEMBERS, CHILDREN):
            rows = _rows(soup, prefix)
            assert len(rows) == _total(soup, prefix), prefix
            # contiguous: row n holds the inputs of form n, and only those
            for i, row in enumerate(rows):
                assert row['data-index'] == str(i)
                names = {el['name'] for el in row.find_all('input') if el.get('name', '').startswith(prefix + '-')}
                assert {n.split('-')[1] for n in names} == {str(i)}, (prefix, i, names)

    def assert_marked(self, soup, row, prefix, *texts):
        """The row is marked and described by its entries in the formset errors."""
        assert 'tl-row-has-errors' in row['class']
        assert row['aria-invalid'] == 'true'
        banner = _banner(soup, prefix)
        entries = [banner.find(id=i) for i in row['aria-describedby'].split()]
        assert all(e is not None and e.name == 'li' for e in entries)
        joined = ' | '.join(e.get_text(' ', strip=True) for e in entries)
        for text in texts:
            assert text in joined, joined

    def assert_unmarked(self, row):
        assert 'tl-row-has-errors' not in row['class']
        assert not row.has_attr('aria-invalid') and not row.has_attr('aria-describedby')


class TestBuilderRowErrorsAdd(BuilderRowErrorsMixin, TestCase):
    """The Add Test List page."""

    def _post(self, members=(), children=(), **extra):
        data = self._details()
        data.update(_management(MEMBERS, len(members)))
        for i, row in enumerate(members):
            for key, value in row.items():
                data['%s-%d-%s' % (MEMBERS, i, key)] = value
        data.update(_management(CHILDREN, len(children)))
        for i, row in enumerate(children):
            for key, value in row.items():
                data['%s-%d-%s' % (CHILDREN, i, key)] = value
        data.update(extra)
        return self.client.post(reverse('admin:qa_testlist_add'), data)

    def test_nonexistent_test_row_is_removed_and_announced(self):
        soup = _soup(
            self._post(
                members=[
                    {'test': self.a.pk, 'order': 0},
                    {'test': MISSING_ID, 'order': 1},
                    {'test': self.b.pk, 'order': 2},
                ]
            )
        )
        assert soup.select_one('.errornote')
        self.assert_rows_match_total(soup)
        rows = _rows(soup, MEMBERS)
        assert [r['data-test-id'] for r in rows] == [str(self.a.pk), str(self.b.pk)]
        assert _total(soup, MEMBERS) == 2
        # the row after it moved up to index 1, inputs and all
        assert rows[1].find('input', attrs={'name': '%s-1-test' % MEMBERS})['value'] == str(self.b.pk)
        assert rows[1].find('input', attrs={'name': '%s-1-order' % MEMBERS})['value'] == '2'
        text = _banner(soup, MEMBERS).get_text(' ', strip=True)
        assert 'Row 2: no test with ID %d could be found, so that row was removed.' % MISSING_ID in text
        assert str(MISSING_ID) not in str(soup.find(id='tl-tests-tbody'))
        for row in rows:
            self.assert_unmarked(row)

    def test_nonexistent_sublist_row_is_removed_and_announced(self):
        soup = _soup(
            self._post(
                members=[{'test': self.a.pk, 'order': 0}],
                children=[{'child': MISSING_ID, 'order': 1}, {'child': self.child.pk, 'order': 2}],
            )
        )
        self.assert_rows_match_total(soup)
        (row,) = _rows(soup, CHILDREN)
        assert row['data-child-id'] == str(self.child.pk)
        assert row.find('input', attrs={'name': '%s-0-child' % CHILDREN})['value'] == str(self.child.pk)
        text = _banner(soup, CHILDREN).get_text(' ', strip=True)
        assert (
            'Row 2: no test list with ID %d could be found to use as a sublist, so that row was removed.' % MISSING_ID
        ) in text

    def test_same_test_twice(self):
        soup = _soup(self._post(members=[{'test': self.a.pk, 'order': 0}, {'test': self.a.pk, 'order': 1}]))
        self.assert_rows_match_total(soup)
        rows = _rows(soup, MEMBERS)
        assert [r['data-test-id'] for r in rows] == [str(self.a.pk)] * 2
        # TestListAdminForm.clean reports it for the whole form, at the top; no row is singled out
        assert self.a.slug in soup.select_one('#testlist_form ul.errorlist.nonfield').get_text()
        assert not soup.select('.tl-row-has-errors')

    def test_sublist_with_sublists_keeps_its_banner_and_row(self):
        nested = qa_utils.create_test_list(name='Has A Sublist')
        qa_utils.create_sublist(parent_test_list=nested, child_test_list=qa_utils.create_test_list(name='Inner'))
        soup = _soup(
            self._post(
                members=[{'test': self.a.pk, 'order': 0}],
                children=[{'child': nested.pk, 'order': 1}],
            )
        )
        self.assert_rows_match_total(soup)
        assert 'Test Lists can not be nested' in _banner(soup, CHILDREN).get_text()
        (row,) = _rows(soup, CHILDREN)
        assert row['data-child-id'] == str(nested.pk)
        # a formset error isn't one row's
        assert not soup.select('.tl-row-has-errors, .tl-row-errorlist')

    def test_invalid_order_is_listed_under_the_test_name(self):
        soup = _soup(self._post(members=[{'test': self.a.pk, 'order': 0}, {'test': self.b.pk, 'order': 'abc'}]))
        self.assert_rows_match_total(soup)
        good, bad = _rows(soup, MEMBERS)
        self.assert_unmarked(good)
        assert bad['data-test-id'] == str(self.b.pk)
        self.assert_marked(soup, bad, MEMBERS, 'Output B (Order): Enter a whole number.')

    def test_invalid_sublist_order_is_listed_under_the_sublist_name(self):
        soup = _soup(self._post(children=[{'child': self.child.pk, 'order': 'x'}]))
        self.assert_rows_match_total(soup)
        (row,) = _rows(soup, CHILDREN)
        self.assert_marked(soup, row, CHILDREN, 'Sublist Imaging (Order): Enter a whole number.')
        # the sublist's own (read-only) tests are drawn as before
        assert [r['data-test-id'] for r in row.select('tr.tl-sublist-test-row')] == [
            str(t.pk) for t in self.child.ordered_tests()
        ]

    def test_mix_of_good_and_bad_rows_then_a_corrected_save(self):
        soup = _soup(
            self._post(
                members=[
                    {'test': self.a.pk, 'order': 0},
                    {'test': MISSING_ID, 'order': 3},
                    {'test': self.b.pk, 'order': 'abc'},
                    {'test': self.c.pk, 'order': 4},
                ],
                children=[{'child': self.child.pk, 'order': 1}],
            )
        )
        self.assert_rows_match_total(soup)
        rows = _rows(soup, MEMBERS)
        assert [r['data-test-id'] for r in rows] == [str(self.a.pk), str(self.b.pk), str(self.c.pk)]
        assert [r['data-order'] for r in rows] == ['0', 'abc', '4']
        assert soup.select('#tl-tests-tbody > tr.tl-row-has-errors') == [rows[1]]
        self.assert_marked(soup, rows[1], MEMBERS, 'Output B (Order): Enter a whole number.')
        (sub,) = _rows(soup, CHILDREN)
        assert sub['data-child-id'] == str(self.child.pk) and sub['data-order'] == '1'
        # positions as the builder orders the rows: A 0, Imaging 1, missing 3, C 4, B (not a number) last
        assert 'Row 3: no test with ID %d' % MISSING_ID in _banner(soup, MEMBERS).get_text(' ', strip=True)

        # the user fixes the order (in a browser syncOrder() renumbers on load) and saves again
        data = _form_data(soup)
        assert data['%s-TOTAL_FORMS' % MEMBERS] == '3'
        data['%s-1-order' % MEMBERS] = '2'
        data['_save'] = 'Save'
        resp = self.client.post(reverse('admin:qa_testlist_add'), data)
        assert resp.status_code == 302, _soup(resp).select('.errorlist')
        tl = models.TestList.objects.get(slug='new-list')
        assert list(tl.testlistmembership_set.order_by('order').values_list('test_id', 'order')) == [
            (self.a.pk, 0),
            (self.b.pk, 2),
            (self.c.pk, 4),
        ]
        assert list(tl.children.values_list('child_id', 'order')) == [(self.child.pk, 1)]

    def test_removed_and_blank_rows_are_dropped_without_a_message(self):
        """A new row removed before saving, or a blank one, is never drawn; it goes quietly."""
        soup = _soup(
            self._post(
                members=[
                    {'test': self.b.pk, 'order': '', 'DELETE': 'on'},
                    {'test': '', 'order': ''},
                    {'test': self.a.pk, 'order': 0},
                ],
                name='',
            )
        )
        self.assert_rows_match_total(soup)
        (row,) = _rows(soup, MEMBERS)
        assert row['data-test-id'] == str(self.a.pk)
        assert soup.find(id='tl-%s-errors' % MEMBERS) is None

    def test_reposting_the_page_as_drawn_saves(self):
        soup = _soup(self._post(members=[{'test': self.a.pk, 'order': 0}, {'test': MISSING_ID, 'order': 1}]))
        data = _form_data(soup)
        data['_save'] = 'Save'
        resp = self.client.post(reverse('admin:qa_testlist_add'), data)
        assert resp.status_code == 302, _soup(resp).select('.errorlist')
        tl = models.TestList.objects.get(slug='new-list')
        assert list(tl.testlistmembership_set.values_list('test_id', flat=True)) == [self.a.pk]

    def test_add_page_has_no_blank_rows(self):
        soup = _soup(self.client.get(reverse('admin:qa_testlist_add')))
        self.assert_rows_match_total(soup)
        assert _total(soup, MEMBERS) == 0 and _total(soup, CHILDREN) == 0


class TestBuilderRowErrorsChange(BuilderRowErrorsMixin, TestCase):
    """The Edit Test List page: saved rows (INITIAL_FORMS) and new ones."""

    def setUp(self):
        super().setUp()
        self.tl = qa_utils.create_test_list(name='Daily')
        self.tl.slug = 'daily'
        self.tl.save()
        self.ma = qa_utils.create_test_list_membership(test_list=self.tl, test=self.a, order=0)
        self.mb = qa_utils.create_test_list_membership(test_list=self.tl, test=self.b, order=1)
        self.url = reverse('admin:qa_testlist_change', args=(self.tl.pk,))

    def _saved_rows(self):
        data = self._details(name='Daily', slug='daily')
        data.update(_management(MEMBERS, 2, 2))
        for i, m in enumerate((self.ma, self.mb)):
            data.update(
                {
                    '%s-%d-id' % (MEMBERS, i): m.pk,
                    '%s-%d-test_list' % (MEMBERS, i): self.tl.pk,
                    '%s-%d-test' % (MEMBERS, i): m.test_id,
                    '%s-%d-order' % (MEMBERS, i): m.order,
                }
            )
        data.update(_management(CHILDREN, 0))
        return data

    def test_get_rows_match_total(self):
        soup = _soup(self.client.get(self.url))
        self.assert_rows_match_total(soup)
        assert soup.find(id='id_%s-INITIAL_FORMS' % MEMBERS)['value'] == '2'
        assert _total(soup, MEMBERS) == 2
        assert not soup.select('.tl-row-has-errors')

    def test_new_nonexistent_test_after_saved_rows(self):
        data = self._saved_rows()
        data['%s-TOTAL_FORMS' % MEMBERS] = 4
        data['%s-2-test' % MEMBERS] = MISSING_ID
        data['%s-2-order' % MEMBERS] = 2
        data['%s-3-test' % MEMBERS] = self.c.pk
        data['%s-3-order' % MEMBERS] = 3
        soup = _soup(self.client.post(self.url, data))
        self.assert_rows_match_total(soup)
        assert soup.find(id='id_%s-INITIAL_FORMS' % MEMBERS)['value'] == '2'
        a, b, c = _rows(soup, MEMBERS)
        assert a.find('input', attrs={'name': '%s-0-id' % MEMBERS})['value'] == str(self.ma.pk)
        assert b.find('input', attrs={'name': '%s-1-id' % MEMBERS})['value'] == str(self.mb.pk)
        assert c['data-test-id'] == str(self.c.pk)
        assert c.find('input', attrs={'name': '%s-2-id' % MEMBERS}).get('value', '') == ''
        assert 'Row 3: no test with ID %d' % MISSING_ID in _banner(soup, MEMBERS).get_text(' ', strip=True)

        data = _form_data(soup)
        data['_save'] = 'Save'
        resp = self.client.post(self.url, data)
        assert resp.status_code == 302, _soup(resp).select('.errorlist')
        assert sorted(self.tl.testlistmembership_set.values_list('test_id', flat=True)) == sorted(
            [self.a.pk, self.b.pk, self.c.pk]
        )

    def test_invalid_order_on_saved_row_then_corrected(self):
        data = self._saved_rows()
        data['%s-1-order' % MEMBERS] = 'abc'
        data.update(_management(CHILDREN, 1))
        data['%s-0-child' % CHILDREN] = self.child.pk
        data['%s-0-order' % CHILDREN] = 2
        soup = _soup(self.client.post(self.url, data))
        self.assert_rows_match_total(soup)
        a, b = _rows(soup, MEMBERS)
        self.assert_unmarked(a)
        self.assert_marked(soup, b, MEMBERS, 'Output B (Order): Enter a whole number.')
        data = _form_data(soup)
        data['%s-1-order' % MEMBERS] = '1'
        data['_save'] = 'Save'
        resp = self.client.post(self.url, data)
        assert resp.status_code == 302, _soup(resp).select('.errorlist')
        assert self.tl.testlistmembership_set.get(test=self.b).order == 1
        assert list(self.tl.children.values_list('child_id', flat=True)) == [self.child.pk]

    def test_new_nonexistent_sublist_on_change_page(self):
        data = self._saved_rows()
        data.update(_management(CHILDREN, 2))
        data['%s-0-child' % CHILDREN] = MISSING_ID
        data['%s-0-order' % CHILDREN] = 2
        data['%s-1-child' % CHILDREN] = self.child.pk
        data['%s-1-order' % CHILDREN] = 3
        soup = _soup(self.client.post(self.url, data))
        self.assert_rows_match_total(soup)
        (row,) = _rows(soup, CHILDREN)
        assert row['data-child-id'] == str(self.child.pk)
        self.assert_unmarked(row)
        assert 'Row 3: no test list with ID %d' % MISSING_ID in _banner(soup, CHILDREN).get_text(' ', strip=True)
