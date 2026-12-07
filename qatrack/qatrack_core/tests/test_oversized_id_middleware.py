"""OversizedIdMiddleware: an admin request with an id too large for the database is a 400, not a 500."""

from unittest import mock

from django.contrib import admin
from django.contrib.auth.models import Group
from django.contrib.contenttypes.models import ContentType
from django.db import DataError, connection
from django.http import HttpResponse
from django.test import TestCase, override_settings
from django.test.utils import modify_settings, override_script_prefix
from django.urls import path, resolve, reverse

from qatrack import urls as qatrack_urls
from qatrack.accounts.tests.utils import create_user
from qatrack.middleware import oversized_ids
from qatrack.qa import models as qa_models
from qatrack.qa.tests import utils as qa_utils

MIDDLEWARE_PATH = 'qatrack.middleware.oversized_ids.OversizedIdMiddleware'
LOGGER = 'qatrack.middleware.oversized_ids'

# 2**63 + 5 (just past SQLite's INTEGER) and forty nines.
HUGE_IDS = (str(2**63 + 5), '9' * 40)


# --- driver exception shapes, for the backends this sandbox cannot run -------
#
# Each mirrors the attributes the middleware reads, as the driver documents them.


class PsycopgError(Exception):
    """psycopg 3: ``psycopg.Error.sqlstate`` is None unless the server sent one.

    Subclasses in ``psycopg.errors`` carry it as a class attribute, e.g.
    NumericValueOutOfRange.sqlstate == '22003'
    (https://www.psycopg.org/psycopg3/docs/api/errors.html).
    """

    sqlstate = None


class PsycopgNumericValueOutOfRange(PsycopgError):
    sqlstate = '22003'


class PsycopgStringDataRightTruncation(PsycopgError):
    sqlstate = '22001'


class Psycopg2Error(Exception):
    """psycopg2: the SQLSTATE is ``Error.pgcode`` (https://www.psycopg.org/docs/module.html#psycopg2.Error.pgcode)."""

    def __init__(self, message, pgcode):
        super().__init__(message)
        self.pgcode = pgcode


class MySQLdbDataError(Exception):
    """mysqlclient: ``MySQLdb.DataError(errno, message)``; _mysql.c raises it with the server's error number."""


class PyodbcDataError(Exception):
    """pyodbc: ``pyodbc.DataError(sqlstate, message)`` for SQLSTATE class 22, the SQL Server native
    error number in the message's parentheses (https://github.com/mkleehammer/pyodbc/wiki/Exceptions)."""


def as_django_data_error(cause):
    """Wrap a driver exception as django.db.utils.DatabaseErrorWrapper does: same args, ``from`` the cause."""
    try:
        try:
            raise cause
        except Exception as exc:
            raise DataError(*exc.args) from exc
    except DataError as wrapped:
        return wrapped


PG3_OUT_OF_RANGE = PsycopgNumericValueOutOfRange('integer out of range')
MSSQL_8115 = PyodbcDataError(
    '22003',
    '[22003] [Microsoft][ODBC Driver 18 for SQL Server][SQL Server]Arithmetic overflow error converting '
    'expression to data type int. (8115) (SQLExecDirectW)',
)


