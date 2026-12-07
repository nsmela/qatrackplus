from collections import namedtuple

from django import forms
from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.utils.translation import gettext as _

from qatrack.qa import models
from qatrack.units.forms import unit_site_unit_type_choices
from qatrack.units.models import Unit

# What Copy References & Tolerances does to one destination test (see
# CopyReferencesAndTolerancesForm.plan)
COPY_CHANGE = "change"
COPY_MATCH = "match"
COPY_NO_SOURCE = "no_source"
CopyRow = namedtuple("CopyRow", "test dest source status")


def source_assignment(unit, testlist_pk, content_type):
    """One assignment of the test list (or cycle) ``testlist_pk`` to ``unit``, or None.

    A list can be assigned to the same unit more than once (at different
    frequencies). Copy References & Tolerances copies the unit's Unit Test Infos,
    which the assignments share, so it doesn't matter which one is used.
    """
    ctype = ContentType.objects.get(model=content_type)
    return (
        models.UnitTestCollection.objects.filter(unit=unit, object_id=testlist_pk, content_type=ctype)
        .order_by("pk")
        .first()
    )


class CopyReferencesAndTolerancesForm(forms.Form):
    """Form for copying references and tolerances from TestList Unit 'x' to TestList Unit 'y' """

    stage = forms.IntegerField(widget=forms.HiddenInput(), required=False)
    confirm = forms.CharField(widget=forms.HiddenInput(), required=False)

    source_unit = forms.TypedChoiceField(
        label=_("Source Unit"),
        help_text=_("Choose the unit to copy references and tolerances from"),
        coerce=int,
        required=True,
    )
    content_type = forms.ChoiceField(
        label=_("Copy from TestList or TestListCycle"),
        choices=(
            ('', '---------'),
            ('testlist', _('TestList')),
            ('testlistcycle', _('TestListCycle')),
        ),
        required=True,
    )

    source_testlist = forms.ChoiceField(choices=[], label=_('Source testlist(cycle)'))
    dest_unit = forms.TypedChoiceField(
        label=_("Destination Unit"),
        help_text=_("Choose the unit to copy references and tolerances to"),
        coerce=int,
        required=True,
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['source_unit'].choices = unit_site_unit_type_choices(include_empty=True)
        self.fields['dest_unit'].choices = unit_site_unit_type_choices(include_empty=True)
        testlistchoices = models.TestList.objects.all().order_by("name").values_list("pk", 'name')
        testlistcyclechoices = models.TestListCycle.objects.all().order_by("name").values_list("pk", 'name')
        choices = [('', '---------')] + list(testlistchoices) + list(testlistcyclechoices)
        self.fields['source_testlist'].choices = choices

    def source_collection(self):
        """The test list or test list cycle chosen to copy from (the form must be valid)."""
        return source_assignment(
            self.cleaned_data["source_unit"], self.cleaned_data["source_testlist"], self.cleaned_data["content_type"],
        ).tests_object

    def plan(self):
        """What a copy would do, test by test: the one place the preview and ``save`` get it from.

        Returns ``(rows, missing_dest)``. ``rows`` has a ``CopyRow`` for each of the
        list's tests that is on the destination unit, in test order: ``COPY_CHANGE``
        when its reference or tolerance would change, ``COPY_MATCH`` when it already
        has the source's, and ``COPY_NO_SOURCE`` when the source unit has no settings
        for the test at all (no UnitTestInfo), so there is nothing to copy and it is
        left as it is. ``missing_dest`` lists the tests that aren't on the destination
        unit; nothing can be copied to them.
        """
        # qatrack.qa.admin imports this module (through the admin views), so
        # import the shared history helper here rather than at the top
        from qatrack.qa.admin import reference_value_changed

        source_unit = self.cleaned_data["source_unit"]
        dest_unit = self.cleaned_data["dest_unit"]
        all_tests = self.source_collection().all_tests()
        utis = models.UnitTestInfo.objects.filter(test__in=all_tests).select_related("reference", "tolerance", "test")
        sources = {uti.test_id: uti for uti in utis.filter(unit=source_unit)}
        rows = []
        for dest in utis.filter(unit=dest_unit).order_by("test", "pk"):
            source = sources.pop(dest.test_id, None)
            if source is None:
                status = COPY_NO_SOURCE
            elif reference_value_changed(dest.reference, source.reference, dest.test) or (
                dest.tolerance_id != source.tolerance_id
            ):
                status = COPY_CHANGE
            else:
                status = COPY_MATCH
            rows.append(CopyRow(dest.test, dest, source, status))
        missing_dest = sorted((uti.test for uti in sources.values()), key=lambda t: (t.name, t.pk))
        return rows, missing_dest

    def save(self, user):
        """Copy the references and tolerances, adding to each test's history.

        Each destination test gets the source's reference and tolerance, as ``plan``
        lists them; a test the source unit has no settings for is left as it is.
        Each test whose values changed gets one history entry by ``user`` saying
        where they came from. It all happens in one transaction, so a failure
        part-way leaves every test as it was. Returns ``(changed, matching, skipped)``:
        how many tests changed, how many already had the source's values, and how
        many were left alone because the source unit has no settings for them.
        """
        # qatrack.qa.admin imports this module (through the admin views), so
        # import the shared history helpers here rather than at the top
        from qatrack.qa.admin import (
            legacy_boolean_reference,
            record_unit_test_info_change,
            reference_value_changed,
        )

        source_unit = self.cleaned_data.get("source_unit")
        comment = _("Copied from %(unit)s (%(test_list)s)") % {
            "unit": source_unit.name,
            "test_list": self.source_collection().name,
        }
        changed = matching = skipped = 0
        with transaction.atomic():
            plan = self.plan()
            for row in plan[0]:
                if row.status == COPY_NO_SOURCE:
                    skipped += 1
                    continue
                dest, source = row.dest, row.source
                old_reference, old_tolerance = dest.reference, dest.tolerance
                # An equal value keeps the destination's own Reference, unless it's
                # an older numerical-typed Yes/No and the source's is Boolean-typed.
                if reference_value_changed(old_reference, source.reference, dest.test) or (
                    legacy_boolean_reference(dest.test, old_reference)
                    and not legacy_boolean_reference(dest.test, source.reference)
                ):
                    dest.reference = source.reference
                dest.tolerance = source.tolerance
                if (dest.reference_id, dest.tolerance_id) != (
                    getattr(old_reference, "pk", None), getattr(old_tolerance, "pk", None),
                ):
                    dest.save(update_fields=["reference", "tolerance"])
                # a type repair alone saves the row but isn't a change of value
                entry = record_unit_test_info_change(
                    dest, old_reference, old_tolerance, comment, user, ("reference_value", "tolerance"),
                    only_if_changed=True,
                )
                if bool(entry) != (row.status == COPY_CHANGE):
                    # the plan and the history helper must agree on what changed; if
                    # they ever don't, copy nothing rather than something unpreviewed
                    raise RuntimeError("Copy plan and history disagree for %s" % dest.test)
                if entry:
                    changed += 1
                else:
                    matching += 1
        return changed, matching, skipped

    def clean_content_type(self):
        ct = self.cleaned_data.get('content_type')
        if not ct:
            self.add_error("content_type", _("This field is required"))
        return ct

    def clean_source_unit(self):
        unit = self.cleaned_data.get('source_unit')
        if unit:
            return Unit.objects.get(pk=unit)

    def clean_dest_unit(self):
        unit = self.cleaned_data.get('dest_unit')
        if unit:
            return Unit.objects.get(pk=unit)

    def clean(self):
        cleaned_data = super().clean()
        source_unit = cleaned_data.get("source_unit")
        source_testlist = cleaned_data.get("source_testlist")
        dest_unit = cleaned_data.get("dest_unit")
        if source_unit and source_unit == dest_unit:
            self.add_error("dest_unit", _("The source and destination units must be different"))
        ctype = cleaned_data.get("content_type")
        if ctype and source_unit and source_testlist:
            if source_assignment(source_unit, source_testlist, ctype) is None:
                self.add_error("source_testlist", _("The selected test list does not exist on the source unit"))
        return cleaned_data
