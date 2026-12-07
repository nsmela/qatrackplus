"""safe_next_url: a page's ?next= is followed only to a page on this site."""

from django.test import RequestFactory, SimpleTestCase

from qatrack.qatrack_core.utils import safe_next_url


class TestSafeNextUrl(SimpleTestCase):
    def next_of(self, value, secure=False, **kwargs):
        request = RequestFactory().get('/page/', {'next': value} if value is not None else {}, secure=secure)
        return safe_next_url(request, 'default', **kwargs)

    def test_pages_on_this_site_are_followed(self):
        for value in ('/qa/', '/admin/qa/testlist/?q=a&o=1', 'admin/qa/', 'http://testserver/admin/'):
            with self.subTest(value=value):
                self.assertEqual(self.next_of(value), value)

    def test_anything_else_is_the_default(self):
        for value in (
            None,
            '',
            'https://example.com/',
            '//example.com/',
            '/\\example.com/',
            '\\\\example.com',
            'http:///example.com',
            'javascript:alert(1)',
            ' //example.com',
            'ftp://testserver/x',
        ):
            with self.subTest(value=value):
                self.assertEqual(self.next_of(value), 'default')

    def test_an_https_page_only_goes_to_https(self):
        self.assertEqual(self.next_of('http://testserver/qa/', secure=True), 'default')
        self.assertEqual(self.next_of('https://testserver/qa/', secure=True), 'https://testserver/qa/')

    def test_another_parameter(self):
        request = RequestFactory().get('/page/', {'back': '/qa/', 'next': 'https://example.com/'})
        self.assertEqual(safe_next_url(request, param='back'), '/qa/')
        self.assertIsNone(safe_next_url(request))
