"""accounts.0001 copes with a missing internal user (issue #844).

The migration gives the "QATrack+ Internal" user a new random password. That user is
created by qa.0005, so if those migrations were faked, or the user was deleted, a bare
``.get()`` stopped the whole ``migrate`` with ``__fake__.DoesNotExist``.
"""

from importlib import import_module

from django.apps import apps
from django.contrib.auth.models import User
from django.test import TestCase

migration = import_module('qatrack.accounts.migrations.0001_initial')

INTERNAL = 'QATrack+ Internal'


class TestUpdateInternalPassword(TestCase):

    def test_a_missing_internal_user_is_skipped(self):
        # Renamed rather than deleted: the default fixtures' tolerances protect it.
        User.objects.filter(username=INTERNAL).update(username='renamed')
        migration.update_internal_pass(apps, None)
        assert not User.objects.filter(username=INTERNAL).exists()

    def test_an_existing_internal_user_gets_a_new_password(self):
        user, _ = User.objects.get_or_create(username=INTERNAL, defaults={'password': 'old'})
        old = user.password
        migration.update_internal_pass(apps, None)
        user.refresh_from_db()
        assert user.password != old
