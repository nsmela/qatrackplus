"""The Test List builder shows each row's own errors after a failed save.

The builder's rows have no visible inputs, so a row's errors are listed with the
formset's errors above the table (div.tl-formset-errors), under the row's name,
and the row is marked and points at them. A row whose test or sublist can't be
found isn't drawn (nor are its inputs), and its entry says so, naming the row by
its position. TOTAL_FORMS is left as posted: posting the page again as drawn
leaves the missing index out, which Django skips as a blank row, and saves.
"""

from unittest import mock

from bs4 import BeautifulSoup
from django.contrib import admin as django_admin
from django.contrib.auth import get_user_model
from django.contrib.messages.storage.fallback import FallbackStorage
from django.test import RequestFactory, TestCase
from django.urls import reverse

from qatrack.accounts.tests.utils import create_user
from qatrack.qa import models
from qatrack.qa.tests import utils as qa_utils

MEMBERS = 'testlistmembership_set'
CHILDREN = 'children'
MISSING_ID = 987654
STALE = 'This test list was changed somewhere else after this page was loaded'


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


def _banner_text(soup, prefix):
    return _banner(soup, prefix).get_text(' ', strip=True)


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

    def assert_drawn(self, soup, prefix, indexes):
        """Exactly the forms at ``indexes`` are drawn, each with only its own inputs; nothing
        is emitted for an undrawn form."""
        rows = _rows(soup, prefix)
        assert [int(r['data-index']) for r in rows] == list(indexes), prefix
        tbody = soup.find(id='tl-tests-tbody')
        posted = {
            int(el['name'].split('-')[1])
            for el in tbody.find_all('input')
            if el.get('name', '').startswith(prefix + '-')
        }
        assert posted == set(indexes), (prefix, posted)
        for row in rows:
            names = {el['name'] for el in row.find_all('input') if el.get('name', '').startswith(prefix + '-')}
            assert {n.split('-')[1] for n in names} == {row['data-index']}, names
        return rows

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

    def assert_error_count_matches(self, resp, soup):
        """The count behind "Please correct the error(s) below." is what the page lists."""
        shown = len(soup.select('#testlist_form .errorlist li'))
        assert len(resp.context['errors']) == shown, (list(resp.context['errors']), shown)

    def assert_ids_unique(self, soup):
        for el in soup.find_all(attrs={'aria-describedby': True}):
            for i in el['aria-describedby'].split():
                assert len(soup.find_all(id=i)) == 1, i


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

    def _repost(self, soup, **changes):
        data = _form_data(soup)
        data.update(changes)
        data['_save'] = 'Save'
        resp = self.client.post(reverse('admin:qa_testlist_add'), data)
        assert resp.status_code == 302, _soup(resp).select('.errorlist')
        return models.TestList.objects.get(slug='new-list')

    def test_nonexistent_test_row_is_not_drawn_and_announced(self):
        resp = self._post(
            members=[
                {'test': self.a.pk, 'order': 0},
                {'test': MISSING_ID, 'order': 1},
                {'test': self.b.pk, 'order': 2},
            ]
        )
        soup = _soup(resp)
        assert soup.select_one('.errornote')
        rows = self.assert_drawn(soup, MEMBERS, [0, 2])
        assert [r['data-test-id'] for r in rows] == [str(self.a.pk), str(self.b.pk)]
        assert _total(soup, MEMBERS) == 3  # as posted: the undrawn index is skipped on save
        assert 'Row 2: no test with ID %d could be found, so that row was removed.' % MISSING_ID in _banner_text(
            soup, MEMBERS
        )
        assert str(MISSING_ID) not in str(soup.find(id='tl-tests-tbody'))
        for row in rows:
            self.assert_unmarked(row)
        self.assert_error_count_matches(resp, soup)

        tl = self._repost(soup)
        assert list(tl.testlistmembership_set.order_by('order').values_list('test_id', 'order')) == [
            (self.a.pk, 0),
            (self.b.pk, 2),
        ]

    def test_nonexistent_sublist_row_is_not_drawn_and_announced(self):
        resp = self._post(
            members=[{'test': self.a.pk, 'order': 0}],
            children=[{'child': MISSING_ID, 'order': 1}, {'child': self.child.pk, 'order': 2}],
        )
        soup = _soup(resp)
        (row,) = self.assert_drawn(soup, CHILDREN, [1])
        assert row['data-child-id'] == str(self.child.pk)
        assert (
            'Row 2: no test list with ID %d could be found to use as a sublist, so that row was removed.' % MISSING_ID
        ) in _banner_text(soup, CHILDREN)
        self.assert_error_count_matches(resp, soup)
        tl = self._repost(soup)
        assert list(tl.children.values_list('child_id', 'order')) == [(self.child.pk, 2)]

    def test_same_test_twice(self):
        resp = self._post(members=[{'test': self.a.pk, 'order': 0}, {'test': self.a.pk, 'order': 1}])
        soup = _soup(resp)
        rows = self.assert_drawn(soup, MEMBERS, [0, 1])
        assert [r['data-test-id'] for r in rows] == [str(self.a.pk)] * 2
        # TestListAdminForm.clean reports it for the whole form, at the top; no row is singled out
        assert self.a.slug in soup.select_one('#testlist_form ul.errorlist.nonfield').get_text()
        assert not soup.select('.tl-row-has-errors')
        assert soup.find(id='tl-%s-errors' % MEMBERS) is None

    def test_sublist_with_sublists_keeps_its_banner_and_row(self):
        nested = qa_utils.create_test_list(name='Has A Sublist')
        qa_utils.create_sublist(parent_test_list=nested, child_test_list=qa_utils.create_test_list(name='Inner'))
        resp = self._post(
            members=[{'test': self.a.pk, 'order': 0}],
            children=[{'child': nested.pk, 'order': 1}],
        )
        soup = _soup(resp)
        (row,) = self.assert_drawn(soup, CHILDREN, [0])
        assert 'Test Lists can not be nested' in _banner_text(soup, CHILDREN)
        assert row['data-child-id'] == str(nested.pk)
        # a formset error isn't one row's
        assert not soup.select('.tl-row-has-errors, .tl-row-errorlist')
        self.assert_error_count_matches(resp, soup)

    def test_invalid_order_is_listed_under_the_test_name(self):
        resp = self._post(members=[{'test': self.a.pk, 'order': 0}, {'test': self.b.pk, 'order': 'abc'}])
        soup = _soup(resp)
        good, bad = self.assert_drawn(soup, MEMBERS, [0, 1])
        self.assert_unmarked(good)
        assert bad['data-test-id'] == str(self.b.pk)
        self.assert_marked(soup, bad, MEMBERS, 'Output B (Order): Enter a whole number.')
        self.assert_error_count_matches(resp, soup)

    def test_invalid_sublist_order_is_listed_under_the_sublist_name(self):
        soup = _soup(self._post(children=[{'child': self.child.pk, 'order': 'x'}]))
        (row,) = self.assert_drawn(soup, CHILDREN, [0])
        self.assert_marked(soup, row, CHILDREN, 'Sublist Imaging (Order): Enter a whole number.')
        # the sublist's own (read-only) tests are drawn as before
        assert [r['data-test-id'] for r in row.select('tr.tl-sublist-test-row')] == [
            str(t.pk) for t in self.child.ordered_tests()
        ]

    def test_mix_of_good_and_bad_rows_then_a_corrected_save(self):
        resp = self._post(
            members=[
                {'test': self.a.pk, 'order': 0},
                {'test': MISSING_ID, 'order': 3},
                {'test': self.b.pk, 'order': 'abc'},
                {'test': self.c.pk, 'order': 4},
            ],
            children=[{'child': self.child.pk, 'order': 1}],
        )
        soup = _soup(resp)
        rows = self.assert_drawn(soup, MEMBERS, [0, 2, 3])
        assert [r['data-test-id'] for r in rows] == [str(self.a.pk), str(self.b.pk), str(self.c.pk)]
        assert [r['data-order'] for r in rows] == ['0', 'abc', '4']
        assert soup.select('#tl-tests-tbody > tr.tl-row-has-errors') == [rows[1]]
        self.assert_marked(soup, rows[1], MEMBERS, 'Output B (Order): Enter a whole number.')
        (sub,) = self.assert_drawn(soup, CHILDREN, [0])
        assert sub['data-child-id'] == str(self.child.pk) and sub['data-order'] == '1'
        # positions as the builder orders the rows: A 0, Imaging 1, missing 3, C 4, B (not a number) last
        assert 'Row 3: no test with ID %d' % MISSING_ID in _banner_text(soup, MEMBERS)
        self.assert_error_count_matches(resp, soup)

        # the user fixes the order (in a browser syncOrder() renumbers on load) and saves again
        tl = self._repost(soup, **{'%s-2-order' % MEMBERS: '2'})
        assert list(tl.testlistmembership_set.order_by('order').values_list('test_id', 'order')) == [
            (self.a.pk, 0),
            (self.b.pk, 2),
            (self.c.pk, 4),
        ]
        assert list(tl.children.values_list('child_id', 'order')) == [(self.child.pk, 1)]

    def test_removed_and_blank_rows_are_not_drawn_or_reported(self):
        """A new row removed before saving, or a blank one, is never drawn and has nothing to report."""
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
        (row,) = self.assert_drawn(soup, MEMBERS, [2])
        assert row['data-test-id'] == str(self.a.pk)
        assert soup.find(id='tl-%s-errors' % MEMBERS) is None

    def test_huge_posted_id_is_shortened_in_the_message(self):
        soup = _soup(self._post(members=[{'test': 'x' * 5000, 'order': 0}, {'test': '9' * 400, 'order': 1}]))
        text = _banner_text(soup, MEMBERS)
        assert len(text) < 400, len(text)
        assert 'x' * 100 not in text and '9' * 100 not in text
        assert 'Row 1: no test with ID xxxx' in text

    def test_escaping(self):
        evil = qa_utils.create_test(name='<script>alert(1)</script>')
        evil_list = qa_utils.create_test_list(name='<img src=x onerror=alert(2)>')
        resp = self._post(
            members=[{'test': evil.pk, 'order': 'abc'}, {'test': '<b>bold</b>"\'&', 'order': 1}],
            children=[{'child': evil_list.pk, 'order': 'x'}, {'child': '<i>9</i>', 'order': 3}],
        )
        html = resp.content.decode()
        soup = _soup(resp)
        for raw in ('<script>alert(1)</script>', '<b>bold</b>', '<i>9</i>', '<img src=x onerror=alert(2)>'):
            assert raw not in html, raw
        # ...but shown as text
        assert '<script>alert(1)</script> (Order)' in _banner_text(soup, MEMBERS)
        assert 'no test with ID <b>bold</b>' in _banner_text(soup, MEMBERS)
        assert 'Sublist <img src=x onerror=alert(2)> (Order)' in _banner_text(soup, CHILDREN)
        assert 'no test list with ID <i>9</i>' in _banner_text(soup, CHILDREN)

    def test_main_form_invalid_formsets_valid_shows_no_banner(self):
        soup = _soup(self._post(members=[{'test': self.a.pk, 'order': 0}], name=''))
        self.assert_drawn(soup, MEMBERS, [0])
        assert soup.find(id='tl-%s-errors' % MEMBERS) is None
        assert soup.find(id='tl-%s-errors' % CHILDREN) is None
        assert not soup.select('.tl-row-has-errors')

    def test_old_page_with_spare_blank_row_still_saves(self):
        """A page loaded before the card inlines lost their spare row: blank index 0, TOTAL one ahead."""
        data = self._details()
        data.update(_management(MEMBERS, 2))
        data.update(
            {
                MEMBERS + '-0-id': '',
                MEMBERS + '-0-test': '',
                MEMBERS + '-0-order': '',
                MEMBERS + '-1-test': self.a.pk,
                MEMBERS + '-1-order': 0,
            }
        )
        data.update(_management(CHILDREN, 1))
        data['_save'] = 'Save'
        resp = self.client.post(reverse('admin:qa_testlist_add'), data)
        assert resp.status_code == 302
        tl = models.TestList.objects.get(slug='new-list')
        assert list(tl.testlistmembership_set.values_list('test_id', flat=True)) == [self.a.pk]

    def test_add_page_has_no_blank_rows(self):
        soup = _soup(self.client.get(reverse('admin:qa_testlist_add')))
        assert _total(soup, MEMBERS) == 0 and _total(soup, CHILDREN) == 0
        assert not _rows(soup, MEMBERS) and not _rows(soup, CHILDREN)


