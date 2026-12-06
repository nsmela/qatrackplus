"""Guard tests for how the Import Test Pack page shows a pack's contents.

A .tpk file comes from outside the site, so its names and descriptions are
untrusted. testpack-import.js lists them with DataTables, which puts cell data
into the page as HTML (the cell itself, and its search index) unless a column
``render`` function escapes it.

These tests read the script's source; there is no JavaScript engine here to run
it, so they check how it is put together: every column has a renderer, the
renderers escape both the value shown and the value DataTables searches, and the
description column still lines up with the template. Whether the escaping works
in a browser is checked by ``TestTestPackImportShowsTextNotMarkup`` in
test_selenium.py (``--run-selenium``).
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
        self.assertRegex(defs, r'targets:\s*["\']_all["\'],\s*render:\s*renderText\b')
        self.assertRegex(defs, r'targets:\s*descriptionColumns\[tables\[i\]\],\s*render:\s*renderDescription\b')
        # The catch-all has to come last: DataTables lets the first match win
        self.assertLess(defs.index('renderDescription'), defs.index('renderText'))

    def test_display_and_filter_both_get_escaped_text(self):
        """DataTables writes both the "display" and the "filter" value as HTML.

        The filter value goes through a detached element's innerHTML whenever it
        contains "&", so escaping only "display" is not enough.
        """
        body = _function_body(self.source, 'textForType')
        branch = re.search(r'if\s*\(([^)]*)\)\s*\{\s*return\s+escapeHtml\(text\);', body)
        self.assertIsNotNone(branch, 'textForType() does not start by escaping')
        self.assertIn('"display"', branch.group(1))
        self.assertIn('"filter"', branch.group(1))

        # Both renderers turn the value into a string before it gets there
        for name in ('renderText', 'renderDescription'):
            self.assertRegex(
                _function_body(self.source, name), r'return textForType\((stripTags\()?asText\(data\)', name
            )
        self.assertIn('String(value)', _function_body(self.source, 'asText'))

    def test_escape_html_replaces_ampersands_first(self):
        """escapeHtml covers all five characters, with & first so entities are not escaped twice."""
        escape = _function_body(self.source, 'escapeHtml')
        replaced = re.findall(r'\.replace\(/(.)/g,\s*"(&[#\w]+;)"\)', escape)
        expected = {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}
        self.assertEqual(dict(replaced), expected, escape)
        self.assertEqual(replaced[0][0], '&', escape)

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

    def test_rows_go_in_through_the_renderers_only(self):
        """The script's own writes: one place adds rows, and nothing uses jQuery's .html().

        This covers only testpack-import.js itself. DataTables' internal HTML
        writes are covered by the renderer tests above.
        """
        self.assertEqual(len(re.findall(r'\.row\.add\(|\.rows\.add\(', self.source)), 1)
        self.assertNotRegex(self.source, r'\.html\(')
