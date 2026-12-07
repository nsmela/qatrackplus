import re
from collections import defaultdict

from django import forms
from django.apps import apps
from django.contrib import admin, messages
from django.contrib.auth.admin import GroupAdmin, UserAdmin
from django.contrib.auth.models import Group, User
from django.core.exceptions import FieldDoesNotExist, PermissionDenied
from django.db import transaction
from django.http import HttpResponseRedirect
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils.html import escape
from django.utils.http import urlencode
from django.utils.safestring import mark_safe
from django.utils.text import capfirst
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l
from django.views.decorators.clickjacking import xframe_options_deny

from qatrack.accounts import models
from qatrack.accounts.merge import MergeError, merge_users
from qatrack.qatrack_core.admin import BaseQATrackAdmin


class AdminFilter(admin.SimpleListFilter):
    # Replace Staff with Admin

    title = _l('Admin Status')

    parameter_name = 'is_admin'

    def lookups(self, request, model_admin):
        """
        Returns a list of tuples. The first element in each
        tuple is the coded value for the option that will
        appear in the URL query. The second element is the
        human-readable name for the option that will appear
        in the right sidebar.
        """
        return (
            ('yes', _('Yes')),
            ('no', _('No')),
        )

    def queryset(self, request, queryset):

        if self.value() == 'yes':
            return queryset.filter(is_staff=True)

        elif self.value() == 'no':
            return queryset.filter(is_staff=False)

        return queryset


def already_merged(user):
    """Whether ``user`` is a duplicate that merge_users has already deactivated and renamed"""
    return not user.is_active and bool(re.search(r"\.merged-%d(-\d+)?$" % user.pk, user.get_username()))


def likely_duplicates(field):
    """
    Lists the groups of two or more users whose ``field`` (``username`` or ``email``) is the
    same ignoring letter case. Blank values and accounts that have already been merged away
    are skipped. Each group is ordered oldest account first.

    The values are compared in Python, as qatrack.accounts.backends.differs_only_in_case
    does, because databases disagree about which names differ only in case.
    """
    groups = defaultdict(list)
    for user in User.objects.exclude(**{field: ""}).order_by("date_joined", "pk"):
        if not already_merged(user):
            groups[getattr(user, field).lower()].append(user)
    return [group for group in groups.values() if len(group) > 1]


# What the merge pages say about rows qatrack.accounts.merge.NOT_MOVED leaves with the
# duplicate, by model label. A label missing here is shown with the reason merge.py gives.
NOT_MOVED_REASONS = {
    "authtoken.Token": _l(
        "The API token is not moved, because whoever holds the duplicate's key would then act as the "
        "kept account. It stays with the inactive duplicate, where it no longer works. Issue a new "
        "token for the kept account if it needs one."
    ),
}


