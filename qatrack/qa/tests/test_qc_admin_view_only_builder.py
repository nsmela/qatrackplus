"""The Test and Test List change forms for view-only users, where the Test List
builder puts its formset errors, and the builder table's cell styles.

- A user who may only view a test or test list sees "View …" and a Back button, as
  the other QC admin pages do (admin/qa/change_form.html), and no save buttons.
- The builder's formset-level errors and management forms sit outside the table:
  a <tbody> may only hold rows, and a browser moves anything else out of the table.
- `.tlb-table tbody td` sets every builder cell's colour, size and padding, so the
  cells with their own (the empty sublist message, the sublist lock column) need
  selectors at least as specific, or their declarations never apply.
"""

import re

from bs4 import BeautifulSoup
from django.contrib.auth.models import Permission
from django.template.loader import get_template
from django.test import SimpleTestCase, TestCase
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


class TestTestListViewOnlyContents(TestCase):
    """What a view-only user sees in the Test List page's Details card, rows and control bar."""

    def setUp(self):
        self.tl = qa_utils.create_test_list(name='Daily Linac QC')
        self.tl.slug = 'daily-linac-qc'
        self.tl.description = '<b>Run</b> every morning'
        self.tl.warning_message = ''
        self.tl.save()
        qa_utils.create_test_list_membership(test_list=self.tl, test=qa_utils.create_test(name='Output'))
        child = qa_utils.create_test_list(name='Imaging Checks')
        qa_utils.create_test_list_membership(test_list=child, test=qa_utils.create_test(name='Contrast'))
        qa_utils.create_sublist(parent_test_list=self.tl, child_test_list=child, order=1)
        self.url = reverse('admin:qa_testlist_change', args=(self.tl.pk,))

    def _view_only(self):
        _login(self.client, 'viewer', *TL_VIEW, 'add_test')
        return _soup(self.client.get(self.url))

    def test_details_card_shows_the_saved_values_as_text(self):
        card = self._view_only().find(id='tl-details-card')
        assert not card.select('input, textarea, select')
        values = {
            el.find_parent(class_='tlb-field')['class'][1]: el.get_text(' ', strip=True)
            for el in card.select('.tl-readonly-value')
        }
        assert values['field-name'] == 'Daily Linac QC'
        assert values['field-slug'] == 'daily-linac-qc'
        # escaped, as Django shows a read-only field: the markup is text, not HTML
        assert values['field-description'] == '<b>Run</b> every morning'
        assert values['field-warning_message'] == 'Not specified'
        assert 'field-id' not in values
        # the admin's empty "Sublist Memberships" fieldset adds nothing
        assert 'Sublist Memberships' not in card.get_text()

    def test_rows_have_no_reordering_or_changing(self):
        soup = self._view_only()
        card = soup.find(id='tl-tests-card')
        assert len(card.select('tr.tl-test-row')) == 1
        assert len(card.select('tr.tl-sublist-row')) == 1
        assert not card.select('.tl-drag-handle')
        assert not card.select('.tl-btn-change-sublist')
        assert not card.select('.tl-duplicate-test-btn')
        outline = card.select_one('.tl-sublist-outline-checkbox')
        assert outline.has_attr('disabled')
        # the read-only sublist's tests are still listed
        assert 'Contrast' in card.get_text()

    def test_control_bar_and_dialogs_say_viewing(self):
        soup = self._view_only()
        assert soup.select_one('.tl-control-label').get_text(strip=True) == 'Viewing'
        assert soup.find(id='tl-machine-scope-select')['aria-label'] == 'Viewing'
        assert soup.find(id='tl-view-editor-btn').get_text(strip=True) == 'Contents'
        assert soup.find(id='tl-unsaved-modal') is None

    def test_empty_list_hint_for_a_view_only_user(self):
        empty = qa_utils.create_test_list(name='Empty')
        _login(self.client, 'viewer', *TL_VIEW)
        soup = _soup(self.client.get(reverse('admin:qa_testlist_change', args=(empty.pk,))))
        hint = soup.find(id='tl-empty-tests-msg').get_text(strip=True)
        assert hint == 'This test list has no tests or sublists.'

    def test_user_who_can_change_keeps_the_editor(self):
        _login(self.client, 'editor', *TL_CHANGE, 'add_test')
        soup = _soup(self.client.get(self.url))
        card = soup.find(id='tl-details-card')
        assert card.find(id='id_name')['value'] == 'Daily Linac QC'
        assert card.find(id='id_description').get_text() == '<b>Run</b> every morning'
        assert not card.select('.tl-readonly-value')
        tests = soup.find(id='tl-tests-card')
        assert len(tests.select('.tl-drag-handle')) == 2
        assert tests.select('.tl-btn-change-sublist')
        assert tests.select('.tl-duplicate-test-btn')
        assert not tests.select_one('.tl-sublist-outline-checkbox').has_attr('disabled')
        assert soup.select_one('.tl-control-label').get_text(strip=True) == 'Editing'
        assert soup.find(id='tl-view-editor-btn').get_text(strip=True) == 'Editor'
        assert soup.find(id='tl-unsaved-modal') is not None
        assert soup.find(id='tl-empty-tests-msg').get_text(strip=True).startswith('No tests or sublists yet.')

    def test_rows_the_builder_adds_stay_editable(self):
        """The admin views that render a row or sublist card for the builder have no
        `change`/`has_change_permission` in their context, and only serve users who
        can add rows: their cards keep the drag handle and Change button."""
        create_user(is_superuser=True, uname='super', pwd='pwd')
        self.client.login(username='super', password='pwd')
        resp = self.client.get(reverse('admin:qa_testlist_add_sublist_card'), {'child_id': self.tl.pk, 'index': 3})
        soup = _soup(resp)
        assert soup.select('.tl-drag-handle')
        assert soup.select('.tl-btn-change-sublist')
        assert not soup.select_one('.tl-sublist-outline-checkbox').has_attr('disabled')

    def test_preview_gets_the_saved_values_with_their_newlines(self):
        """The read-only values have <br> for newlines, which textContent drops; the
        layout preview reads the values as typed from data-raw-* instead."""
        self.tl.description = 'first line\nsecond <div\nclass="x">'
        self.tl.javascript = None
        self.tl.save()
        card = self._view_only().find(id='tl-details-card')
        assert card['data-raw-description'] == 'first line\nsecond <div\nclass="x">'
        assert card['data-raw-name'] == 'Daily Linac QC'
        assert card['data-raw-slug'] == 'daily-linac-qc'
        assert card['data-raw-warning_message'] == ''
        assert card['data-raw-javascript'] == ''
        origin = get_template('admin/qa/testlist/testlist_assets.html').origin
        with open(origin.name, encoding='utf-8') as f:
            assert 'card.getAttribute("data-raw-" + name)' in f.read()

    def test_machine_banner_doesnt_ask_a_viewer_to_change_anything(self):
        banner = self._view_only().find(id='tl-machine-banner').get_text(' ', strip=True)
        assert 'References and tolerances below are for' in banner
        assert 'pencil' not in banner
        assert 'Switch to Base list' not in banner
        _login(self.client, 'editor', *TL_CHANGE)
        banner = _soup(self.client.get(self.url)).find(id='tl-machine-banner').get_text(' ', strip=True)
        assert 'use the pencil to change them' in banner

    def test_no_links_out_of_a_popup(self):
        _login(self.client, 'editor', *TL_CHANGE, 'delete_testlist')
        soup = _soup(self.client.get(self.url))
        assert soup.find(id='tl-cancel-btn') and soup.find(id='tl-history-btn') and soup.find(id='tl-delete-btn')
        soup = _soup(self.client.get(self.url, {'_popup': 1}))
        assert soup.find(id='tl-cancel-btn') is None
        assert soup.find(id='tl-history-btn') is None
        assert soup.find(id='tl-delete-btn') is None
        assert soup.select('.tl-header-actions button[name=_save]')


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

    def test_no_links_out_of_a_popup(self):
        _login(self.client, 'viewer', 'view_test', 'delete_test')
        soup = _soup(self.client.get(self.url))
        assert soup.find(id='tst-cancel-btn') and soup.find(id='tst-history-btn') and soup.find(id='tst-delete-btn')
        soup = _soup(self.client.get(self.url, {'_popup': 1}))
        assert soup.find(id='tst-cancel-btn') is None
        assert soup.find(id='tst-history-btn') is None
        assert soup.find(id='tst-delete-btn') is None

    def test_one_set_of_actions_for_a_view_only_user(self):
        """Django's bottom submit row would add Close (and, with add permission, Save
        as new) under the title row's Back."""
        _login(self.client, 'viewer', 'view_test', 'add_test')
        soup = _soup(self.client.get(self.url))
        assert not soup.select('.submit-row')
        assert not soup.select('[name=_saveasnew]')
        assert 'Close' not in [a.get_text(strip=True) for a in soup.select('#content-main a')]
        assert soup.find(id='tst-cancel-btn').get_text(strip=True) == 'Back'
        assert soup.find(id='tst-history-btn') is not None

    def test_user_who_can_change_still_sees_edit_and_cancel(self):
        _login(self.client, 'editor', 'view_test', 'change_test')
        soup = _soup(self.client.get(self.url))
        assert soup.title.get_text().startswith('Output | Edit Test |')
        assert soup.select_one('h1.tl-header-title').get_text(' ', strip=True).startswith('Edit Test')
        assert soup.find(id='tst-cancel-btn').get_text(strip=True) == 'Cancel'
        assert soup.select('.tl-header-actions button[name=_save]')


