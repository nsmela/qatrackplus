"""Answer an admin request with an id too large for the database with a 400, not a 500.

A hand-edited admin request can carry an integer far larger than any database
column holds, for example ``children-0-id=99999999999999999999``. Stock Django
fields pass it straight to a query (an inline formset's hidden ``-id`` field, a
many-to-many field, a ``list_editable`` changelist's ``form-N-id``, any
ModelChoiceField), and the database driver refuses it with an OverflowError
(SQLite) or a DataError (PostgreSQL, MySQL, SQL Server). Django 4.2 lets that
become a 500 and a traceback email. Django 5.0 stops ``exact``, ``gt`` and the
other comparisons from sending such a value (ticket #27397), but not ``__in``,
which ModelMultipleChoiceField uses, so an upgrade alone would not cover it.

Nothing is written when this happens, so it is a clean error page we are after,
not a security fix. The match is deliberately narrow: only the out-of-range
errors below, only for the admin site's views, and only when the request
really did carry an integer too large for the column. Anything else still
propagates, so a real bug still gives a 500 and a traceback.
"""

import logging
import re

from django.core.exceptions import BadRequest
from django.core.handlers.exception import get_exception_response
from django.db import DataError
from django.http import HttpResponseBadRequest
from django.urls import get_resolver, get_urlconf

logger = logging.getLogger(__name__)

# The widest integer columns: SQLite's INTEGER and everyone's BIGINT are signed
# 64-bit. PostgreSQL, MySQL and SQL Server primary keys made by AutoField are
# signed 32-bit, so a DataError is checked against that narrower range.
INT64_MAX = 2**63 - 1
INT32_MAX = 2**31 - 1

# CPython's sqlite3 module raises this, and only this, when a bound parameter
# does not fit SQLite's 64-bit INTEGER (Modules/_sqlite/util.c,
# _pysqlite_long_as_int64). It has no error code, so the exact text is matched.
SQLITE_OVERFLOW_MESSAGE = 'Python int too large to convert to SQLite INTEGER'

# PostgreSQL SQLSTATE 22003 numeric_value_out_of_range ("integer out of range",
# "value ... is out of range for type integer"). psycopg 3 has it as
# Error.sqlstate, psycopg2 as Error.pgcode.
POSTGRES_OUT_OF_RANGE = '22003'

# MySQL ER_WARN_DATA_OUT_OF_RANGE (1264, "Out of range value for column") and
# ER_DATA_OUT_OF_RANGE (1690, "BIGINT value is out of range"). mysqlclient puts
# the error number first in the exception's args: (errno, message).
MYSQL_OUT_OF_RANGE = frozenset({1264, 1690})

# SQL Server through pyodbc (mssql-django): args are (SQLSTATE, message), and the
# native error number is only in the message, as "(8115)". SQLSTATE 22003 is
# "numeric value out of range"; 8115 is "Arithmetic overflow error converting
# ... to data type ...", 220 "Arithmetic overflow error for data type ...", and
# 248 "The conversion of the ... value ... overflowed an int column".
ODBC_OUT_OF_RANGE = '22003'
MSSQL_NATIVE_RE = re.compile(r'\((8115|220|248)\)')


def out_of_range_limit(exc):
    """Return the largest integer the failing column could have held, or None.

    None means ``exc`` is not one of the out-of-range errors this middleware
    answers, and must propagate untouched.
    """
    if type(exc) is OverflowError:
        return INT64_MAX if str(exc) == SQLITE_OVERFLOW_MESSAGE else None
    if isinstance(exc, DataError) and _is_out_of_range_cause(exc.__cause__):
        return INT32_MAX
    return None


def _is_out_of_range_cause(cause):
    """Is the driver exception under a Django DataError one of the out-of-range codes?"""
    if cause is None:
        return False
    # PostgreSQL: psycopg 3, then psycopg2
    sqlstate = getattr(cause, 'sqlstate', None) or getattr(cause, 'pgcode', None)
    if sqlstate is not None:
        return sqlstate == POSTGRES_OUT_OF_RANGE
    args = getattr(cause, 'args', ())
    if not args:
        return False
    # MySQL: mysqlclient's (errno, message)
    if isinstance(args[0], int) and not isinstance(args[0], bool):
        return args[0] in MYSQL_OUT_OF_RANGE
    # SQL Server: pyodbc's (SQLSTATE, message), native error number in the message
    if args[0] == ODBC_OUT_OF_RANGE and len(args) > 1 and isinstance(args[1], str):
        return MSSQL_NATIVE_RE.search(args[1]) is not None
    return False


def _too_large(value, limit):
    """Is ``value`` a string Django would read as an integer beyond +/- ``limit``?

    int() is what the model field's get_prep_value uses, so it decides: it allows
    a sign, surrounding spaces and underscores, just as the query would.
    """
    if not isinstance(value, str) or len(value) < len(str(limit)):
        return False
    try:
        return abs(int(value)) > limit
    except ValueError:
        return False


def oversized_parameter_names(request, limit):
    """The names of the GET, POST and URL parameters holding an integer beyond ``limit``."""
    names = []
    sources = [('GET', request.GET)]
    if request.method == 'POST':
        try:
            sources.append(('POST', request.POST))
        except Exception:  # an unreadable body is not ours to report on
            pass
    for source, data in sources:
        for name, values in data.lists():
            if any(_too_large(v, limit) for v in values):
                names.append('%s:%s' % (source, name))
    match = getattr(request, 'resolver_match', None)
    if match is not None:
        url_values = list(match.kwargs.items()) + [(str(i), v) for i, v in enumerate(match.args)]
        names.extend('URL:%s' % name for name, value in url_values if _too_large(value, limit))
    return names


def is_admin_request(request):
    """Was the request routed to an admin site's view?

    Decided by the URL's application namespace, which every AdminSite's URLs
    (including the views a ModelAdmin adds in get_urls, such as the Test List
    builder's dialogs) carry as ``admin``. Being URL routing, not a path
    comparison, it works the same when QATrack+ is served under a sub-path
    (FORCE_SCRIPT_NAME).
    """
    match = getattr(request, 'resolver_match', None)
    return match is not None and 'admin' in match.app_names


class OversizedIdMiddleware:
    """Turn an admin request's too-large integer into a 400 page instead of a 500.

    Must come after AuthenticationMiddleware (it logs the user). It is last in
    MIDDLEWARE so its process_exception is the first to see the view's exception.
    By then the view has returned, so any atomic block around it, ATOMIC_REQUESTS
    or the admin's own, has already rolled back, and the connection is usable.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_exception(self, request, exception):
        limit = out_of_range_limit(exception)
        if limit is None or not is_admin_request(request):
            return None
        names = oversized_parameter_names(request, limit)
        if not names:
            # The request didn't carry the number: a real bug, so a real 500.
            return None
        logger.warning(
            'Bad request: an integer too large for the database in %s %s (user %s, parameters %s)',
            request.method,
            request.path,
            getattr(request, 'user', None),
            ', '.join(sorted(names)),
        )
        if request.headers.get('HX-Request') == 'true' or request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return HttpResponseBadRequest()
        bad_request = BadRequest('An integer too large for the database')
        return get_exception_response(request, get_resolver(get_urlconf()), 400, bad_request)