class MergeUsersForm(forms.Form):
    """The pair of accounts to merge: ``duplicate`` is merged into ``keep``."""

    keep = forms.ModelChoiceField(queryset=User.objects.all(), widget=forms.HiddenInput, label=_l("Account to keep"))
    duplicate = forms.ModelChoiceField(
        queryset=User.objects.all(), widget=forms.HiddenInput, label=_l("Duplicate account"),
    )

    def __init__(self, *args, request=None, model_admin=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.request = request
        self.model_admin = model_admin

    def clean(self):
        cleaned_data = super().clean()
        keep, duplicate = cleaned_data.get("keep"), cleaned_data.get("duplicate")
        if keep is None or duplicate is None:
            return cleaned_data
        if keep.pk == duplicate.pk:
            raise forms.ValidationError(_("The account to keep and the duplicate are the same account."))
        if duplicate.pk == self.request.user.pk:
            raise forms.ValidationError(_(
                "You are signed in as %(username)s, so it can't be merged away as the duplicate. "
                "Ask another superuser to do this merge, or keep this account instead."
            ) % {"username": duplicate.get_username()})
        if already_merged(duplicate):
            raise forms.ValidationError(
                _("The account %(username)s has already been merged.") % {"username": duplicate.get_username()}
            )
        for user in (keep, duplicate):
            if not self.model_admin.has_change_permission(self.request, user):
                raise forms.ValidationError(
                    _("The account %(username)s can't be merged.") % {"username": user.get_username()}
                )
        if not keep.is_active:
            raise forms.ValidationError(_(
                "The account to keep (%(username)s) is inactive. It would gain the duplicate's groups "
                "and permissions, so activate it first if it is the right account to keep."
            ) % {"username": keep.get_username()})
        return cleaned_data


class QATrackUserAdmin(UserAdmin):

    list_filter = (AdminFilter, 'is_superuser', 'is_active', 'groups')
    list_display = ('username', 'email', 'first_name', 'last_name', "is_admin")
    actions = ["merge_selected_users"]

    def get_urls(self):
        custom_urls = [
            path(
                'duplicates/',
                self.admin_site.admin_view(xframe_options_deny(self.duplicates_view)),
                name='accounts_user_duplicates',
            ),
            path(
                'merge/',
                self.admin_site.admin_view(xframe_options_deny(self.merge_view)),
                name='accounts_user_merge',
            ),
        ]
        return custom_urls + super().get_urls()

    def has_merge_permission(self, request):
        """Only a superuser may merge accounts: the kept account gains the duplicate's groups and permissions."""
        return request.user.is_active and request.user.is_superuser

    def changelist_view(self, request, extra_context=None):
        extra_context = extra_context or {}
        if self.has_merge_permission(request):
            extra_context['duplicates_url'] = reverse('admin:accounts_user_duplicates')
        return super().changelist_view(request, extra_context=extra_context)

    @admin.action(permissions=["merge"], description=_l("Merge the two selected users"))
    def merge_selected_users(self, request, queryset):
        users = list(queryset.order_by("date_joined", "pk")[:3])
        if len(users) != 2:
            self.message_user(request, _("Select exactly two users to merge."), messages.WARNING)
            return None
        return HttpResponseRedirect(self.merge_url(*users))

    def merge_url(self, keep, duplicate):
        return "%s?%s" % (
            reverse('admin:accounts_user_merge'), urlencode({"keep": keep.pk, "duplicate": duplicate.pk}),
        )

    def merge_context(self, request, title):
        return {
            **self.admin_site.each_context(request),
            "opts": self.model._meta,
            "title": title,
            "duplicates_url": reverse('admin:accounts_user_duplicates'),
        }

    def duplicates_view(self, request):
        if not self.has_merge_permission(request):
            raise PermissionDenied

        def rows(groups):
            return [
                [(user, [(other, self.merge_url(other, user)) for other in group if other != user]) for user in group]
                for group in groups
            ]

        context = {
            **self.merge_context(request, _("Duplicate accounts")),
            "username_groups": rows(likely_duplicates("username")),
            "email_groups": rows(likely_duplicates("email")),
        }
        return TemplateResponse(request, "admin/auth/user/duplicates.html", context)

    def merge_view(self, request):
        """
        GET shows what merging ``duplicate`` into ``keep`` would do (a dry run of merge_users,
        which changes nothing); POST does the merge.
        """
        if not self.has_merge_permission(request):
            raise PermissionDenied

        post = request.method == "POST"
        form = MergeUsersForm(request.POST if post else request.GET, request=request, model_admin=self)
        valid = form.is_valid()
        keep, duplicate = form.cleaned_data.get("keep"), form.cleaned_data.get("duplicate")
        context = {
            **self.merge_context(request, _("Merge duplicate accounts")),
            "form": form,
            "keep": keep,
            "duplicate": duplicate,
            "done": False,
        }
        if keep and duplicate and keep.pk != duplicate.pk:
            context["swap_url"] = self.merge_url(duplicate, keep)
        if not valid:
            return TemplateResponse(request, "admin/auth/user/merge.html", context)

        try:
            # the merge and its record in the kept account's history succeed or fail together
            with transaction.atomic():
                result = merge_users(keep, duplicate, dry_run=not post)
                if post:
                    self.log_change(request, keep, _(
                        "Merged the duplicate account %(old)s into this account; the duplicate is now "
                        "inactive and named %(new)s."
                    ) % {"old": result.old_username, "new": result.new_username})
        except MergeError as e:
            form.add_error(None, str(e))
            return TemplateResponse(request, "admin/auth/user/merge.html", context)

        if post:
            self.message_user(request, _(
                "Merged %(old)s into %(keep)s; %(new)s is now inactive."
            ) % {"old": result.old_username, "keep": keep.get_username(), "new": result.new_username})

        context.update({
            "done": post,
            "result": result,
            "counts": [self.describe_count(c) for c in result.counts],
            "not_moved": [
                (self.describe_count(n), NOT_MOVED_REASONS.get(n.label, n.reason)) for n in result.not_moved
            ],
            "renamed": result.new_username != result.old_username,
            "nothing_to_do": not post and (
                not any(c.moved for c in result.counts) and not result.deactivated and
                result.new_username == result.old_username
            ),
            "flags_not_copied": (
                (duplicate.is_staff and not keep.is_staff) or (duplicate.is_superuser and not keep.is_superuser)
            ),
        })
        return TemplateResponse(request, "admin/auth/user/merge.html", context)

    @staticmethod
    def describe_count(count):
        """A MergeCount or NotMoved with a readable description of its model and field added."""
        try:
            opts = apps.get_model(count.label)._meta
            description = "%s (%s)" % (capfirst(opts.verbose_name_plural), opts.get_field(count.field).verbose_name)
        except (LookupError, FieldDoesNotExist):
            description = count.label
        return {"count": count, "description": description}

    def has_change_permission(self, request, obj=None):

        if obj and obj.username == "QATrack+ Internal":
            return False

        return super().has_change_permission(request, obj=obj)

    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj=obj, **kwargs)
        if obj and 'is_staff' in form.base_fields:
            form.base_fields['is_staff'].label = _("Admin Status")

        return form

    @admin.display(boolean=True)
    def is_admin(self, obj):
        return obj.is_staff


