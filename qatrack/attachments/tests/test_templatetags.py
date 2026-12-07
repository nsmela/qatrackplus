from unittest import mock

from django.core.files.base import ContentFile
from django.test import TestCase

from qatrack.attachments.models import Attachment
from qatrack.attachments.templatetags.attach_tags import (
    attachment_link,
    ti_attachment_img,
)
from qatrack.attachments.views import listable_attachment_tags
from qatrack.qa.tests import utils


class TestAttachmentTagsMissingFile(TestCase):
    """An attachment whose file was removed from disk is shown, but not linked (#765)"""

    def setUp(self):
        self.attachment = Attachment(
            attachment=ContentFile(b"content", "gone.png"),
            label="gone.png",
            created_by=utils.create_user(),
        )
        self.attachment.save()
        self.url = self.attachment.attachment.url

    def tearDown(self):
        self.attachment.attachment.delete(save=False)

    def test_link_when_file_exists(self):
        html = attachment_link(self.attachment)
        assert 'href="%s"' % self.url in html
        assert "File missing" not in html

    def test_no_link_when_file_missing(self):
        self.attachment.attachment.storage.delete(self.attachment.attachment.name)
        html = attachment_link(self.attachment)
        assert "<a" not in html
        assert self.url not in html
        assert "gone.png" in html
        assert "File missing" in html

    def test_ti_img_when_file_missing(self):
        # reading the size of a missing file used to raise FileNotFoundError
        self.attachment.attachment.storage.delete(self.attachment.attachment.name)
        html = ti_attachment_img(self.attachment)
        assert "<img" not in html
        assert self.url not in html
        assert "File missing" in html

    def test_listable_tags_do_not_check_storage(self):
        # list pages render many rows; they must not stat every file
        # (a non-image attachment: images take a branch that never builds a link)
        tl = utils.create_test_list()
        attachment = Attachment.objects.create(
            attachment=ContentFile(b"content", "listed.txt"),
            label="listed.txt",
            testlist=tl,
            created_by=self.attachment.created_by,
        )
        self.addCleanup(attachment.attachment.delete, save=False)
        with mock.patch.object(Attachment, "file_exists", new_callable=mock.PropertyMock) as file_exists:
            html = listable_attachment_tags(tl)
        assert "fa-paperclip" in html, "the link branch did not run"
        file_exists.assert_not_called()