class TestBuilderRowErrorsChange(BuilderRowErrorsMixin, TestCase):
    """The Edit Test List page: saved rows (INITIAL_FORMS) and new ones."""

    def setUp(self):
        super().setUp()
        self.tl = qa_utils.create_test_list(name='Daily')
        self.tl.slug = 'daily'
        self.tl.save()
        self.ma = qa_utils.create_test_list_membership(test_list=self.tl, test=self.a, order=0)
        self.mb = qa_utils.create_test_list_membership(test_list=self.tl, test=self.b, order=1)
        self.sub = qa_utils.create_sublist(parent_test_list=self.tl, child_test_list=self.child, order=2)
        self.url = reverse('admin:qa_testlist_change', args=(self.tl.pk,))

    def _saved_rows(self, name='Daily'):
        data = self._details(name=name, slug='daily')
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
        data.update(_management(CHILDREN, 1, 1))
        data.update(
            {
                CHILDREN + '-0-id': self.sub.pk,
                CHILDREN + '-0-parent': self.tl.pk,
                CHILDREN + '-0-child': self.child.pk,
                CHILDREN + '-0-order': 2,
            }
        )
        return data

    def _snapshot(self):
        return (
            sorted(self.tl.testlistmembership_set.values_list('pk', 'test_id', 'order')),
            sorted(self.tl.children.values_list('pk', 'child_id', 'order', 'outline')),
        )

    def _repost(self, soup, **changes):
        data = _form_data(soup)
        data.update(changes)
        data['_save'] = 'Save'
        return self.client.post(self.url, data)

    def test_get_rows_match_total(self):
        soup = _soup(self.client.get(self.url))
        self.assert_drawn(soup, MEMBERS, [0, 1])
        self.assert_drawn(soup, CHILDREN, [0])
        assert soup.find(id='id_%s-INITIAL_FORMS' % MEMBERS)['value'] == '2'
        assert _total(soup, MEMBERS) == 2 and _total(soup, CHILDREN) == 1
        assert not soup.select('.tl-row-has-errors')

    def test_new_nonexistent_test_after_saved_rows(self):
        data = self._saved_rows()
        data['%s-TOTAL_FORMS' % MEMBERS] = 4
        data['%s-2-test' % MEMBERS] = MISSING_ID
        data['%s-2-order' % MEMBERS] = 3
        data['%s-3-test' % MEMBERS] = self.c.pk
        data['%s-3-order' % MEMBERS] = 4
        resp = self.client.post(self.url, data)
        soup = _soup(resp)
        a, b, c = self.assert_drawn(soup, MEMBERS, [0, 1, 3])
        assert soup.find(id='id_%s-INITIAL_FORMS' % MEMBERS)['value'] == '2'
        assert a.find('input', attrs={'name': '%s-0-id' % MEMBERS})['value'] == str(self.ma.pk)
        assert b.find('input', attrs={'name': '%s-1-id' % MEMBERS})['value'] == str(self.mb.pk)
        assert c['data-test-id'] == str(self.c.pk)
        assert 'Row 4: no test with ID %d' % MISSING_ID in _banner_text(soup, MEMBERS)
        self.assert_error_count_matches(resp, soup)

        assert self._repost(soup).status_code == 302
        assert sorted(self.tl.testlistmembership_set.values_list('pk', 'test_id')) == sorted(
            [
                (self.ma.pk, self.a.pk),
                (self.mb.pk, self.b.pk),
                (self.tl.testlistmembership_set.get(test=self.c).pk, self.c.pk),
            ]
        )

    def test_invalid_order_on_saved_row_then_corrected(self):
        data = self._saved_rows()
        data['%s-1-order' % MEMBERS] = 'abc'
        resp = self.client.post(self.url, data)
        soup = _soup(resp)
        a, b = self.assert_drawn(soup, MEMBERS, [0, 1])
        self.assert_unmarked(a)
        self.assert_marked(soup, b, MEMBERS, 'Output B (Order): Enter a whole number.')
        self.assert_error_count_matches(resp, soup)
        assert self._repost(soup, **{'%s-1-order' % MEMBERS: '1'}).status_code == 302
        assert self.tl.testlistmembership_set.get(test=self.b).order == 1
        assert list(self.tl.children.values_list('pk', flat=True)) == [self.sub.pk]

    def test_new_nonexistent_sublist_on_change_page(self):
        data = self._saved_rows()
        data.update(_management(CHILDREN, 3, 1))
        data['%s-1-child' % CHILDREN] = MISSING_ID
        data['%s-1-order' % CHILDREN] = 3
        data['%s-2-child' % CHILDREN] = qa_utils.create_test_list(name='Second').pk
        data['%s-2-order' % CHILDREN] = 4
        soup = _soup(self.client.post(self.url, data))
        self.assert_drawn(soup, CHILDREN, [0, 2])
        for row in _rows(soup, CHILDREN):
            self.assert_unmarked(row)
        assert 'Row 4: no test list with ID %d' % MISSING_ID in _banner_text(soup, CHILDREN)
        assert self._repost(soup).status_code == 302
        assert sorted(self.tl.children.values_list('child__name', flat=True)) == ['Imaging', 'Second']

    def test_removed_saved_row_gets_no_error_entry(self):
        """A saved test removed in the builder (DELETE on, order blanked by syncOrder) while
        the save fails for another reason: its blank order is not an error."""
        data = self._saved_rows(name='')
        data[MEMBERS + '-1-DELETE'] = 'on'
        data[MEMBERS + '-1-order'] = ''
        resp = self.client.post(self.url, data)
        soup = _soup(resp)
        assert soup.find(id='tl-%s-errors' % MEMBERS) is None
        assert not soup.select('.tl-row-has-errors')
        self.assert_error_count_matches(resp, soup)

    def test_removed_saved_sublist_gets_no_error_entry(self):
        data = self._saved_rows(name='')
        data[CHILDREN + '-0-DELETE'] = 'on'
        data[CHILDREN + '-0-order'] = ''
        resp = self.client.post(self.url, data)
        soup = _soup(resp)
        assert soup.find(id='tl-%s-errors' % CHILDREN) is None
        assert not soup.select('.tl-row-has-errors')
        self.assert_error_count_matches(resp, soup)

    def test_removed_saved_row_plus_undrawn_row(self):
        data = self._saved_rows()
        data[MEMBERS + '-1-DELETE'] = 'on'
        data[MEMBERS + '-1-order'] = ''
        data[MEMBERS + '-TOTAL_FORMS'] = 3
        data[MEMBERS + '-2-test'] = MISSING_ID
        data[MEMBERS + '-2-order'] = 1
        resp = self.client.post(self.url, data)
        soup = _soup(resp)
        assert len(resp.context['errors']) == 1
        self.assert_error_count_matches(resp, soup)
        assert 'Row 2: no test with ID %d' % MISSING_ID in _banner_text(soup, MEMBERS)
        # re-posted as drawn: only the removed row is deleted
        assert self._repost(soup).status_code == 302
        assert list(self.tl.testlistmembership_set.values_list('pk', flat=True)) == [self.ma.pk]
        assert list(self.tl.children.values_list('pk', flat=True)) == [self.sub.pk]

    def test_saved_row_gone_since_the_page_was_loaded(self):
        """Membership A is deleted elsewhere after the page was loaded; the stale page is posted."""
        data = self._saved_rows()
        self.ma.delete()
        before = self._snapshot()
        soup = _soup(self.client.post(self.url, data))
        text = _banner_text(soup, MEMBERS)
        assert STALE in text
        link = _banner(soup, MEMBERS).find('a')
        assert link is not None and link['href'] == self.url
        # no entry naming a row the page can't draw correctly
        assert not soup.select('#tl-%s-errors .tl-row-errorlist' % MEMBERS)
        assert not soup.select('.tl-row-has-errors')
        # posting the stale page again changes nothing
        resp = self._repost(soup)
        assert resp.status_code == 200
        assert STALE in _banner_text(_soup(resp), MEMBERS)
        assert self._snapshot() == before

    def test_saved_rows_test_deleted_since_the_page_was_loaded(self):
        data = self._saved_rows()
        self.b.delete()  # takes its membership with it
        before = self._snapshot()
        soup = _soup(self.client.post(self.url, data))
        assert STALE in _banner_text(soup, MEMBERS)
        assert self._repost(soup).status_code == 200
        assert self._snapshot() == before

    def test_saved_sublist_gone_since_the_page_was_loaded(self):
        data = self._saved_rows()
        self.sub.delete()
        soup = _soup(self.client.post(self.url, data))
        assert STALE in _banner_text(soup, CHILDREN)
        assert soup.find(id='tl-%s-errors' % MEMBERS) is None
        assert self._snapshot()[1] == []

    def test_id_of_another_lists_row_changes_neither_list(self):
        other = qa_utils.create_test_list(name='Other')
        om = qa_utils.create_test_list_membership(test_list=other, test=self.c, order=0)
        before_other = list(other.testlistmembership_set.values_list('pk', 'test_id', 'order'))
        before = self._snapshot()
        # A blank name makes the save fail, so the page is drawn again: the foreign
        # row is reported as stale rather than drawn as this list's row.
        data = self._saved_rows(name='')
        data[MEMBERS + '-1-id'] = om.pk
        data[MEMBERS + '-1-test'] = self.c.pk
        resp = self.client.post(self.url, data)
        assert resp.status_code == 200
        assert STALE in _banner_text(_soup(resp), MEMBERS)
        assert list(other.testlistmembership_set.values_list('pk', 'test_id', 'order')) == before_other
        assert self._snapshot() == before
        # With a valid name the save goes through: Django accepts the id (it checks
        # it against every row) but never saves it to this list, nor changes the other.
        data['name'] = 'Daily'
        assert self.client.post(self.url, data).status_code == 302
        assert list(other.testlistmembership_set.values_list('pk', 'test_id', 'order')) == before_other
        assert models.TestListMembership.objects.filter(pk=self.mb.pk, test_list=self.tl).exists()
        assert self._snapshot() == before

    def test_initial_forms_tampered_low(self):
        """INITIAL_FORMS=1: the second saved row arrives as a new row with a blank test."""
        data = self._saved_rows()
        data[MEMBERS + '-INITIAL_FORMS'] = 1
        data[MEMBERS + '-1-test'] = ''
        before = self._snapshot()
        soup = _soup(self.client.post(self.url, data))
        assert self._snapshot() == before
        self._repost(soup)
        assert self._snapshot() == before

    def test_initial_forms_tampered_high(self):
        data = self._saved_rows()
        data[MEMBERS + '-INITIAL_FORMS'] = 3
        data[MEMBERS + '-TOTAL_FORMS'] = 3
        data[MEMBERS + '-2-test'] = MISSING_ID
        data[MEMBERS + '-2-order'] = 5
        before = self._snapshot()
        soup = _soup(self.client.post(self.url, data))
        assert STALE in _banner_text(soup, MEMBERS)
        assert self._snapshot() == before

    def test_both_formsets_undrawn_and_errors_then_corrected_repost(self):
        data = self._saved_rows()
        data[MEMBERS + '-TOTAL_FORMS'] = 6
        data.update(
            {
                MEMBERS + '-2-test': MISSING_ID,
                MEMBERS + '-2-order': 3,
                MEMBERS + '-3-test': '',
                MEMBERS + '-3-order': 4,
                MEMBERS + '-4-test': self.c.pk,
                MEMBERS + '-4-order': 'zz',
                MEMBERS + '-5-test': MISSING_ID + 1,
                MEMBERS + '-5-order': 6,
            }
        )
        grand = qa_utils.create_test_list(name='Second Child')
        data[CHILDREN + '-TOTAL_FORMS'] = 4
        data.update(
            {
                CHILDREN + '-1-child': MISSING_ID,
                CHILDREN + '-1-order': 7,
                CHILDREN + '-2-child': grand.pk,
                CHILDREN + '-2-order': 'q',
                CHILDREN + '-2-outline': 'on',
                CHILDREN + '-3-child': '',
                CHILDREN + '-3-order': 9,
            }
        )
        resp = self.client.post(self.url, data)
        soup = _soup(resp)
        self.assert_error_count_matches(resp, soup)
        self.assert_ids_unique(soup)
        members = _banner_text(soup, MEMBERS)
        assert 'no test with ID %d' % MISSING_ID in members
        assert 'no test with ID %d' % (MISSING_ID + 1) in members
        assert 'no test was chosen' in members
        assert 'no test list with ID %d' % MISSING_ID in _banner_text(soup, CHILDREN)
        assert 'no sublist was chosen' in _banner_text(soup, CHILDREN)
        rows = self.assert_drawn(soup, MEMBERS, [0, 1, 4])
        assert [r['data-test-id'] for r in rows] == [str(self.a.pk), str(self.b.pk), str(self.c.pk)]
        self.assert_marked(soup, rows[2], MEMBERS, 'Output C (Order): Enter a whole number.')
        subs = self.assert_drawn(soup, CHILDREN, [0, 2])
        assert [r['data-child-id'] for r in subs] == [str(self.child.pk), str(grand.pk)]
        self.assert_marked(soup, subs[1], CHILDREN, 'Sublist Second Child (Order): Enter a whole number.')
        assert subs[1].find('input', attrs={'name': CHILDREN + '-2-outline'}).has_attr('checked')

        resp = self._repost(soup, **{MEMBERS + '-4-order': 3, CHILDREN + '-2-order': 4})
        assert resp.status_code == 302, _soup(resp).select('.errorlist')
        assert list(self.tl.testlistmembership_set.order_by('order').values_list('pk', 'test_id', 'order'))[:2] == [
            (self.ma.pk, self.a.pk, 0),
            (self.mb.pk, self.b.pk, 1),
        ]
        assert list(self.tl.testlistmembership_set.order_by('order').values_list('test_id', 'order')) == [
            (self.a.pk, 0),
            (self.b.pk, 1),
            (self.c.pk, 3),
        ]
        assert list(self.tl.children.order_by('order').values_list('child_id', 'order', 'outline')) == [
            (self.child.pk, 2, False),
            (grand.pk, 4, True),
        ]
        assert self.tl.children.get(child=self.child).pk == self.sub.pk

    def test_save_as_retry_with_missing_row(self):
        data = self._saved_rows()
        data.update({'name': 'Daily Copy', 'slug': 'daily-copy', '_saveasnew': '1', '_saveas_source': self.tl.pk})
        data[MEMBERS + '-TOTAL_FORMS'] = 4
        data[MEMBERS + '-2-test'] = MISSING_ID
        data[MEMBERS + '-2-order'] = 0
        data[MEMBERS + '-3-test'] = self.c.pk
        data[MEMBERS + '-3-order'] = 5
        data[MEMBERS + '-0-order'] = 1
        data[MEMBERS + '-1-order'] = 2
        data[CHILDREN + '-0-order'] = 3
        before = self._snapshot()
        soup = _soup(self.client.post(self.url, data))
        assert soup.find('input', attrs={'name': '_saveasnew'}) is not None
        assert 'Row 1: no test with ID %d' % MISSING_ID in _banner_text(soup, MEMBERS)
        assert STALE not in soup.get_text()
        resp = self.client.post(self.url, _form_data(soup))
        assert resp.status_code == 302, _soup(resp).select('.errorlist')
        assert self._snapshot() == before
        copy = models.TestList.objects.get(slug='daily-copy')
        assert list(copy.testlistmembership_set.order_by('order').values_list('test_id', 'order')) == [
            (self.a.pk, 1),
            (self.b.pk, 2),
            (self.c.pk, 5),
        ]
        assert list(copy.children.values_list('child_id', 'order')) == [(self.child.pk, 3)]

    def test_missing_management_form(self):
        data = self._saved_rows()
        for key in [k for k in data if k.startswith(MEMBERS + '-') and k.endswith('_FORMS')]:
            del data[key]
        before = self._snapshot()
        resp = self.client.post(self.url, data)
        assert resp.status_code == 200
        assert self._snapshot() == before

    def test_hook_only_runs_on_a_failed_card_save(self):
        data = self._saved_rows()
        data['_save'] = 'Save'
        with mock.patch('qatrack.qa.admin.prepare_builder_formsets_for_redraw') as prepare:
            assert self.client.post(self.url, data).status_code == 302
            self.client.get(self.url)
            with self.settings(QC_ADMIN_CLASSIC=True):
                assert self.client.post(self.url, self._saved_rows(name='')).status_code == 200
            assert not prepare.called
            assert self.client.post(self.url, self._saved_rows(name='')).status_code == 200
            assert prepare.called

    def test_posted_data_and_formsets_are_left_alone(self):
        data = self._saved_rows()
        data[MEMBERS + '-TOTAL_FORMS'] = 4
        data[MEMBERS + '-2-test'] = MISSING_ID
        data[MEMBERS + '-2-order'] = 3
        data[MEMBERS + '-3-test'] = self.c.pk
        data[MEMBERS + '-3-order'] = 4
        request = RequestFactory().post(self.url, data)
        request.user = get_user_model().objects.get(username='super')
        request._dont_enforce_csrf_checks = True
        request.session = self.client.session
        request._messages = FallbackStorage(request)
        snapshot = dict(request.POST.lists())
        resp = django_admin.site._registry[models.TestList].changeform_view(request, str(self.tl.pk))
        assert resp.status_code == 200
        assert dict(request.POST.lists()) == snapshot
        formset = [f.formset for f in resp.context_data['inline_admin_formsets'] if f.formset.prefix == MEMBERS][0]
        assert dict(formset.data.lists()) == snapshot
        assert [f.prefix for f in formset.forms] == [MEMBERS + '-%d' % i for i in range(4)]
        assert formset.total_form_count() == 4 and formset.initial_form_count() == 2
        assert [bool(e) for e in formset.errors] == [False, False, True, False]
        assert [e['message'][:6] for e in formset.builder_row_errors] == ['Row 4:']