class GroupForm(forms.ModelForm):

    default_group = forms.BooleanField(
        label=_l("Default Group"),
        required=False,
        help_text=_l("Should users be added to this group by default"),
    )

    class Meta:
        model = Group
        fields = ("name", "permissions", "default_group")


class QATrackGroupAdmin(GroupAdmin):
    form = GroupForm
    list_display = ("name", "is_default")

    def get_form(self, request, obj=None, change=False, **kwargs):
        form = super().get_form(request, obj=obj, change=change, **kwargs)
        if obj and models.DefaultGroup.objects.filter(group=obj).exists():
            form.base_fields['default_group'].initial = True
        return form

    def save_model(self, request, obj, form, change):

        super().save_model(request, obj, form, change)

        if form.cleaned_data.get("default_group"):
            models.DefaultGroup.objects.get_or_create(group=obj)
        else:
            models.DefaultGroup.objects.filter(group=obj).delete()

    def get_queryset(self, *args, **kwargs):
        return super().get_queryset(*args, **kwargs).prefetch_related("defaultgroup_set")

    @admin.display(boolean=True)
    def is_default(self, obj):
        return bool(obj.defaultgroup_set.all())


class ActiveDirectoryGroupMapAdmin(BaseQATrackAdmin):

    list_display = ("get_ad_group", "get_groups", "account_qualifier")
    list_filter = (
        "groups",
        "account_qualifier",
    )
    search_fields = ("ad_group", "groups__name")

    @admin.display(description=_l("QATrack+ Groups"))
    def get_groups(self, obj):
        return ', '.join(sorted(obj.groups.values_list("name", flat=True)))

    @admin.display(description=_l("Active Directory Group Name"))
    @mark_safe
    def get_ad_group(self, obj):
        if not obj.ad_group:
            return '<em>' + _("Default Groups") + "</em>"
        return escape(obj.ad_group)


admin.site.unregister(User)
admin.site.unregister(Group)
admin.site.register(User, QATrackUserAdmin)
admin.site.register(Group, QATrackGroupAdmin)
admin.site.register(models.ActiveDirectoryGroupMap, ActiveDirectoryGroupMapAdmin)
