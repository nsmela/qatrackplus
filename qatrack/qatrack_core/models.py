from django.db import models
from django.utils.translation import gettext_lazy as _l


class ScheduledDelivery(models.Model):
    """One scheduled email - a report or a notice - due at one time.

    Scheduled emails are sent by background tasks, and the task queue can hand
    the same task out twice: if the queue backs up, a task can still be waiting
    when its lease runs out, and then a second copy is handed out (issue #919).
    Before sending, a task claims its row here; a second copy finds the row
    claimed or sent and does nothing, so each email goes out once.
    """

    key = models.CharField(
        verbose_name=_l("Key"),
        max_length=255,
        unique=True,
        help_text=_l("Which task and which scheduled time this delivery is for"),
    )
    claimed = models.DateTimeField(
        verbose_name=_l("Claimed"),
        help_text=_l("When a task last started sending this delivery"),
    )
    sent = models.DateTimeField(
        verbose_name=_l("Sent"),
        null=True,
        blank=True,
        help_text=_l("When this delivery was sent; blank if it has not been sent yet"),
    )

    class Meta:
        verbose_name = _l("Scheduled Delivery")
        verbose_name_plural = _l("Scheduled Deliveries")

    def __str__(self):
        return self.key
