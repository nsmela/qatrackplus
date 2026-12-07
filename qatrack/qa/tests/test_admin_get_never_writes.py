"""A GET to any admin page never changes the database.

Walks every URL the admin site serves for the QC app (each ModelAdmin's own
get_urls(), so the builder's htmx endpoints and every other custom view are
included automatically) and GETs each one as a superuser, with query
parameters naming real objects for the endpoints that take them. Any INSERT,
UPDATE or DELETE that isn't on WRITES_ALLOWED_ON_GET fails the test, in both
designs of the pages (the card pages and settings.QC_ADMIN_CLASSIC).

A second test does the same for the other apps' admin pages, with whatever
objects those apps' own test helpers create.
"""

import re

from django.contrib import admin
from django.contrib.contenttypes.models import ContentType
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import URLPattern, URLResolver, reverse
from django.urls.resolvers import RegexPattern
from django.utils import timezone

from qatrack.accounts.tests.utils import create_user
from qatrack.qa import models
from qatrack.qa.tests import utils as qa_utils

# Tables a GET may write to, with the reason. Matched against the table a write
# statement names (see write_table).
WRITES_ALLOWED_ON_GET = {
    # The session itself: settings.SESSION_SAVE_EVERY_REQUEST is True (so an
    # active user's 14 day session keeps being extended), so Django's session
    # middleware updates this row on every request, GETs included. Not QC data.
    'django_session': 'the session, saved on every request (SESSION_SAVE_EVERY_REQUEST)',
}

# Every statement that changes rows starts with one of these. That covers the forms
# the backends use besides the plain ones: INSERT OR IGNORE / OR REPLACE (SQLite,
# e.g. bulk_create(ignore_conflicts=True)), INSERT IGNORE and REPLACE INTO (MySQL)
# and MERGE (SQL Server). A WITH (common table expression) can lead into any of them.
WRITE_KEYWORDS = r'(INSERT|UPDATE|DELETE|REPLACE|MERGE)'
WRITE_START_RE = re.compile(r'^\s*' + WRITE_KEYWORDS + r'\b', re.IGNORECASE)
WITH_RE = re.compile(r'^\s*WITH\b', re.IGNORECASE)
ANY_WRITE_RE = re.compile(r'\b' + WRITE_KEYWORDS + r'\b', re.IGNORECASE)
# The table: the first name after INTO, UPDATE [OR ...], DELETE FROM or MERGE [INTO],
# bare or quoted the way any backend quotes it ("x", `x`, [x]), maybe with a schema.
NAME = r'(?:[\[`"]?[\w$]+[\]`"]?\.)*[\[`"]?([\w$]+)[\]`"]?'
TABLE_RE = re.compile(
    r'\b(?:INTO|UPDATE(?:\s+OR\s+\w+)?|DELETE(?:\s+TOP\s*\(\d+\))?\s+FROM|MERGE(?:\s+INTO)?)\s+(?:TOP\s*\(\d+\)\s+)?'
    + NAME,
    re.IGNORECASE,
)


def write_kind(sql):
    """The write statement's keyword (INSERT, UPDATE...) when ``sql`` changes rows, else None."""
    match = WRITE_START_RE.match(sql)
    if match:
        return match.group(1).upper()
    if WITH_RE.match(sql):
        match = ANY_WRITE_RE.search(sql)
        if match:
            return match.group(1).upper()
    return None


def write_table(sql):
    """The (unquoted) table a write statement changes, or "" when it can't be told."""
    match = TABLE_RE.search(sql)
    return match.group(1) if match else ''


def writes(queries):
    """(kind, table, statement) of every write in ``queries`` that isn't allowed on a GET."""
    found = []
    for query in queries:
        sql = query['sql']
        kind = write_kind(sql)
        if kind is None:
            continue
        table = write_table(sql)
        if table not in WRITES_ALLOWED_ON_GET:
            found.append((kind, table, sql[:200]))
    return found