class TestBuilderFormsetErrors(TestCase):
    """A sublist with sublists of its own is refused by SublistInlineFormSet.clean,
    a formset-level (non-form) error."""

    def setUp(self):
        create_user(is_superuser=True, uname='super', pwd='pwd')
        self.client.login(username='super', password='pwd')
        self.nested = qa_utils.create_test_list(name='Has A Sublist')
        qa_utils.create_sublist(parent_test_list=self.nested, child_test_list=qa_utils.create_test_list(name='Inner'))
        self.test = qa_utils.create_test(name='Output')

    def _post(self, drop=()):
        data = {
            'name': 'New List',
            'slug': 'new-list',
            'description': '',
            'warning_message': '',
            'javascript': '',
            'attachment_set-TOTAL_FORMS': 0,
            'attachment_set-INITIAL_FORMS': 0,
            'attachment_set-MIN_NUM_FORMS': 0,
            'attachment_set-MAX_NUM_FORMS': 10,
            'testlistmembership_set-TOTAL_FORMS': 1,
            'testlistmembership_set-INITIAL_FORMS': 0,
            'testlistmembership_set-MIN_NUM_FORMS': 0,
            'testlistmembership_set-MAX_NUM_FORMS': 1000,
            'testlistmembership_set-0-test': self.test.pk,
            'testlistmembership_set-0-order': 0,
            'children-TOTAL_FORMS': 1,
            'children-INITIAL_FORMS': 0,
            'children-MIN_NUM_FORMS': 0,
            'children-MAX_NUM_FORMS': 1000,
            'children-0-child': self.nested.pk,
            'children-0-order': 1,
        }
        for key in drop:
            del data[key]
        return self.client.post(reverse('admin:qa_testlist_add'), data)

    def test_missing_management_form_error_is_shown_once(self):
        """A missing or tampered management form is a formset error too; the management
        form's own (unstyled) copy of it isn't printed as well."""
        resp = self._post(drop=('children-TOTAL_FORMS', 'children-INITIAL_FORMS'))
        html = resp.content.decode()
        soup = _soup(resp)
        box = soup.find(id='tl-children-errors')
        assert box is not None
        assert 'ManagementForm data is missing or has been tampered with' in box.get_text()
        assert html.count('ManagementForm data is missing or has been tampered with') == 1
        assert html.count('(Hidden field TOTAL_FORMS)') == 0

    def test_formset_error_is_shown_above_the_table_not_inside_it(self):
        soup = _soup(self._post())
        box = soup.find(id='tl-children-errors')
        assert box is not None
        assert 'Test Lists can not be nested more than 1 level' in box.get_text()
        assert box.select_one('ul.errorlist')
        assert box.find_parent(id='tl-tests-card') is not None
        # before the table, in the same card
        assert box.find_next(id='tl-tests-table') is not None
        for errorlist in soup.select('ul.errorlist'):
            assert errorlist.find_parent('tbody') is None, errorlist

    def test_tbody_holds_only_rows(self):
        soup = _soup(self._post())
        tbody = soup.find(id='tl-tests-tbody')
        assert [child.name for child in tbody.find_all(recursive=False)] == ['tr', 'tr']

    def test_management_forms_stay_in_the_change_form(self):
        soup = _soup(self._post())
        for prefix in ('testlistmembership_set', 'children'):
            for field in ('TOTAL_FORMS', 'INITIAL_FORMS', 'MIN_NUM_FORMS', 'MAX_NUM_FORMS'):
                el = soup.find(id='id_%s-%s' % (prefix, field))
                assert el is not None, (prefix, field)
                assert el.find_parent('tbody') is None
                assert el.find_parent('form', id='testlist_form') is not None
        assert soup.find(id='id_testlistmembership_set-TOTAL_FORMS')['value'] == '1'
        assert soup.find(id='id_children-TOTAL_FORMS')['value'] == '1'

    def test_no_error_box_without_errors(self):
        tl = qa_utils.create_test_list(name='Fine')
        soup = _soup(self.client.get(reverse('admin:qa_testlist_change', args=(tl.pk,))))
        assert not soup.select('.tl-formset-errors')
        assert soup.find(id='id_children-TOTAL_FORMS') is not None


