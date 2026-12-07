
import pytest
from django.contrib.auth.models import Permission
from django.urls import reverse
from selenium.webdriver.common.by import By

from qatrack.accounts.tests.utils import create_group
from qatrack.qa.tests import utils as qa_utils
from qatrack.qa.tests.test_selenium import BaseQATests
from qatrack.service_log import models
from qatrack.service_log.tests import utils as sl_utils


@pytest.mark.selenium
class TestServiceEventForm(BaseQATests):
    """Direct create/edit coverage for the standalone Service Event form
    (/sl/event/create/, /sl/event/edit/<pk>/), which had none.

    TestPerformQC.test_perform_and_initiate_se covers only this form's
    "initiate from a QC session" shortcut embedded in the perform-QC page.
    `datetime_service` uses the same flatpickr/DateTimeInput widget family as
    the Fault form and the perform-QC page.
    """

    def setUp(self):
        super().setUp()

        # BaseQATests only creates self.user - build out enough permissions
        # and reference data for the service event form to be usable.
        self.group = create_group()
        for p in Permission.objects.all():
            self.group.permissions.add(p)
        self.user.groups.add(self.group)

        sl_utils.create_service_event_status(is_default=True)
        self.service_type = sl_utils.create_service_type()

        self.unit = qa_utils.create_unit()
        self.service_area = sl_utils.create_service_area()
        self.usa = sl_utils.create_unit_service_area(unit=self.unit, service_area=self.service_area)

    def test_create_service_event(self):
        """Create a service event directly via /sl/event/create/, not via the QC-page shortcut"""

        self.login()
        self.open(reverse('sl_new') + '?u=%d' % self.unit.pk)
        self.wait_for_ajax()

        self.select_by_index("id_service_area_field_fake", 1)
        self.wait_for_ajax()
        self.select_by_index("id_service_type", 1)
        self.execute_jquery_script("$('#id_datetime_service').focus()")
        self.wait_for_ajax()
        self.click_by_css_selector(".today")
        self.wait_for_ajax()
        self.send_keys("id_problem_description", "Something broke")
        self.send_keys("id_work_description", "Fixed it")

        se_count = models.ServiceEvent.objects.count()
        self.click("save-se")
        # A successful save redirects to the service log dashboard rather than
        # showing an alert-success banner in place, as the perform-QC flows do,
        # so wait for the navigation.
        self.wait.until(
            lambda d: d.current_url.rstrip('/').endswith('/servicelog'),
            "the browser to be redirected to /servicelog after a successful save",
        )
        self.wait_until(
            lambda: models.ServiceEvent.objects.count() == se_count + 1,
            "the service event to be saved",
        )

        assert models.ServiceEvent.objects.count() == se_count + 1
        se = models.ServiceEvent.objects.latest("pk")
        assert se.problem_description == "Something broke"
        assert se.work_description == "Fixed it"
        assert se.unit_service_area_id == self.usa.pk
        assert se.service_type_id == self.service_type.pk

    def test_edit_service_event(self):
        """Edit an existing service event via /sl/event/edit/<pk>/"""

        se = sl_utils.create_service_event(
            unit_service_area=self.usa,
            problem_description="Original problem",
        )

        self.login()
        self.open(reverse('sl_edit', kwargs={'pk': se.pk}))
        self.wait_for_ajax()

        # Check the existing value round-tripped into the field before
        # changing it: a date that loads back wrong is otherwise invisible
        # until something downstream disagrees.
        problem_field = self.driver.find_element(By.ID, "id_problem_description")
        assert problem_field.get_attribute("value") == "Original problem"

        problem_field.clear()
        problem_field.send_keys("Updated problem")

        self.click("save-se")
        # As with create, a successful save redirects to the service log
        # dashboard rather than showing an `alert-success` banner in place.
        self.wait.until(
            lambda d: d.current_url.rstrip('/').endswith('/servicelog'),
            "the browser to be redirected to /servicelog after a successful save",
        )
        self.wait_until(
            lambda: models.ServiceEvent.objects.get(pk=se.pk).problem_description == "Updated problem",
            "the edited problem description to be saved",
        )

        se.refresh_from_db()
        assert se.problem_description == "Updated problem"

    def test_template_rts_test_list_at_two_frequencies(self):
        """Applying a template adds a return to service row for each frequency its
        test list is assigned to the unit at, labelled with that frequency, and says
        which template test lists were left out because the unit doesn't have them
        (Issue #900)."""

        tl = qa_utils.create_test_list(name="6 MV Profiles")
        tl_once = qa_utils.create_test_list(name="Output Check")
        tl_missing = qa_utils.create_test_list(name="Not On This Unit")
        freq = qa_utils.create_frequency(name="Elekta PM", slug="elekta-pm")
        utc_pm = qa_utils.create_unit_test_collection(unit=self.unit, test_collection=tl, frequency=freq)
        utc_once = qa_utils.create_unit_test_collection(unit=self.unit, test_collection=tl_once, frequency=freq)
        utc_adhoc = qa_utils.create_unit_test_collection(unit=self.unit, test_collection=tl, null_frequency=True)

        template = models.ServiceEventTemplate.objects.create(
            name="Beam Repair", created_by=self.user, modified_by=self.user,
        )
        template.return_to_service_test_lists.add(tl, tl_once, tl_missing)

        self.login()
        self.open(reverse('sl_new'))
        # wait for the page script to have run, not just for jQuery to exist
        self.wait_until(
            lambda: self.execute_jquery_script(
                "return $('#id_unit_field_fake').hasClass('select2-hidden-accessible');"
            ),
            "the service event form script to initialise the unit field",
        )
        self.execute_jquery_script("$('#id_unit_field_fake').val(arguments[0]).change();", str(self.unit.pk))
        self.wait_until(
            lambda: self.execute_jquery_script(
                "return $('#id_service_event_template option[value=' + arguments[0] + ']').length === 1;",
                template.pk,
            ),
            "the template to be offered for the unit",
        )
        self.wait_for_ajax()
        self.execute_jquery_script("$('#id_service_event_template').val(arguments[0]).change();", str(template.pk))

        rows = self.execute_jquery_script(
            "return $('#rtsqa-tbody select.rtsqa-utc').map(function() {"
            "  return [[$(this).val(), $(this).find('option:selected').text(), $(this).prop('disabled')]];"
            "}).get();"
        )
        # only one of the two frequencies will be performed, so those rows stay
        # unlocked for the user to clear the other; a single assignment is locked
        assert sorted(rows) == sorted([
            [str(utc_pm.pk), "(Elekta PM) 6 MV Profiles", False],
            [str(utc_adhoc.pk), "(Ad Hoc) 6 MV Profiles", False],
            [str(utc_once.pk), "(Elekta PM) Output Check", True],
        ])

        skipped = self.driver.find_element(By.ID, "rtsqa-template-skipped")
        assert skipped.is_displayed()
        assert "Not On This Unit" in skipped.text




