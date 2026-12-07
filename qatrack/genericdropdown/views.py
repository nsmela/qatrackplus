from django.contrib.contenttypes.models import ContentType
from django.http import Http404, HttpResponse, HttpResponseForbidden
from django.utils.html import format_html_join
from django.utils.safestring import mark_safe

# The only lists this view gives out: the test lists and cycles a unit can be assigned
# (UnitTestCollection.content_type). It used to answer for any model.
ALLOWED_MODELS = (("qa", "testlist"), ("qa", "testlistcycle"))
UTC_PERMS = ("qa.add_unittestcollection", "qa.change_unittestcollection", "qa.view_unittestcollection")


def updateCombo(request, id=None):
    """The <option>s for the "Assign Test Lists to Units" page's object picker (the
    classic page, admin/treenav/menuitem/change_form.html): every test list or cycle,
    for users who may open that page."""
    if not any(request.user.has_perm(p) for p in UTC_PERMS):
        return HttpResponseForbidden()
    try:
        ct = ContentType.objects.get(id=id)
    except (ContentType.DoesNotExist, ValueError, TypeError):
        raise Http404
    if (ct.app_label, ct.model) not in ALLOWED_MODELS:
        raise Http404
    model_class = ct.model_class()

    a = model_class.objects.all()
    use_name = (
        not model_class._meta.ordering and 'name' in [x.name for x in model_class._meta.fields] and
        model_class._meta.get_field("name").concrete
    )
    if use_name:
        a = a.order_by("name")
    # names are typed in by users: escaped like any other text on the page
    out = mark_safe("<option></option>") + format_html_join("", "<option value='{}'>{}", ((b.id, b) for b in a))
    return HttpResponse(out)