class TestOutOfRangeMatcher(TestCase):
    """out_of_range_limit() answers only the out-of-range errors, per backend."""

    def assertMatches(self, exc, limit):
        self.assertEqual(oversized_ids.out_of_range_limit(exc), limit)

    def assertNoMatch(self, exc):
        self.assertIsNone(oversized_ids.out_of_range_limit(exc))

    def test_sqlite(self):
        self.assertMatches(OverflowError('Python int too large to convert to SQLite INTEGER'), 2**63 - 1)
        for message in ('int too large to convert to float', 'Python int too large to convert to C long', ''):
            with self.subTest(message=message):
                self.assertNoMatch(OverflowError(message))

    def test_sqlite_driver_really_says_that(self):
        """The message is matched exactly, so check it against the driver itself."""
        import sqlite3

        with self.assertRaises(OverflowError) as raised:
            sqlite3.connect(':memory:').execute('select ?', (2**63,))
        self.assertMatches(raised.exception, 2**63 - 1)

    def test_postgresql_psycopg3(self):
        self.assertMatches(as_django_data_error(PG3_OUT_OF_RANGE), 2**31 - 1)
        self.assertNoMatch(as_django_data_error(PsycopgStringDataRightTruncation('value too long')))
        # raised by psycopg itself rather than the server: no SQLSTATE
        self.assertNoMatch(as_django_data_error(PsycopgError('integer out of range')))

    def test_postgresql_psycopg2(self):
        self.assertMatches(as_django_data_error(Psycopg2Error('integer out of range', '22003')), 2**31 - 1)
        self.assertNoMatch(as_django_data_error(Psycopg2Error('invalid input syntax', '22P02')))

    def test_mysql(self):
        for errno in (1264, 1690):
            with self.subTest(errno=errno):
                cause = MySQLdbDataError(errno, "Out of range value for column 'id' at row 1")
                self.assertMatches(as_django_data_error(cause), 2**31 - 1)
        # 1406 Data too long: still a DataError, not ours
        self.assertNoMatch(as_django_data_error(MySQLdbDataError(1406, "Data too long for column 'name'")))

    def test_sql_server(self):
        self.assertMatches(as_django_data_error(MSSQL_8115), 2**31 - 1)
        for native in ('220', '248'):
            with self.subTest(native=native):
                cause = PyodbcDataError('22003', '[22003] [SQL Server]Arithmetic overflow error. (%s)' % native)
                self.assertMatches(as_django_data_error(cause), 2**31 - 1)
        # right SQLSTATE, another native error (232 is a float overflow)
        self.assertNoMatch(as_django_data_error(PyodbcDataError('22003', '[22003] Arithmetic overflow (232)')))
        # string truncation, which shares SQLSTATE class 22
        self.assertNoMatch(
            as_django_data_error(PyodbcDataError('22001', 'String or binary data would be truncated. (8152)'))
        )

    def test_message_alone_is_never_enough(self):
        self.assertNoMatch(DataError('integer out of range'))
        self.assertNoMatch(DataError("Out of range value for column 'id'"))
        self.assertNoMatch(ValueError('Python int too large to convert to SQLite INTEGER'))

    def test_other_exceptions(self):
        self.assertNoMatch(ValueError('x'))
        self.assertNoMatch(as_django_data_error(ValueError('x')))


class TestOversizedParameterNames(TestCase):
    """Only a value int() would read as beyond the column's range counts."""

    def test_values(self):
        too_large = oversized_ids._too_large
        self.assertTrue(too_large(str(2**63), 2**63 - 1))
        self.assertTrue(too_large(' -%d ' % (2**63 * 10), 2**63 - 1))
        self.assertTrue(too_large(str(2**31), 2**31 - 1))
        self.assertFalse(too_large(str(2**31 - 1), 2**31 - 1))
        self.assertFalse(too_large(str(2**63 - 1), 2**63 - 1))
        for value in ('abc', '1e40', '9' * 5000, '', None, 2**70):
            with self.subTest(value=value):
                self.assertFalse(too_large(value, 2**31 - 1))


def _lookup_view(request):
    """A query with whatever id the request gave, as a ModelChoiceField would."""
    qa_models.Test.objects.filter(pk=request.GET.get('id', '1')).exists()
    return HttpResponse('ok')


def _float_overflow_view(request):
    raise OverflowError('int too large to convert to float')


def _server_side_overflow_view(request):
    """The request is ordinary; the code makes the number up. A bug, so a 500."""
    qa_models.Test.objects.filter(pk=2**64).exists()
    return HttpResponse('ok')


def _data_error_view(request):
    raise as_django_data_error(PG3_OUT_OF_RANGE)


def _other_data_error_view(request):
    raise as_django_data_error(PsycopgStringDataRightTruncation('value too long for type character varying(255)'))


class OversizedAdminSite(admin.AdminSite):
    """An admin site of its own: application namespace ``admin``, like any AdminSite."""

    def get_urls(self):
        return [
            path('lookup/', _lookup_view),
            path('float/', _float_overflow_view),
            path('server-side/', _server_side_overflow_view),
            path('data-error/', _data_error_view),
            path('other-data-error/', _other_data_error_view),
            # its index and the rest, which the site's templates link to
            *super().get_urls(),
        ]


urlpatterns = [
    path('oversized-admin/', OversizedAdminSite(name='oversized_admin').urls),
    # the same views outside any admin site
    path('elsewhere/lookup/', _lookup_view),
    path('elsewhere/data-error/', _data_error_view),
    # under the admin's path, but not an admin view
    path('admin/not-the-admin/lookup/', _lookup_view),
    # and the whole site, for the pages the 400 template links to
    *qatrack_urls.urlpatterns,
]

handler400 = 'qatrack.qatrack_core.views.handle_400'


