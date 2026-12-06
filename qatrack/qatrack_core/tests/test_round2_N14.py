"""The admin home page and the per-app admin pages list the apps/models.

The home page's model list was removed upstream ("Removed main column in
admin", 26580c2a) because the nav sidebar lists the same apps. That left the
home page with no navigation where Django hides the sidebar (below 768px wide)
or when the user collapses it, and left /admin/<app>/ pages completely empty
(app_index.html extends index.html). The list is back; on the home page it is
hidden only while the nav sidebar is open on a wide window.
"""
import re

from django.contrib.sites.models import Site
from django.test import TestCase
from django.urls import reverse

from qatrack.accounts.tests.utils import create_user


def _content_main(html):
    match = re.search(r'<div id="content-main"([^>]*)>(.*?)</div>\s*<div id="content-related"', html, flags=re.S)
    if match is None:
        # app pages have no Recent Actions column
        match = re.search(r'<div id="content-main"([^>]*)>(.*)', html, flags=re.S)
    assert match is not None, "no #content-main on the page"
    return match.group(1), match.group(2)


class TestAdminIndexAppList(TestCase):

    def setUp(self):
        create_user(pwd="password")
        self.client.login(username="user", password="password")

    def test_index_lists_apps(self):
        resp = self.client.get(reverse("admin:index"))
        assert resp.status_code == 200
        attrs, body = _content_main(resp.content.decode())
        assert reverse("admin:app_list", args=("qa",)) in body
        assert reverse("admin:qa_testlist_changelist") in body
        assert reverse("admin:qa_testlist_add") in body
        # Home page only: hidden while the (equivalent) nav sidebar is open.
        assert 'class="qa-home-app-list"' in attrs

    def test_index_hides_list_only_beside_open_sidebar(self):
        html = self.client.get(reverse("admin:index")).content.decode()
        css = re.search(r"@media \(min-width: 768px\)\s*\{\s*\.main\.shifted \.qa-home-app-list\s*\{([^}]*)\}", html)
        assert css is not None
        assert "display: none" in css.group(1)

    def test_app_index_lists_models(self):
        resp = self.client.get(reverse("admin:app_list", args=("qa",)))
        assert resp.status_code == 200
        html = resp.content.decode()
        attrs, body = _content_main(html)
        assert reverse("admin:qa_testlist_changelist") in body
        assert reverse("admin:qa_test_changelist") in body
        # Always shown on app pages, and full width (no Recent Actions column).
        assert "qa-home-app-list" not in attrs
        assert re.search(r'id="content"\s+class="colM"', html)
        # Only this app's models are listed in the content.
        assert reverse("admin:auth_user_changelist") not in body

    def test_staff_without_permissions_is_told_so(self):
        create_user(is_superuser=False, uname="noperms", pwd="password")
        self.client.logout()
        self.client.login(username="noperms", password="password")
        resp = self.client.get(reverse("admin:index"))
        assert resp.status_code == 200
        assert "have permission to view or edit anything" in resp.content.decode()


class TestSitesAppIndexBreadcrumb(TestCase):
    """The Sites app page's breadcrumb says "Websites" in the user's language, as its change pages do"""

    def setUp(self):
        create_user(pwd="password")
        self.client.login(username="user", password="password")
        self.url = reverse("admin:app_list", args=("sites",))

    def _breadcrumbs(self, **headers):
        html = self.client.get(self.url, **headers).content.decode()
        match = re.search(r'<div class="breadcrumbs">(.*?)</div>', html, flags=re.S)
        assert match is not None
        return " ".join(re.sub(r"<[^>]+>", " ", match.group(1)).split())

    def test_english(self):
        assert self._breadcrumbs().endswith("Websites")

    def test_translated(self):
        crumbs = self._breadcrumbs(HTTP_ACCEPT_LANGUAGE="fr")
        assert crumbs.endswith("Sites Web")
        assert "Websites" not in crumbs

    def test_spanish(self):
        # Spanish translates the Sites app's own name ("Sitios"), which the checks must not depend on
        crumbs = self._breadcrumbs(HTTP_ACCEPT_LANGUAGE="es")
        assert crumbs.endswith("Sitios web")


class TestSitesChangePagesBreadcrumbs(TestCase):
    """The Sites change list and change form say "Websites" for the app and the model in every language.

    They used to compare the app's and model's verbose names, which are translated ("Sitios" in Spanish).
    """

    setUp = TestSitesAppIndexBreadcrumb.setUp
    _breadcrumbs = TestSitesAppIndexBreadcrumb._breadcrumbs

    def _crumbs_for(self, url, lang=None):
        self.url = url
        headers = {"HTTP_ACCEPT_LANGUAGE": lang} if lang else {}
        return self._breadcrumbs(**headers)

    def _urls(self):
        site = Site.objects.get_current()
        return (reverse("admin:sites_site_changelist"), reverse("admin:sites_site_change", args=[site.pk]))

    def test_english_pages(self):
        for url in self._urls():
            assert self._crumbs_for(url).count("Websites") == 2, url

    def test_spanish_pages(self):
        for url in self._urls():
            crumbs = self._crumbs_for(url, "es")
            assert crumbs.count("Sitios web") == 2, (url, crumbs)
            assert "Websites" not in crumbs