def admin_routes(app_labels=None, exclude_app_labels=()):
    """``(model admin, route string, url name)`` for every URL the admin site serves for these apps."""
    routes = []
    for model, model_admin in admin.site._registry.items():
        label = model._meta.app_label
        if app_labels is not None and label not in app_labels:
            continue
        if label in exclude_app_labels:
            continue
        for pattern in model_admin.get_urls():
            if isinstance(pattern, URLResolver):  # pragma: no cover - no admin nests includes today
                continue
            assert isinstance(pattern, URLPattern)
            routes.append((model_admin, pattern.pattern, pattern.name))
    return routes


PARAM_RE = re.compile(r'<(?:\w+:)?(\w+)>')


def build_url(model_admin, route, name, kwargs):
    """The address of ``route`` (a ModelAdmin url pattern) with its parameters filled in from ``kwargs``.

    Returns None when a parameter has no value (no object of that kind to point at).
    """
    if isinstance(route, RegexPattern):
        # re_path() patterns (django-mptt-admin's): one unnamed group, the object's id
        groups = route.regex.groups
        if groups and kwargs.get('object_id') is None:
            return None
        return reverse('admin:%s' % name, args=[kwargs['object_id']] * groups)
    route = str(route)
    opts = model_admin.model._meta
    base = reverse('admin:%s_%s_changelist' % (opts.app_label, opts.model_name))
    missing = []

    def fill(match):
        name = match.group(1)
        if kwargs.get(name) is None:
            missing.append(name)
            return ''
        return str(kwargs[name])

    path = PARAM_RE.sub(fill, route)
    if missing:
        return None
    return base + path


def qc_fixture():
    """One object of every QC model the admin shows (and what they need), for the URLs to point at."""
    user = create_user(is_superuser=True, uname='getter', pwd='pwd')
    status = qa_utils.create_status()
    unit = qa_utils.create_unit(name='Linac 1')
    test = qa_utils.create_test(name='Output')
    bool_test = qa_utils.create_test(name='Door', test_type=models.BOOLEAN)
    test_list = qa_utils.create_test_list(name='Daily')
    child = qa_utils.create_test_list(name='Child')
    qa_utils.create_test_list_membership(test_list=test_list, test=test)
    qa_utils.create_test_list_membership(test_list=child, test=bool_test)
    sublist = qa_utils.create_sublist(test_list, child)
    cycle = qa_utils.create_cycle(test_lists=[test_list], name='Cycle')
    utc = qa_utils.create_unit_test_collection(unit=unit, test_collection=test_list)
    qa_utils.create_unit_test_collection(unit=unit, test_collection=cycle)
    uti = models.UnitTestInfo.objects.get(unit=unit, test=test)
    uti.reference = qa_utils.create_reference(value=1)
    uti.tolerance = qa_utils.create_tolerance()
    uti.save()
    tli = qa_utils.create_test_list_instance(unit_test_collection=utc)
    ti = qa_utils.create_test_instance(tli, unit_test_info=uti, status=status)
    rule = models.AutoReviewRule.objects.create(pass_fail=models.OK, status=status)
    rule_set = models.AutoReviewRuleSet.objects.create(name='Rules', is_default=False)
    rule_set.rules.add(rule)
    autosave = models.AutoSave.objects.create(
        unit_test_collection=utc,
        test_list=test_list,
        created_by=user,
        modified_by=user,
        work_started=timezone.now(),
        data={'tests': {'output': 1}, 'comments': {}, 'skips': {}, 'tli_comment': ''},
    )
    objects = {
        models.Tolerance: uti.tolerance,
        models.AutoReviewRule: rule,
        models.AutoReviewRuleSet: rule_set,
        models.AutoSave: autosave,
        models.Category: test.category,
        models.TestList: test_list,
        models.Test: test,
        models.UnitTestInfo: uti,
        models.UnitTestCollection: utc,
        models.TestListCycle: cycle,
        models.Frequency: utc.frequency,
        models.TestInstanceStatus: status,
        models.TestInstance: ti,
        models.TestListInstance: tli,
    }
    tl_ct = ContentType.objects.get_for_model(models.TestList)
    # Query strings for the custom endpoints, by URL name: ids of real objects, so
    # each endpoint does its full work rather than stopping at a 404.
    params = {
        'qa_testlist_desc_preview': {'description': '<b>x</b>'},
        'qa_testlist_search_tests': {'q': 'Out'},
        'qa_testlist_search_sublists': {'q': 'Ch', 'current_id': test_list.pk},
        'qa_testlist_add_test_row': {'test_id': test.pk, 'index': 3, 'test_list_id': test_list.pk},
        'qa_testlist_add_sublist_card': {
            'child_id': child.pk,
            'index': 1,
            'parent_id': test_list.pk,
            'swap': '1',
            'sublist_id': sublist.pk,
        },
        'qa_testlist_duplicate_test': {'test_id': test.pk, 'index': 2},
        'qa_testlist_machine_values': {
            'unit': unit.pk,
            'tests': '%d,%d' % (test.pk, bool_test.pk),
            'test_list': test_list.pk,
        },
        'qa_testlist_new_tolerance': {'uti': uti.pk},
        'qa_testlist_assign_machine': {'test_list': test_list.pk},
        'qa_testlist_slug_available': {'slug': test_list.slug},
        'qa_export_testpack': {'name': 'pack', 'testlists': 'all'},
        'qa_import_testpack': {'testpack_data': '{}', 'testlists': 'all'},
        # the confirming fields too: a GET must not act on them
        'qa_copy_refs_and_tols': {
            'content_type': 'testlist',
            'source_testlist': test_list.pk,
            'source_unit': unit.pk,
            'dest_unit': unit.pk,
            'stage': '2',
            'confirm': 'Confirm',
        },
        'qa_test_format_preview': {'formatting': '%.2f'},
        'qa_unittestcollection_search': {'content_type': tl_ct.pk, 'q': 'Da'},
        'qa_unittestcollection_preview': {'content_type': tl_ct.pk, 'object_id': test_list.pk},
        'qa_testlistcycle_search_lists': {'q': 'Da', 'in_cycle': str(test_list.pk)},
        'qa_testlistcycle_add_row': {'cycle': cycle.pk, 'test_list': test_list.pk, 'index': 1},
        'qa_frequency_next_due': {'recurrences': 'RRULE:FREQ=DAILY'},
        # a page given an action's or a save's fields in its query string
        'qa_unittestinfo_changelist': {
            'action': 'set_multiple_references_and_tolerances',
            '_selected_action': uti.pk,
            'post': 'yes',
            'reference_value': '5',
        },
        'qa_testlist_change': {'_saveasnew': '1', 'name': 'Copy', 'slug': 'copy'},
        'qa_testlistinstance_delete': {'post': 'yes'},
        'qa_unittestcollection_changelist': {
            '_save': '1',
            'form-TOTAL_FORMS': '1',
            'form-INITIAL_FORMS': '1',
            'form-0-id': utc.pk,
        },
        'qa_autoreviewrule_changelist': {'_save': '1'},
    }
    kwargs = {'uti_id': uti.pk}
    return user, objects, params, kwargs