@override_settings(ROOT_URLCONF=__name__)
class TestWhatPropagates(TestCase):
    """Anything but an out-of-range error carried by an admin request is left alone."""

    def setUp(self):
        create_user(is_superuser=True, uname='user', pwd='pwd')
        self.client.login(username='user', password='pwd')

    def test_oversized_lookup_under_admin_is_400(self):
        with self.assertLogs(LOGGER, 'WARNING') as logs:
            resp = self.client.get('/oversized-admin/lookup/', {'id': HUGE_IDS[1]})
        self.assertEqual(resp.status_code, 400)
        self.assertIn('GET:id', logs.output[0])
        self.assertIn('user', logs.output[0])
        self.assertNotIn(HUGE_IDS[1], logs.output[0])

    def test_data_error_with_oversized_request_is_400(self):
        resp = self.client.get('/oversized-admin/data-error/', {'id': str(2**31)})
        self.assertEqual(resp.status_code, 400)

    def test_data_error_with_ordinary_request_propagates(self):
        with self.assertRaises(DataError):
            self.client.get('/oversized-admin/data-error/', {'id': str(2**31 - 1)})

    def test_other_data_error_propagates(self):
        with self.assertRaises(DataError):
            self.client.get('/oversized-admin/other-data-error/', {'id': HUGE_IDS[1]})

    def test_other_overflow_error_propagates(self):
        with self.assertRaises(OverflowError):
            self.client.get('/oversized-admin/float/', {'id': HUGE_IDS[1]})

    def test_server_side_overflow_with_ordinary_request_propagates(self):
        with self.assertRaises(OverflowError):
            self.client.get('/oversized-admin/server-side/', {'id': '5'})

    def test_non_admin_urls_untouched(self):
        with self.assertRaises(OverflowError):
            self.client.get('/elsewhere/lookup/', {'id': HUGE_IDS[1]})
        with self.assertRaises(DataError):
            self.client.get('/elsewhere/data-error/', {'id': HUGE_IDS[1]})

    def test_only_admin_views_by_namespace_not_by_path(self):
        with self.assertRaises(OverflowError):
            self.client.get('/admin/not-the-admin/lookup/', {'id': HUGE_IDS[1]})

    def test_builder_endpoints_are_in_the_admin_namespace(self):
        """The builder's dialogs come from TestListAdmin.get_urls, so the namespace covers them."""
        with override_settings(ROOT_URLCONF='qatrack.urls'):
            for name in ('qa_testlist_assign_machine', 'qa_testlist_add_test_row', 'qa_testlistcycle_add_row'):
                with self.subTest(name=name):
                    self.assertIn('admin', resolve(reverse('admin:%s' % name)).app_names)
            uti_url = reverse('admin:qa_testlist_machine_ref_tol', args=[1])
            self.assertIn('admin', resolve(uti_url).app_names)

    def test_htmx_and_xhr_get_a_plain_400(self):
        for headers in ({'HTTP_HX_REQUEST': 'true'}, {'HTTP_X_REQUESTED_WITH': 'XMLHttpRequest'}):
            with self.subTest(headers=headers):
                resp = self.client.get('/oversized-admin/lookup/', {'id': HUGE_IDS[0]}, **headers)
                self.assertEqual(resp.status_code, 400)
                self.assertNotIn('site_error.html', [t.name for t in resp.templates])

    def test_page_uses_the_project_400_handler(self):
        resp = self.client.get('/oversized-admin/lookup/', {'id': HUGE_IDS[0]})
        self.assertEqual(resp.status_code, 400)
        self.assertTemplateUsed(resp, 'site_error.html')


class AdminPostMixin:
    def setUp(self):
        self.user = create_user(is_superuser=True, uname='user', pwd='pwd')
        self.client.login(username='user', password='pwd')
        self.group = Group.objects.create(name='Therapists')

    def assertBadRequest(self, url, data, **extra):
        """400 with the middleware; and without it, the overflow really is raised (a 500)."""
        with self.assertLogs(LOGGER, 'WARNING'):
            resp = self.client.post(url, data, **extra)
        self.assertEqual(resp.status_code, 400)
        with modify_settings(MIDDLEWARE={'remove': MIDDLEWARE_PATH}):
            # a new client: each one loads MIDDLEWARE once, on its first request
            client = self.client_class()
            client.force_login(self.user)
            with self.assertRaises(OverflowError):
                client.post(url, data, **extra)
        # the connection is still usable for the next query in the same test
        self.assertFalse(connection.needs_rollback)
        self.assertTrue(qa_models.TestList.objects.exists())


