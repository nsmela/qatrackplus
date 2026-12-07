"""Ids that match nothing, or can't be numbers at all, are refused politely.

An id in a form or a query string can be anything a browser sends. One that
names no object is a form error (or "not found"), never a server error.
"""

from django.contrib.auth.models import Group
from django.contrib.contenttypes.models import ContentType
from django.test import TestCase, override_settings
from django.urls import reverse

from qatrack.accounts.tests.utils import create_user
from qatrack.qa import models
from qatrack.qa.tests import utils as qa_utils

MISSING_IDS = ('99999', '2147483647', '2147483648', '9223372036854775807', '9223372036854775808')


class AssignmentObjectIdTests:
    """The Assign Test Lists to Units add page, for either design (see the classes at the bottom)."""

    def setUp(self):
        self.user = create_user(is_superuser=True, uname='user', pwd='pwd')
        self.client.force_login(self.user)
        self.unit = qa_utils.create_unit(name='Linac One')
        self.freq = qa_utils.create_frequency(name='Daily', slug='daily')
        self.group = Group.objects.create(name='Physics')
        self.test_list = qa_utils.create_test_list(name='Morning Output')
        self.cycle = qa_utils.create_cycle(test_lists=[self.test_list], name='Weekly Cycle')
        self.url = reverse('admin:qa_unittestcollection_add')

    def data(self, model, object_id):
        return {
            'content_type': ContentType.objects.get_for_model(model).pk,
            'object_id': object_id,
            'unit': self.unit.pk,
            'frequency': self.freq.pk,
            'due_date_0': '',
            'due_date_1': '',
            'auto_schedule': 'on',
            'active': 'on',
            'assigned_to': self.group.pk,
            'visible_to': [self.group.pk],
            '_save': 'Save',
        }

    def test_an_id_that_matches_nothing_is_a_form_error(self):
        for model in (models.TestList, models.TestListCycle):
            for object_id in MISSING_IDS:
                with self.subTest(model=model.__name__, object_id=object_id):
                    resp = self.client.post(self.url, self.data(model, object_id))
                    self.assertEqual(resp.status_code, 200)
                    self.assertTrue(resp.context['adminform'].form.errors.get('object_id'))
                    self.assertFalse(models.UnitTestCollection.objects.exists())

    def test_a_real_id_still_saves(self):
        for model, obj in ((models.TestList, self.test_list), (models.TestListCycle, self.cycle)):
            with self.subTest(model=model.__name__):
                resp = self.client.post(self.url, self.data(model, obj.pk))
                self.assertEqual(resp.status_code, 302)
                self.assertTrue(models.UnitTestCollection.objects.filter(object_id=obj.pk).exists())


class TestAssignmentObjectIdCards(AssignmentObjectIdTests, TestCase):
    pass


@override_settings(QC_ADMIN_CLASSIC=True)
class TestAssignmentObjectIdClassic(AssignmentObjectIdTests, TestCase):
    pass


class TestBuilderMachineDialogIds(TestCase):
    """The builder's Assign to Machine dialog uses the same form: its own ids are checked too."""

    def setUp(self):
        self.user = create_user(is_superuser=True, uname='user', pwd='pwd')
        self.client.force_login(self.user)

    def test_missing_test_list_is_not_found(self):
        url = reverse('admin:qa_testlist_assign_machine')
        for object_id in MISSING_IDS:
            with self.subTest(object_id=object_id):
                self.assertEqual(self.client.get(url, {'test_list': object_id}).status_code, 404)
