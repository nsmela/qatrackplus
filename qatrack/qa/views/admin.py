import json
import logging

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.http import HttpResponseRedirect, JsonResponse
from django.shortcuts import HttpResponse
from django.urls import reverse, reverse_lazy
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l
from django.utils.translation import ngettext
from django.views.generic import FormView

from qatrack.qa import models
from qatrack.qa.forms.admin import COPY_CHANGE, CopyReferencesAndTolerancesForm
from qatrack.qa.testpack import add_testpack, create_testpack
from qatrack.qa.utils import qc_template

logger = logging.getLogger('qatrack')


def testlist_json(request, source_unit, content_type):
    ctype = ContentType.objects.get(model=content_type)

    if ctype.name == 'test list':
        utcs = models.UnitTestCollection.objects.filter(
            unit__pk=source_unit,
            content_type=ctype,
        ).values_list(
            'object_id', flat=True
        )
        testlists = list(models.TestList.objects.filter(pk__in=utcs).values_list('pk', 'name'))
        return HttpResponse(json.dumps(testlists), content_type='application/json')
    elif ctype.name == 'test list cycle':
        utcs = models.UnitTestCollection.objects.filter(
            unit__pk=source_unit,
            content_type=ctype,
        ).values_list(
            'object_id', flat=True
        )
        testlistcycles = list(models.TestListCycle.objects.filter(pk__in=utcs).values_list('pk', 'name'))
        return HttpResponse(json.dumps(testlistcycles), content_type='application/json')
    else:
        raise ValidationError(_('Invalid value'))


class ExportTestPackForm(forms.Form):

    name = forms.SlugField(label=_l("Test Pack Name"))
    description = forms.CharField(
        label=_("Description"),
        widget=forms.Textarea(attrs={
            'rows': 4,
            'cols': ""
        }),
        required=False,
    )
    testlists = forms.CharField(widget=forms.HiddenInput(), required=False)
    testlistcycles = forms.CharField(widget=forms.HiddenInput(), required=False)
    tests = forms.CharField(widget=forms.HiddenInput(), required=False)

    def _selected(self, field, model):
        """The objects a selection field names: "all", or comma separated ids the page's script wrote."""
        t = self.cleaned_data[field].strip()
        if t == "all":
            return model.objects.all()
        if not t:
            return model.objects.none()
        ids = [part.strip() for part in t.split(",")]
        # anything but whole numbers made the query itself fail (a server error)
        if not all(part.isascii() and part.isdigit() and len(part) <= 18 for part in ids):
            raise ValidationError(_("This selection isn't valid. Reload the page and choose again."))
        return model.objects.filter(id__in=ids)

    def clean_testlists(self):
        return self._selected('testlists', models.TestList)

    def clean_testlistcycles(self):
        return self._selected('testlistcycles', models.TestListCycle)

    def clean_tests(self):
        return self._selected('tests', models.Test)

    def clean(self):
        # .get: a post without one of the hidden inputs is "nothing chosen", not a server error
        if not any(self.data.get(t, "").strip() for t in ['tests', 'testlists', 'testlistcycles']):
            raise ValidationError(_("You must select at least one Test, TestList, or TestListCycle for Export"))
        return super().clean()


class ExportTestPack(PermissionRequiredMixin, FormView):
    """View for exporting a QATrack+ test pack"""

    permission_required = 'qa.change_testlist'
    form_class = ExportTestPackForm
    template_name = "admin/qa/testpack/export.html"

    def get_template_names(self):
        # settings.QC_ADMIN_CLASSIC: the page as it was before the QC admin redesign
        return [qc_template(self.template_name, "admin/qa/classic/testpack/export.html")]

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # the admin's page context (header links, nav sidebar), as on its own pages
        from django.contrib import admin
        context.update(admin.site.each_context(self.request))
        context['title'] = _("Export Test Pack")

        context['cycles'] = models.TestListCycle.objects.all()
        context['testlists'] = models.TestList.objects.only("pk", "name", "description")
        context['tests'] = models.Test.objects.select_related("category").only(
            "pk",
            "name",
            "display_name",
            "type",
            "description",
            "category__name",
        )

        return context

    def form_valid(self, form):
        tls = form.cleaned_data['testlists']
        cycles = form.cleaned_data['testlistcycles']
        extra_tests = form.cleaned_data['tests']
        desc = form.cleaned_data['description']
        user = self.request.user
        name = form.cleaned_data['name']
        try:
            tp = create_testpack(
                test_lists=tls,
                cycles=cycles,
                extra_tests=extra_tests,
                description=desc,
                user=user,
                name=name,
                timeout=settings.TESTPACK_TIMEOUT,
            )
        except RuntimeError as e:
            form.add_error(None, ValidationError(str(e), code="timeout"))
            return self.form_invalid(form)

        response = HttpResponse(json.dumps(tp), content_type='application/json')
        response['Content-Disposition'] = 'attachment; filename=%s' % (name + ".tpk")
        return response


