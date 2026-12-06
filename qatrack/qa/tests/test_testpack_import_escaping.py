"""Guard tests for how the Import Test Pack page shows a pack's contents.

A .tpk file comes from outside the site, so its names and descriptions are
untrusted. testpack-import.js lists them with DataTables, which writes cell data
into the page as HTML unless a column ``render`` function escapes it.

These tests read the script's source; there is no JavaScript engine here to run
it. They catch the escaping being dropped, or the description column moving out
from under its renderer. Whether the escaping works in a browser is checked by
``TestTestPackImportShowsTextNotMarkup`` in test_selenium.py (``--run-selenium``).
"""

import os
import re

from django.conf import settings
from django.test import SimpleTestCase

SCRIPT = os.path.join(settings.PROJECT_ROOT, 'admin_media', 'js', 'testpack-import.js')
TEMPLATE = os.path.join(settings.PROJECT_ROOT, 'templates', 'admin', 'qa', 'testpack', 'import.html')


def _read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def _function_body(source, name):
    """The text of a top-level ``function name(...){ ... }`` up to its closing brace."""
    match = re.search(r'^function %s\(.*?^\}' % re.escape(name), source, re.S | re.M)
    assert match, '%s() not found in testpack-import.js' % name
    return match.group(0)


class TestTestPackImportEscaping(SimpleTestCase):
    def setUp(self):
        self.source = _read(SCRIPT)

    def test_every_column_has_an_escaping_renderer(self):
        """The DataTables set-up gives every column a renderer that escapes."""
        defs = re.search(r'columnDefs:\s*\[(.*?)\n\s*\],', self.source, re.S)
        self.assertIsNotNone(defs, 'the test pack tables have no columnDefs')
        defs = defs.group(1)
        self.assertRegex(defs, r'targets:\s*"_all",\s*render:\s*renderText')
        self.assertRegex(defs, r'targets:\s*descriptionColumns\[tables\[i\]\],\s*render:\s*renderDescription')
        # The catch-all has to come last: DataTables lets the first match win
        self.assertLess(defs.index('renderDescription'), defs.index('renderText'))

    def test_renderers_escape_display_text(self):
        """Both renderers coerce to a string and escape it before display."""
        for name in ('renderText', 'renderDescription'):
            body = _function_body(self.source, name)
            self.assertIn('type === "display"', body, name)
            self.assertRegex(body, r'escapeHtml\(asText\(data\)', name)

        self.assertIn('String(value)', _function_body(self.source, 'asText'))

        escape = _function_body(self.source, 'escapeHtml')
        for char, entity in (('&', '&amp;'), ('<', '&lt;'), ('>', '&gt;'), ('"', '&quot;'), ("'", '&#39;')):
            self.assertIn('"%s"' % entity, escape, 'escapeHtml does not escape %s' % char)

    def test_description_columns_match_the_template(self):
        """descriptionColumns points at each table's Description header in import.html."""
        mapping = re.search(r'var descriptionColumns = \{(.*?)\};', self.source)
        self.assertIsNotNone(mapping)
        columns = {k: int(v) for k, v in re.findall(r'(\w+):\s*(\d+)', mapping.group(1))}
        self.assertEqual(set(columns), {'tests', 'testlists', 'testlistcycles'})

        template = _read(TEMPLATE)
        for table, index in columns.items():
            thead = re.search(r'<table id="%s-table".*?<thead>(.*?)</thead>' % table, template, re.S)
            self.assertIsNotNone(thead, '%s-table not found in import.html' % table)
            headers = re.findall(r'<th>\{% trans "([^"]+)" %\}</th>', thead.group(1))
            self.assertEqual(headers.index('Description'), index, table)

    def test_no_other_route_into_the_page_as_html(self):
        """Rows go in one place only, and nothing writes pack data with jQuery's .html()."""
        self.assertEqual(len(re.findall(r'\.row\.add\(|\.rows\.add\(', self.source)), 1)
        self.assertNotRegex(self.source, r'\.html\(')