class TestBuilderCellSpecificity(SimpleTestCase):
    """Rules for builder cells with their own colour, size or padding must be more
    specific than `.tlb-table tbody td` (0,1,2), or that rule wins."""

    TD_RULE = (0, 1, 2)
    TD_PROPS = (
        'color',
        'padding',
        'padding-left',
        'padding-right',
        'padding-top',
        'padding-bottom',
        'font-size',
        'vertical-align',
        'border',
    )
    CELL_CLASSES = ('tl-empty-sublist-msg', 'tl-cell-lock')

    def _style(self):
        origin = get_template('admin/qa/testlist/testlist_assets.html').origin
        with open(origin.name, encoding='utf-8') as f:
            source = f.read()
        style = source[source.index('<style>') : source.index('</style>')]
        return re.sub(r'/\*.*?\*/', '', style, flags=re.S)

    @staticmethod
    def _specificity(selector):
        ids = len(re.findall(r'#[\w-]+', selector))
        classes = len(re.findall(r'\.[\w-]+|\[[^\]]+\]|:(?!:)[\w-]+', selector))
        elements = len(re.findall(r'(?:^|[\s>+~])([a-zA-Z][\w-]*)', selector))
        return (ids, classes, elements)

    def _rules(self, style, cls):
        """(selector, declarations) for each selector item that ends on `cls`."""
        found = []
        for selectors, body in re.findall(r'([^{}]+)\{([^{}]*)\}', style):
            for selector in selectors.split(','):
                selector = selector.strip()
                if re.search(r'\.%s(?![\w-])\s*$' % re.escape(cls), selector):
                    found.append((selector, body))
        return found

    def test_specificity_helper(self):
        assert self._specificity('.tlb-table tbody td') == self.TD_RULE
        assert self._specificity('.tlb-table tbody td.tl-cell-lock') == (0, 2, 2)
        assert self._specificity('.tl-cell-lock') == (0, 1, 0)

    def test_cell_rules_beat_the_table_cell_rule(self):
        style = self._style()
        for cls in self.CELL_CLASSES:
            rules = self._rules(style, cls)
            assert rules, cls
            for selector, body in rules:
                for prop, value in re.findall(r'([\w-]+)\s*:\s*([^;]+)', body):
                    if prop in self.TD_PROPS and '!important' not in value:
                        assert self._specificity(selector) > self.TD_RULE, '%s { %s: %s }' % (selector, prop, value)

    def test_empty_sublist_message_colour(self):
        rules = self._rules(self._style(), 'tl-empty-sublist-msg')
        colours = [m for _, body in rules for m in re.findall(r'(?<![\w-])color:\s*(#[0-9a-fA-F]{6})', body)]
        assert colours == ['#5f6773']


