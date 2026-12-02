"""Each scheduled email is claimed before it is sent, so a second copy of its task does nothing (issue #919).

The task queue can hand out the same task twice: with the ORM broker, a task's lease
starts when the cluster pulls it from the database, so a task left waiting behind slow
ones can outlive its lease and be handed out again.
"""

from django.test import TestCase, override_settings
from django.utils import timezone

from qatrack.qatrack_core import tasks
from qatrack.qatrack_core.models import ScheduledDelivery

KEY = 'qatrack.reports.tasks.send_report|Send report 1 2026-12-02T07:00:00-05:00'


class TestClaimDelivery(TestCase):

    def test_the_first_copy_may_send(self):
        assert tasks.claim_delivery(KEY)
        assert ScheduledDelivery.objects.get(key=KEY).sent is None

    def test_a_second_copy_may_not_while_the_first_is_sending(self):
        assert tasks.claim_delivery(KEY)
        assert not tasks.claim_delivery(KEY)

    def test_a_second_copy_may_not_once_it_has_been_sent(self):
        assert tasks.claim_delivery(KEY)
        tasks.delivery_sent(KEY)
        assert not tasks.claim_delivery(KEY)

    def test_a_sent_delivery_stays_sent_however_old_the_claim(self):
        tasks.claim_delivery(KEY)
        tasks.delivery_sent(KEY)
        ScheduledDelivery.objects.filter(key=KEY).update(claimed=timezone.now() - timezone.timedelta(hours=2))
        assert not tasks.claim_delivery(KEY)

    @override_settings(Q_CLUSTER={'timeout': 300})
    def test_a_claim_older_than_the_task_timeout_is_taken_over(self):
        """The copy that made it was stopped or died, and the email shouldn't be lost with it."""
        tasks.claim_delivery(KEY)
        ScheduledDelivery.objects.filter(key=KEY).update(claimed=timezone.now() - timezone.timedelta(seconds=301))
        assert tasks.claim_delivery(KEY)
        assert not tasks.claim_delivery(KEY)

    @override_settings(Q_CLUSTER={'timeout': 300})
    def test_a_claim_younger_than_the_task_timeout_holds(self):
        tasks.claim_delivery(KEY)
        ScheduledDelivery.objects.filter(key=KEY).update(claimed=timezone.now() - timezone.timedelta(seconds=290))
        assert not tasks.claim_delivery(KEY)

    def test_a_failed_send_lets_a_later_copy_try_again(self):
        tasks.claim_delivery(KEY)
        tasks.release_delivery(KEY)
        assert tasks.claim_delivery(KEY)

    def test_release_never_forgets_a_sent_delivery(self):
        tasks.claim_delivery(KEY)
        tasks.delivery_sent(KEY)
        tasks.release_delivery(KEY)
        assert not tasks.claim_delivery(KEY)

    def test_a_send_started_by_hand_is_not_guarded(self):
        """With no task name there is no occurrence to keep track of, so behave as before."""
        assert tasks.claim_delivery('')
        assert tasks.claim_delivery('')
        tasks.delivery_sent('')
        tasks.release_delivery('')
        assert not ScheduledDelivery.objects.exists()

    def test_old_deliveries_are_forgotten(self):
        old = 'old|Send report 1 2020-01-01T07:00:00-05:00'
        tasks.claim_delivery(old)
        tasks.delivery_sent(old)
        ScheduledDelivery.objects.filter(key=old).update(
            claimed=timezone.now() - timezone.timedelta(days=tasks.DELIVERY_KEEP_DAYS + 1),
        )
        tasks.claim_delivery(KEY)
        tasks.delivery_sent(KEY)
        assert list(ScheduledDelivery.objects.values_list('key', flat=True)) == [KEY]


class TestDeliveryKey(TestCase):

    def test_two_kinds_of_notice_with_the_same_task_name_are_kept_apart(self):
        """Every kind of notice names its task "Send notification <id> <time>"."""
        name = 'Send notification 1 2026-12-02T07:00:00-05:00'
        qc = tasks.delivery_key('qatrack.notifications.qcscheduling.tasks.send_scheduling_notice', name)
        sl = tasks.delivery_key('qatrack.notifications.service_log_scheduling.tasks.send_scheduling_notice', name)
        assert qc != sl

    def test_a_long_key_fits_the_column(self):
        assert len(tasks.delivery_key('x' * 200, 'y' * 200)) == 255