class ImportTestPackForm(forms.Form):

    testpack_data = forms.CharField(widget=forms.HiddenInput())
    testlists = forms.CharField(widget=forms.HiddenInput(), required=False)
    testlistcycles = forms.CharField(widget=forms.HiddenInput(), required=False)
    tests = forms.CharField(widget=forms.HiddenInput(), required=False)


class ImportTestPack(PermissionRequiredMixin, FormView):
    """View for importing a QATrack+ test pack"""

    permission_required = 'qa.change_testlist'
    form_class = ImportTestPackForm
    template_name = "admin/qa/testpack/import.html"

    def get_template_names(self):
        # settings.QC_ADMIN_CLASSIC: the page as it was before the QC admin redesign
        return [qc_template(self.template_name, "admin/qa/classic/testpack/import.html")]

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # the admin's page context (header links, nav sidebar), as on its own pages
        from django.contrib import admin
        context.update(admin.site.each_context(self.request))
        context['title'] = _("Import Test Pack")
        context['test_types'] = json.dumps(dict(models.TEST_TYPE_CHOICES))
        return context

    def get_success_url(self):
        """Redirect user to previous page they were on if possible.

        Only to a page on this site: ``next`` comes from the address, so anyone can
        put another site there.
        """
        next_ = self.request.GET.get("next", None)
        if next_ and url_has_allowed_host_and_scheme(
            next_, allowed_hosts={self.request.get_host()}, require_https=self.request.is_secure(),
        ):
            return next_
        return reverse("admin:qa_import_testpack")

    @staticmethod
    def _selected_keys(value):
        """The keys a selection field holds: None for "all" (import every one), else a list.

        The page's script fills these in when a file is read ("all", or a JSON list of
        the rows chosen). Anything else (left blank, or not a list) selects nothing:
        reading it as "all" imported the whole pack from a post that chose nothing.
        """
        if value == "all":
            return None
        try:
            keys = json.loads(value)
        except ValueError:
            return []
        return keys if isinstance(keys, list) else []

    def form_valid(self, form):
        tls = self._selected_keys(form.cleaned_data['testlists'])
        cycles = self._selected_keys(form.cleaned_data['testlistcycles'])
        extra_tests = self._selected_keys(form.cleaned_data['tests'])

        testpack = form.cleaned_data['testpack_data']
        try:
            counts, totals = add_testpack(
                testpack,
                self.request.user,
                test_keys=extra_tests,
                test_list_keys=tls,
                cycle_keys=cycles,
            )
            if not sum(counts.values()):
                # still back to the import page, to choose some and try again
                messages.warning(self.request, _(
                    "Nothing was imported because no tests, test lists or test list cycles were selected. "
                    "Select the ones you want and import again."
                ))
            else:
                labels = {
                    'tests': _("%(count)d of %(total)d tests"),
                    'testlists': _("%(count)d of %(total)d test lists"),
                    'testlistcycles': _("%(count)d of %(total)d test list cycles"),
                }
                count_msg = ", ".join(
                    labels[k] % {'count': counts[k], 'total': totals[k]} for k in totals if k in labels
                )
                msg = _("Test pack imported: %(item_counts)s.") % {'item_counts': count_msg}
                messages.success(self.request, msg)
        except:  # noqa: E722
            msg = _("Sorry, but an error occurred when trying to import your TestPack. Please file a bug report.")
            logger.exception(msg)
            messages.error(self.request, msg)

        return super().form_valid(form)