class TestTestListPages(AdminPostMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.tl = qa_utils.create_test_list(name='Oversized ids')
        self.test = qa_utils.create_test(name='oversized test')
        self.membership = qa_utils.create_test_list_membership(test_list=self.tl, test=self.test, order=0)
        self.child = qa_utils.create_test_list(name='Oversized child')
        qa_utils.create_test_list_membership(test_list=self.child, test=qa_utils.create_test(name='child test'))
        self.sublist = qa_utils.create_sublist(parent_test_list=self.tl, child_test_list=self.child, order=1)
        self.url = reverse('admin:qa_testlist_change', args=(self.tl.pk,))

    def _data(self, **extra):
        data = {
            'name': self.tl.name,
            'slug': 'oversized-ids',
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
            '_save': 'Save',
        }
        data.update(extra)
        return data

    def test_oversized_inline_ids_are_400_and_change_nothing(self):
        for field in ('testlistmembership_set-0-id', 'children-0-id'):
            for huge in HUGE_IDS:
                with self.subTest(field=field, id=huge):
                    self.assertBadRequest(self.url, self._data(name='Renamed', **{field: huge}))
                    self.tl.refresh_from_db()
                    self.assertEqual(self.tl.name, 'Oversized ids')

    def test_valid_data_still_saves(self):
        resp = self.client.post(self.url, self._data(name='Renamed'))
        self.assertEqual(resp.status_code, 302, resp.context and resp.context['errors'])
        self.tl.refresh_from_db()
        self.assertEqual(self.tl.name, 'Renamed')

    def test_connection_usable_with_atomic_requests(self):
        """ATOMIC_REQUESTS wraps the view; the 400 comes after that block rolled back."""
        with mock.patch.dict(connection.settings_dict, {'ATOMIC_REQUESTS': True}):
            resp = self.client.post(self.url, self._data(name='Renamed', **{'children-0-id': HUGE_IDS[0]}))
            self.assertEqual(resp.status_code, 400)
            self.assertFalse(connection.needs_rollback)
            # the next request on the same connection saves
            resp = self.client.post(self.url, self._data(name='Renamed'))
            self.assertEqual(resp.status_code, 302)
        self.tl.refresh_from_db()
        self.assertEqual(self.tl.name, 'Renamed')

    def test_sub_path(self):
        """Served under /qatrack/: the URL namespace does not depend on the path it was served under."""
        with override_settings(FORCE_SCRIPT_NAME='/qatrack'), override_script_prefix('/qatrack/'):
            self.assertTrue(reverse('admin:index').startswith('/qatrack/'))
            resp = self.client.post(self.url.replace('/qatrack', ''), self._data(**{'children-0-id': HUGE_IDS[1]}))
            self.assertEqual(resp.status_code, 400)

    def test_reference_and_tolerance_dialog(self):
        unit = qa_utils.create_unit()
        uti = qa_utils.create_unit_test_info(unit=unit, test=self.test, assigned_to=self.group)
        url = reverse('admin:qa_testlist_machine_ref_tol', args=[uti.pk])
        for huge in HUGE_IDS:
            with self.subTest(id=huge):
                self.assertBadRequest(url, {'tolerance': huge, 'reference_value': '1', 'comment': 'x'})
        uti.refresh_from_db()
        self.assertIsNone(uti.tolerance_id)
        # valid data saves
        tol = qa_utils.create_tolerance()
        resp = self.client.post(url, {'tolerance': tol.pk, 'reference_value': '1', 'comment': 'ok'})
        self.assertEqual(resp.status_code, 200, resp.content)
        uti.refresh_from_db()
        self.assertEqual(uti.tolerance_id, tol.pk)

    def test_assign_to_machine_dialog(self):
        unit = qa_utils.create_unit()
        freq = qa_utils.create_frequency()
        url = reverse('admin:qa_testlist_assign_machine')

        def data(**extra):
            d = {
                'test_list': self.tl.pk,
                'unit': unit.pk,
                'frequency': freq.pk,
                'assigned_to': self.group.pk,
                'visible_to': [self.group.pk],
                'active': 'on',
            }
            d.update(extra)
            return d

        for field in ('frequency', 'assigned_to', 'visible_to'):
            for huge in HUGE_IDS:
                with self.subTest(field=field, id=huge):
                    self.assertBadRequest(url, data(**{field: huge}))
        self.assertFalse(qa_models.UnitTestCollection.objects.exists())
        resp = self.client.post(url, data())
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertTrue(resp.json()['ok'])
        self.assertEqual(qa_models.UnitTestCollection.objects.count(), 1)


class TestCyclePage(AdminPostMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.tl = qa_utils.create_test_list(name='Cycle day')
        qa_utils.create_test_list_membership(test_list=self.tl, test=qa_utils.create_test(name='cycle test'))
        self.cycle = qa_utils.create_cycle(test_lists=[self.tl], name='Oversized cycle')
        self.membership = self.cycle.testlistcyclemembership_set.get()
        self.url = reverse('admin:qa_testlistcycle_change', args=(self.cycle.pk,))

    def _data(self, **extra):
        prefix = 'testlistcyclemembership_set'
        data = {
            'name': 'Renamed cycle',
            'slug': 'oversized-cycle',
            'description': '',
            'javascript': '',
            'drop_down_label': 'Choose Day',
            'day_option_text': 'day',
            '%s-TOTAL_FORMS' % prefix: '1',
            '%s-INITIAL_FORMS' % prefix: '1',
            '%s-MIN_NUM_FORMS' % prefix: '0',
            '%s-MAX_NUM_FORMS' % prefix: '1000',
            '%s-0-id' % prefix: self.membership.pk,
            '%s-0-cycle' % prefix: self.cycle.pk,
            '%s-0-test_list' % prefix: self.tl.pk,
            '%s-0-order' % prefix: 0,
            'attachment_set-TOTAL_FORMS': 0,
            'attachment_set-INITIAL_FORMS': 0,
            'attachment_set-MIN_NUM_FORMS': 0,
            'attachment_set-MAX_NUM_FORMS': 1000,
            '_save': 'Save',
        }
        data.update(extra)
        return data

    def test_oversized_membership_id(self):
        for huge in HUGE_IDS:
            with self.subTest(id=huge):
                self.assertBadRequest(self.url, self._data(**{'testlistcyclemembership_set-0-id': huge}))
        self.cycle.refresh_from_db()
        self.assertEqual(self.cycle.name, 'Oversized cycle')

    def test_valid_data_still_saves(self):
        resp = self.client.post(self.url, self._data())
        self.assertEqual(resp.status_code, 302, resp.context and resp.context['errors'])
        self.cycle.refresh_from_db()
        self.assertEqual(self.cycle.name, 'Renamed cycle')


class TestAssignTestListsToUnits(AdminPostMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.tl = qa_utils.create_test_list(name='Assigned list')
        self.unit = qa_utils.create_unit()
        self.freq = qa_utils.create_frequency()
        self.tl_ct = ContentType.objects.get_for_model(qa_models.TestList)

    def _data(self, **extra):
        data = {
            'content_type': self.tl_ct.pk,
            'object_id': self.tl.pk,
            'unit': self.unit.pk,
            'frequency': self.freq.pk,
            'assigned_to': self.group.pk,
            'visible_to': [self.group.pk],
            'auto_schedule': 'on',
            'active': 'on',
            '_save': 'Save',
        }
        data.update(extra)
        return data

    def test_add(self):
        url = reverse('admin:qa_unittestcollection_add')
        for huge in HUGE_IDS:
            with self.subTest(id=huge):
                self.assertBadRequest(url, self._data(visible_to=[self.group.pk, huge]))
        self.assertFalse(qa_models.UnitTestCollection.objects.exists())
        self.assertEqual(self.client.post(url, self._data()).status_code, 302)
        self.assertEqual(qa_models.UnitTestCollection.objects.count(), 1)

    def test_change(self):
        utc = qa_utils.create_unit_test_collection(
            unit=self.unit,
            frequency=self.freq,
            test_collection=self.tl,
            assigned_to=self.group,
        )
        url = reverse('admin:qa_unittestcollection_change', args=(utc.pk,))
        for huge in HUGE_IDS:
            with self.subTest(id=huge):
                self.assertBadRequest(url, self._data(visible_to=[huge], active=''))
        utc.refresh_from_db()
        self.assertTrue(utc.active)
        self.assertEqual(self.client.post(url, self._data(active='')).status_code, 302)
        utc.refresh_from_db()
        self.assertFalse(utc.active)

    def test_changelist_list_editable(self):
        utc = qa_utils.create_unit_test_collection(
            unit=self.unit,
            frequency=self.freq,
            test_collection=self.tl,
            assigned_to=self.group,
        )
        url = reverse('admin:qa_unittestcollection_changelist')

        def data(pk, active):
            d = {
                'form-TOTAL_FORMS': '1',
                'form-INITIAL_FORMS': '1',
                'form-MIN_NUM_FORMS': '0',
                'form-MAX_NUM_FORMS': '1000',
                'form-0-id': pk,
                '_save': 'Save',
            }
            if active:
                d['form-0-active'] = 'on'
            return d

        for huge in HUGE_IDS:
            with self.subTest(id=huge):
                self.assertBadRequest(url, data(huge, False))
        utc.refresh_from_db()
        self.assertTrue(utc.active)
        self.assertEqual(self.client.post(url, data(utc.pk, False)).status_code, 302)
        utc.refresh_from_db()
        self.assertFalse(utc.active)
