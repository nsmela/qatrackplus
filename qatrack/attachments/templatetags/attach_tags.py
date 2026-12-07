import os.path

from django import template
from django.template.defaultfilters import filesizeformat
from django.template.loader import get_template
from django.utils.html import format_html
from django.utils.translation import gettext as _

from qatrack.qatrack_core.utils import site_base_url

register = template.Library()


def missing_attachment(attachment, label=None):
    """Name an attachment whose file is no longer in storage, without linking to it"""
    kwargs = {
        'label': label or attachment.label or attachment.attachment.name.split("/")[-1],
        'missing': _("File missing"),
    }
    return format_html('<span class="text-muted" title="{missing}">{label} <em>({missing})</em></span>', **kwargs)


@register.filter
def attachment_link(attachment, label=None, absolute=False, check_exists=True):
    if check_exists and not attachment.file_exists:
        return missing_attachment(attachment, label=label)

    href = attachment.attachment.url
    if absolute:
        href = "%s%s" % (site_base_url(), href)

    kwargs = {
        'href': href,
        'title': attachment.comment or attachment.attachment.url,
        'label': label or attachment.label or attachment.attachment.name.split("/")[-1],
    }
    return format_html('<a target="_blank" href="{href}" title="{title}">{label}</a>', **kwargs)


@register.filter
def attachment_img(attachment, klass="qa-image"):
    kwargs = {
        'src': attachment.attachment.url,
        'alt': attachment.comment or attachment.label or attachment.attachment.url,
        'klass': klass,
    }
    return format_html('<img class="{klass}" src="{src}" alt="{alt}"/>', **kwargs)


@register.filter
def ti_attachment_img(attachment):
    if not attachment.file_exists:
        return format_html('<div class="col-sm-4">{}</div>', missing_attachment(attachment))

    context = {
        'src': attachment.attachment.url,
        'name': os.path.basename(attachment.attachment.name),
        'size': filesizeformat(attachment.attachment.size),
    }
    return get_template("attachments/ti_img.html").render(context)
