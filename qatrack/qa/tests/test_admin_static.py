"""Guard tests for the static files used by the QA admin pages.

These catch two kinds of mistake when tidying up ``qatrack/admin_media``:
deleting a JS/CSS file that a QA admin ``Media`` class still loads, and
loading one of the two scripts kept only for classic mode anywhere else.

``test_admin.js`` (the Test page's show/hide-by-type script) and
``m2m_drag_admin_testlist.js`` (the Test List page's drag ordering) were
retired when the card pages replaced them, and came back with
settings.QC_ADMIN_CLASSIC, which keeps the old pages for sites that want them.
They target Django's stock form markup, so they must only load on those
classic pages: from ``TestAdmin.classic_media`` and
``TestListAdmin.classic_media`` and nowhere else.
"""

import os

from django.conf import settings
from django.contrib import admin
from django.contrib.staticfiles import finders
from django.test import SimpleTestCase, override_settings

import qatrack.qa.admin  # noqa: F401  (registers the QA admins)
from qatrack.qa import models

# script -> the one admin whose classic-mode Media loads it
CLASSIC_ONLY_SCRIPTS = {
    'test_admin.js': models.Test,
    'm2m_drag_admin_testlist.js': models.TestList,
}


def _media_paths(media):
    """Return every JS and CSS path a Django ``Media`` object refers to."""
    paths = [getattr(js, 'path', js) for js in media._js]
    for css_paths in media._css.values():
        paths.extend(getattr(css, 'path', css) for css in css_paths)
    return [str(p) for p in paths]


def _qa_admin_media():
    """Yield (admin name, Media) for every admin and inline defined in qatrack.qa.admin."""
    for model, model_admin in admin.site._registry.items():
        if type(model_admin).__module__ != 'qatrack.qa.admin':
            continue
        yield type(model_admin).__name__, model_admin.media
        for inline_cls in model_admin.inlines:
            if inline_cls.__module__ == 'qatrack.qa.admin':
                yield inline_cls.__name__, inline_cls(model, admin.site).media


class TestQAAdminStaticFiles(SimpleTestCase):

    def test_qa_admin_media_files_exist(self):
        """Every JS/CSS file listed in a QA admin Media class can be found by staticfiles."""
        checked = 0
        missing = []
        for name, media in _qa_admin_media():
            for path in _media_paths(media):
                if path.startswith(('http://', 'https://', '//', '/')):
                    continue
                checked += 1
                if not finders.find(path):
                    missing.append('%s: %s' % (name, path))
        self.assertGreater(checked, 0, 'No QA admin Media files were found to check')
        self.assertEqual(missing, [])

    @override_settings(QC_ADMIN_CLASSIC=True)
    def test_classic_admin_media_files_exist(self):
        """The same, for the Media classic mode loads (settings.QC_ADMIN_CLASSIC)."""
        self.test_qa_admin_media_files_exist()

    def test_classic_only_scripts_exist(self):
        for script in CLASSIC_ONLY_SCRIPTS:
            self.assertIsNotNone(finders.find('js/%s' % script), script)

    def test_classic_only_scripts_load_from_classic_media_only(self):
        """Card mode loads neither script; classic mode loads each on its own page only."""
        for classic in (False, True):
            with self.settings(QC_ADMIN_CLASSIC=classic):
                for name, media in _qa_admin_media():
                    paths = _media_paths(media)
                    for script, model in CLASSIC_ONLY_SCRIPTS.items():
                        wanted = classic and name == type(admin.site._registry[model]).__name__
                        with self.subTest(classic=classic, admin=name, script=script):
                            self.assertEqual('js/%s' % script in paths, wanted)

    def test_classic_only_scripts_not_referenced_elsewhere(self):
        """Outside the tests and the scripts themselves, only qatrack/qa/admin.py names them
        (its classic_media); no template or other module loads them."""
        root = settings.PROJECT_ROOT
        # qatrack/static is gitignored collectstatic output and may hold a stale copy
        collected = os.path.join(root, 'static')
        allowed = {os.path.join('qa', 'admin.py')} | {
            os.path.join('admin_media', 'js', script) for script in CLASSIC_ONLY_SCRIPTS
        }
        skip_dirs = {'__pycache__', 'node_modules', 'tests'}
        offenders = []
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [
                d for d in dirnames if d not in skip_dirs and os.path.join(dirpath, d) != collected
            ]
            for filename in filenames:
                if not filename.endswith(('.html', '.py', '.js', '.txt')):
                    continue
                full = os.path.join(dirpath, filename)
                rel = os.path.relpath(full, root)
                if rel in allowed:
                    continue
                with open(full, encoding='utf-8', errors='ignore') as f:
                    text = f.read()
                offenders.extend('%s: %s' % (rel, script) for script in CLASSIC_ONLY_SCRIPTS if script in text)
        self.assertEqual(offenders, [])