def other_apps_fixture():
    """A few objects of the other apps, made with those apps' own test helpers (whatever is cheap to make)."""
    from qatrack.faults.tests import utils as fault_utils
    from qatrack.service_log.tests import utils as sl_utils

    usa = sl_utils.create_unit_service_area()
    sl_utils.create_service_event(unit_service_area=usa)
    sl_utils.create_service_event_schedule(unit_service_area=usa, frequency=qa_utils.create_frequency(name='SE'))
    sl_utils.create_third_party()
    sl_utils.create_group_linker()
    sl_utils.create_part_storage_collection()
    sl_utils.create_supplier()
    fault_utils.create_fault()
    fault_utils.create_fault_review_group()


# What each QC admin URL answers to the walk's GET (with the query string in
# qc_fixture's params). Django's own pages (changelist, add, change, delete, history)
# answer 200 unless listed; the unnamed <object_id>/ redirects to the change page.
# Every other URL must be listed: a new endpoint fails the walk until it is given
# the parameters it needs and its answer is written down here, so one that just
# answers 400 without them can't pass unexamined.
EXPECTED_STATUS = {
    # POST only (405 to a GET)
    'qa_frequency_next_due': 405,
    'qa_testlist_desc_preview': 405,
    # django-mptt-admin's drag and drop move: POST only, answers 400 to a GET
    'qa_category_move': 400,
    'qa_category_tree_json': 200,
    'qa_category_grid': 200,
    'qa_category_jsi18n': 200,
    # made by the application, never added in the admin
    'qa_testinstance_add': 403,
    'qa_testlistinstance_add': 403,
    'qa_unittestinfo_add': 403,
    # lists given an action's or a list_editable save's fields in the query string:
    # Django sends unknown query parameters back to the list with ?e=1
    'qa_unittestinfo_changelist': 302,
    'qa_unittestcollection_changelist': 302,
    'qa_autoreviewrule_changelist': 302,
    'qa_testlist_slug_available': 200,
    'qa_export_testpack': 200,
    'qa_import_testpack': 200,
    'qa_testlist_search_tests': 200,
    'qa_testlist_search_sublists': 200,
    'qa_testlist_add_test_row': 200,
    'qa_testlist_add_sublist_card': 200,
    'qa_testlist_duplicate_test': 200,
    'qa_testlist_machine_values': 200,
    'qa_testlist_machine_ref_tol': 200,
    'qa_testlist_new_tolerance': 200,
    'qa_testlist_assign_machine': 200,
    'qa_copy_refs_and_tols': 200,
    'qa_test_format_preview': 200,
    'qa_unittestcollection_search': 200,
    'qa_unittestcollection_preview': 200,
    'qa_testlistcycle_search_lists': 200,
    'qa_testlistcycle_add_row': 200,
}
DJANGO_PAGES = ('_changelist', '_add', '_change', '_delete', '_history')