def recurrence_examples(request):

    dates = []
    return JsonResponse({'dates': dates})


class CopyReferencesTolerancesView(PermissionRequiredMixin, FormView):
    template_name = 'qa/copy_refs_tols.html'
    permission_required = 'qa.change_unittestinfo'
    form_class = CopyReferencesAndTolerancesForm
    success_url = reverse_lazy('admin:qa_unittestinfo_changelist')

    def get_template_names(self):
        # settings.QC_ADMIN_CLASSIC: the page as it was before the QC admin redesign
        return [qc_template(self.template_name, "admin/qa/classic/unittestinfo/copy_refs_tols.html")]

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # the admin's page context (header links, nav sidebar), as on its own pages
        from django.contrib import admin
        context.update(admin.site.each_context(self.request))
        context['opts'] = models.UnitTestInfo._meta
        context['title'] = _("Copy References & Tolerances")
        form = kwargs.get('form', self.get_form())
        context['form'] = form

        if form.is_valid() and self.request.POST.get('stage') == '1':
            # the preview lists every test the copy would touch, from the same plan
            # form.save() follows, so the two can't disagree about what changes
            rows, missing_dest = form.plan()
            context["copy_rows"] = rows
            # Confirm is only offered when the copy would change something
            context["copy_changes"] = sum(row.status == COPY_CHANGE for row in rows)
            context["copy_missing_dest"] = missing_dest
            context["source_test_list"] = form.source_collection()
            context["source_unit"] = form.cleaned_data["source_unit"]
            context["dest_unit"] = form.cleaned_data["dest_unit"]

        return context

    def _report_copy(self, source_unit, dest_unit, changed, matching, skipped):
        """Say how many tests the copy changed, how many already matched, and how many
        were left alone because the source unit has no settings for them."""
        if not changed and not skipped:
            messages.info(self.request, _(
                "Nothing was changed: every test on %(unit)s already had the same reference and tolerance."
            ) % {"unit": dest_unit.name})
            return
        if changed:
            msg = ngettext(
                "Copied the reference and tolerance to %(count)d test on %(unit)s.",
                "Copied the references and tolerances to %(count)d tests on %(unit)s.",
                changed,
            ) % {"count": changed, "unit": dest_unit.name}
        else:
            msg = _("Nothing was changed on %(unit)s.") % {"unit": dest_unit.name}
        if matching:
            # each sentence stands on its own (the first may be "Nothing was changed")
            msg += " " + ngettext(
                "%(count)d test already had the same reference and tolerance and was left as it was.",
                "%(count)d tests already had the same reference and tolerance and were left as they were.",
                matching,
            ) % {"count": matching}
        if skipped:
            msg += " " + ngettext(
                "%(count)d test has no settings on %(unit)s to copy, so it was left as it was.",
                "%(count)d tests have no settings on %(unit)s to copy, so they were left as they were.",
                skipped,
            ) % {"count": skipped, "unit": source_unit.name}
        (messages.success if changed else messages.info)(self.request, msg)

    def form_valid(self, form):
        if 'cancel' in self.request.POST:
            # A Cancel button never copies, whatever else was posted with it (the
            # pages' own Cancel is a link; this guards an older page or a crafted post).
            messages.info(self.request, _("Copy references & tolerances cancelled"))
            return HttpResponseRedirect(self.get_success_url())
        stage = self.request.POST.get('stage')
        if stage == '1':
            return self.render_to_response(self.get_context_data(form=form))
        elif stage == '2' and self.request.POST.get('confirm') == 'Confirm':
            try:
                changed, matching, skipped = form.save(self.request.user)
            except Exception:
                logger.exception("Error copying references and tolerances")
                form.add_error(None, _(
                    "Something went wrong while copying, so nothing was changed: every test still has the "
                    "reference and tolerance it had before."
                ))
                return self.form_invalid(form)
            self._report_copy(
                form.cleaned_data["source_unit"], form.cleaned_data["dest_unit"], changed, matching, skipped,
            )
            return super().form_valid(form)
        return self.render_to_response(self.get_context_data(form=form))