class TestBuilderNarrowStepOverrides(SimpleTestCase):
    """The narrow-card steps (@container rules) change some of these cells' widths and
    paddings. Each override comes later than the cell's own base rule, so it only
    applies if it is at least as specific as that rule (and !important where the
    base declaration is)."""

    CLASSES = ('tl-empty-sublist-msg', 'tl-cell-lock', 'tl-th-lock')

    _style = TestBuilderCellSpecificity._style
    _specificity = staticmethod(TestBuilderCellSpecificity._specificity)

    @staticmethod
    def _rules_in_context(style):
        """(selector item, declarations, inside an at-rule) for every rule in `style`."""
        rules, blocks = [], []  # blocks: an open '@' block or style rule, innermost last
        for match in re.finditer(r'([^{}]*)\{|\}', style):
            if match.group(0) == '}':
                if blocks:
                    blocks.pop()
                continue
            prelude = match.group(1).strip()
            if prelude.startswith('@'):
                blocks.append('@')
                continue
            body = style[match.end() : style.index('}', match.end())]
            for selector in prelude.split(','):
                rules.append((selector.strip(), body, '@' in blocks))
            blocks.append('rule')
        return rules

    @staticmethod
    def _declarations(body):
        return [(p.strip(), v.strip()) for p, v in re.findall(r'([\w-]+)\s*:\s*([^;]+)', body)]

    @staticmethod
    def _same_property(a, b):
        return a == b or a.startswith(b + '-') or b.startswith(a + '-')

    def _losing_overrides(self, style, cls):
        ends_on = re.compile(r'\.%s(?![\w-])\s*$' % re.escape(cls))
        rules = [r for r in self._rules_in_context(style) if ends_on.search(r[0])]
        base = [(sel, self._declarations(body)) for sel, body, nested in rules if not nested]
        losing = []
        for sel, body, nested in rules:
            if not nested:
                continue
            for prop, value in self._declarations(body):
                for base_sel, base_decls in base:
                    for base_prop, base_value in base_decls:
                        if not self._same_property(prop, base_prop):
                            continue
                        if '!important' in base_value and '!important' not in value:
                            losing.append('%s { %s } vs %s' % (sel, prop, base_sel))
                        elif self._specificity(sel) < self._specificity(base_sel):
                            losing.append('%s { %s } vs %s' % (sel, prop, base_sel))
        return losing

    def test_parser_tells_nested_rules_apart(self):
        style = '.a td.x { width: 36px; } @container t (max-width: 5px) { .x { width: 2px; } } .y { color: red; }'
        assert self._rules_in_context(style) == [
            ('.a td.x', ' width: 36px; ', False),
            ('.x', ' width: 2px; ', True),
            ('.y', ' color: red; ', False),
        ]

    def test_guard_catches_an_override_that_loses(self):
        style = (
            '.tlb-table tbody td.tl-cell-lock { width: 36px; padding-right: 0 !important; }'
            '@container tlb-table (max-width: 560px) { .tl-cell-drag, .tl-cell-lock { width: 24px; } }'
            '@container tlb-table (max-width: 420px) { .tlb-table tbody td.tl-cell-lock { padding: 3px; } }'
        )
        assert len(self._losing_overrides(style, 'tl-cell-lock')) == 2

    def test_narrow_step_overrides_apply(self):
        style = self._style()
        for cls in self.CLASSES:
            assert self._losing_overrides(style, cls) == [], cls