# Fewer routes than this means the walk lost some (an admin that stopped being
# registered, or a get_urls() that no longer finds the custom ones).
QC_ROUTES_FLOOR = 108
OTHER_APPS_ROUTES_FLOOR = 199


def expected_status(name):
    """What a QC admin URL should answer the walk (None: nobody has said yet)."""
    if name is None:
        return 302
    if name in EXPECTED_STATUS:
        return EXPECTED_STATUS[name]
    if name.endswith(DJANGO_PAGES):
        return 200
    return None


def qc_routes_outside_the_admin_site(objects):
    """(url, params, expected status) for the QC admin's helpers that aren't in admin.site's urls."""
    test = objects[models.Test]
    unit = objects[models.UnitTestInfo].unit
    return [
        # qatrack/qa/urls.py: the old recurrences helper and Copy References &
        # Tolerances' list of a unit's test lists / cycles
        (reverse('qa_recurrences'), {}, 200),
        (
            reverse(
                'qa_copy_refs_and_tols_testlist_json',
                kwargs={'source_unit': unit.pk, 'content_type': 'testlist'},
            ),
            {},
            200,
        ),
        (
            reverse(
                'qa_copy_refs_and_tols_testlist_json',
                kwargs={'source_unit': unit.pk, 'content_type': 'testlistcycle'},
            ),
            {},
            200,
        ),
        # dynamic_raw_id's labels beside the builder's raw id fields (admin/dynamic_raw_id/)
        (reverse('dynamic_raw_id:dynamic_raw_id_label', args=['qa', 'test']), {'id': test.pk}, 200),
        (
            reverse('dynamic_raw_id:dynamic_raw_id_multi_label', args=['qa', 'test']),
            {'id': '%d,%d' % (test.pk, test.pk)},
            200,
        ),
    ]


class GetNeverWritesMixin:
    """Checks for one design of the pages (see the two classes at the bottom)."""

    def get_all(self, routes, objects, params, kwargs, assert_ok=True):
        """GET every route; returns {url: [writes]} for the ones that wrote and the URLs skipped."""
        bad, skipped, statuses = {}, [], {}
        for model_admin, route, name in routes:
            obj = objects.get(model_admin.model)
            pk = obj.pk if obj is not None else None
            # (auth's user admin names its password page's parameter "id")
            url = build_url(model_admin, route, name, dict(kwargs, object_id=pk, id=pk))
            if url is None:
                skipped.append((model_admin.model._meta.label, str(route)))
                continue
            with CaptureQueriesContext(connection) as ctx:
                resp = self.client.get(url, params.get(name, {}))
            statuses[url] = (name, resp.status_code)
            if assert_ok:
                # a 500 would raise; anything else (200, 302, 400, 403, 404, 405, 422) is fine here
                self.assertLess(resp.status_code, 500, url)
            found = writes(ctx.captured_queries)
            if found:
                bad[url] = found
            # also show the page with no query string at all
            if params.get(name):
                with CaptureQueriesContext(connection) as ctx:
                    self.client.get(url)
                found = writes(ctx.captured_queries)
                if found:
                    bad[url + ' (no query)'] = found
        return bad, skipped, statuses


class QCGetNeverWrites(GetNeverWritesMixin):
    def setUp(self):
        self.user, self.objects, self.params, self.kwargs = qc_fixture()
        self.client.force_login(self.user)

    def test_every_qc_admin_url_is_visited(self):
        routes = admin_routes(app_labels={'qa'})
        names = {name for _, _, name in routes if name}
        # the custom endpoints are all there (a guard against the walk finding nothing)
        for name in (
            'qa_testlist_duplicate_test',
            'qa_testlist_assign_machine',
            'qa_testlist_machine_ref_tol',
            'qa_copy_refs_and_tols',
            'qa_import_testpack',
            'qa_unittestcollection_search',
        ):
            self.assertIn(name, names)
        for model in self.objects:
            self.assertIn(model, {model_admin.model for model_admin, _, _ in routes})
        for model_admin, _, _ in routes:
            self.assertIn(model_admin.model, self.objects, 'add a fixture object for %s' % model_admin.model)

    def test_get_never_writes(self):
        routes = admin_routes(app_labels={'qa'})
        bad, skipped, statuses = self.get_all(routes, self.objects, self.params, self.kwargs)
        # the app index and the QC helpers routed outside the admin site too
        extra = [(reverse('admin:app_list', kwargs={'app_label': 'qa'}), {}, 200)]
        extra += qc_routes_outside_the_admin_site(self.objects)
        for url, params, expected in extra:
            with CaptureQueriesContext(connection) as ctx:
                resp = self.client.get(url, params)
            self.assertEqual(resp.status_code, expected, url)
            if writes(ctx.captured_queries):
                bad[url] = writes(ctx.captured_queries)
        self.assertEqual(skipped, [])
        self.assertEqual(bad, {})
        self.assertGreaterEqual(len(statuses), QC_ROUTES_FLOOR)
        # each URL answered what it should: the page itself, not a 404 for a wrong id
        # or a 400 for missing parameters
        unexpected = {}
        for url, (name, status) in statuses.items():
            expected = expected_status(name)
            if expected is None:
                unexpected[url] = 'no expectation for %s: add its parameters and status' % name
            elif status != expected:
                unexpected[url] = '%s answered %d, expected %d' % (name, status, expected)
        self.assertEqual(unexpected, {})


class OtherAppsGetNeverWrites(GetNeverWritesMixin):
    """The same walk over every other app's admin pages (report only: see the module docstring)."""

    def setUp(self):
        self.user, objects, _, _ = qc_fixture()
        self.client.force_login(self.user)
        other_apps_fixture()

    def objects_for(self, routes):
        """The first saved object of each model (whatever the QC fixture and defaults created)."""
        found = {}
        for model_admin, _, _ in routes:
            model = model_admin.model
            if model not in found:
                found[model] = model._default_manager.order_by('pk').first()
        return {model: obj for model, obj in found.items() if obj is not None}

    def test_get_never_writes(self):
        routes = admin_routes(exclude_app_labels={'qa'})
        bad, skipped, statuses = self.get_all(routes, self.objects_for(routes), {}, {})
        self.assertEqual(bad, {})
        self.assertGreaterEqual(len(statuses), OTHER_APPS_ROUTES_FLOOR)


class TestWriteDetector(TestCase):
    """The detector itself: every way a backend can write is flagged, reads aren't."""

    WRITES = (
        ('INSERT INTO "qa_test" ("name") VALUES (%s)', 'qa_test'),
        ('INSERT INTO qa_test (name) VALUES (%s)', 'qa_test'),
        ('INSERT INTO `qa_test` (`name`) VALUES (%s)', 'qa_test'),
        ('INSERT INTO [qa_test] ([name]) VALUES (%s)', 'qa_test'),
        ('INSERT INTO [dbo].[qa_test] ([name]) VALUES (%s)', 'qa_test'),
        ('INSERT INTO "public"."qa_test" ("name") VALUES (%s)', 'qa_test'),
        ('INSERT OR IGNORE INTO "qa_test" ("name") VALUES (%s)', 'qa_test'),
        ('INSERT OR REPLACE INTO "qa_test" ("name") VALUES (%s)', 'qa_test'),
        ('INSERT IGNORE INTO `qa_test` (`name`) VALUES (%s)', 'qa_test'),
        ('REPLACE INTO `qa_test` (`name`) VALUES (%s)', 'qa_test'),
        ('insert into qa_test (name) values (%s)', 'qa_test'),
        ('  \n INSERT INTO "qa_test" ("name") VALUES (%s)', 'qa_test'),
        ('UPDATE "qa_test" SET "name" = %s', 'qa_test'),
        ('UPDATE `qa_test` SET `name` = %s', 'qa_test'),
        ('UPDATE [qa_test] SET [name] = %s', 'qa_test'),
        ('UPDATE OR IGNORE "qa_test" SET "name" = %s', 'qa_test'),
        ('DELETE FROM "qa_test" WHERE "id" = %s', 'qa_test'),
        ('DELETE FROM `qa_test` WHERE `id` = %s', 'qa_test'),
        ('DELETE TOP(100) FROM [qa_test] WHERE [id] = %s', 'qa_test'),
        ('MERGE INTO [qa_test] AS t USING (VALUES (1)) AS s (id) ON t.id = s.id', 'qa_test'),
        ('MERGE [qa_test] AS t USING (VALUES (1)) AS s (id) ON t.id = s.id', 'qa_test'),
        ('WITH x AS (SELECT 1) UPDATE "qa_test" SET "name" = %s', 'qa_test'),
        ('WITH x AS (SELECT 1) DELETE FROM "qa_test"', 'qa_test'),
        ('WITH x AS (SELECT 1) INSERT INTO "qa_test" SELECT * FROM x', 'qa_test'),
        ('INSERT INTO "qa_test" ("name") VALUES (%s) ON CONFLICT DO UPDATE SET "name" = %s', 'qa_test'),
    )
    READS = (
        'SELECT "qa_test"."id" FROM "qa_test"',
        'SELECT 1 AS "a" FROM "qa_test" WHERE "qa_test"."name" = \'update\' LIMIT 1',
        'WITH x AS (SELECT 1) SELECT * FROM x',
        'SAVEPOINT "s1_x1"',
        'RELEASE SAVEPOINT "s1_x1"',
        'BEGIN',
    )

    def test_every_write_form_is_flagged_with_its_table(self):
        for sql, table in self.WRITES:
            with self.subTest(sql=sql):
                self.assertIsNotNone(write_kind(sql))
                self.assertEqual(write_table(sql), table)
                self.assertEqual(len(writes([{'sql': sql}])), 1)

    def test_reads_are_not_flagged(self):
        for sql in self.READS:
            with self.subTest(sql=sql):
                self.assertIsNone(write_kind(sql))
                self.assertEqual(writes([{'sql': sql}]), [])

    def test_the_allow_list_matches_however_the_table_is_quoted(self):
        for sql in (
            'UPDATE "django_session" SET "expire_date" = %s',
            'UPDATE `django_session` SET `expire_date` = %s',
            'UPDATE [django_session] SET [expire_date] = %s',
            'INSERT OR IGNORE INTO "django_session" ("session_key") VALUES (%s)',
        ):
            with self.subTest(sql=sql):
                self.assertEqual(writes([{'sql': sql}]), [])

    def test_a_real_bulk_create_with_ignore_conflicts_is_flagged(self):
        with CaptureQueriesContext(connection) as ctx:
            models.Category.objects.bulk_create(
                [models.Category(name='zz', slug='zz', description='', lft=0, rght=0, tree_id=0, level=0)],
                ignore_conflicts=True,
            )
        self.assertTrue(writes(ctx.captured_queries))


class TestQCGetNeverWritesCards(QCGetNeverWrites, TestCase):
    pass


@override_settings(QC_ADMIN_CLASSIC=True)
class TestQCGetNeverWritesClassic(QCGetNeverWrites, TestCase):
    pass


class TestOtherAppsGetNeverWrites(OtherAppsGetNeverWrites, TestCase):
    pass
