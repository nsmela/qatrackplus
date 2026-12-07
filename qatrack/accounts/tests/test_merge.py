from io import StringIO
from unittest import mock

import pytest
from django.contrib.auth.models import Group, Permission, User
from django.contrib.contenttypes.models import ContentType
from django.core.management import CommandError, call_command
from django.test import TestCase
from django.utils import timezone
from django_comments.models import Comment
from rest_framework.authtoken.models import Token

from qatrack.accounts import merge
from qatrack.accounts.backends import (
    ActiveDirectoryGroupMembershipSSLBackend,
    QATrackAdfsAuthCodeBackend,
)
from qatrack.accounts.merge import MergeError, merge_users
from qatrack.qa import models as qa_models
from qatrack.qa.tests import utils as qa_utils
from qatrack.service_log import models as sl_models
from qatrack.service_log.tests import utils as sl_utils

# Every (model, field) that refers to a user. See test_every_user_reference_is_accounted_for.
USER_REFERENCES = {
    ("admin.LogEntry", "user"),
    ("attachments.Attachment", "created_by"),
    ("auth.User_groups", "user"),
    ("auth.User_user_permissions", "user"),
    ("authtoken.Token", "user"),  # in merge.NOT_MOVED
    ("django_comments.Comment", "object_pk"),
    ("django_comments.Comment", "user"),
    ("django_comments.CommentFlag", "user"),
    ("faults.Fault", "created_by"),
    ("faults.Fault", "modified_by"),
    ("faults.FaultReviewInstance", "reviewed_by"),
    ("issue_tracker.Issue", "user_submitted_by"),
    ("notifications.RecipientGroup_users", "user"),
    ("qa.AutoSave", "created_by"),
    ("qa.AutoSave", "modified_by"),
    ("qa.Reference", "created_by"),
    ("qa.Reference", "modified_by"),
    ("qa.Test", "created_by"),
    ("qa.Test", "modified_by"),
    ("qa.TestInstance", "created_by"),
    ("qa.TestInstance", "modified_by"),
    ("qa.TestInstance", "reviewed_by"),
    ("qa.TestList", "created_by"),
    ("qa.TestList", "modified_by"),
    ("qa.TestListCycle", "created_by"),
    ("qa.TestListCycle", "modified_by"),
    ("qa.TestListInstance", "created_by"),
    ("qa.TestListInstance", "modified_by"),
    ("qa.TestListInstance", "reviewed_by"),
    ("qa.Tolerance", "created_by"),
    ("qa.Tolerance", "modified_by"),
    ("qa.UnitTestCollection", "object_id"),
    ("qa.UnitTestInfoChange", "changed_by"),
    ("reports.ReportSchedule", "created_by"),
    ("reports.ReportSchedule", "modified_by"),
    ("reports.ReportSchedule_users", "user"),
    ("reports.SavedReport", "created_by"),
    ("reports.SavedReport", "modified_by"),
    ("service_log.GroupLinkerInstance", "user"),
    ("service_log.Hours", "user"),
    ("service_log.ReturnToServiceQA", "user_assigned_by"),
    ("service_log.ServiceEvent", "user_created_by"),
    ("service_log.ServiceEvent", "user_modified_by"),
    ("service_log.ServiceEvent", "user_status_changed_by"),
    ("service_log.ServiceEventTemplate", "created_by"),
    ("service_log.ServiceEventTemplate", "modified_by"),
    ("service_log.ServiceLog", "user"),
}


class MergeFixture(TestCase):

    def setUp(self):
        self.keep = User.objects.create_user("jsmith", password="kept-password", email="jsmith@example.com")
        self.keep.is_staff = True
        self.keep.save()
        self.dupe = User.objects.create_user("JSmith", password="dupe-password")
        self.dupe.is_superuser = True
        self.dupe.save()

        self.tli = qa_utils.create_test_list_instance(created_by=self.dupe)
        self.tli.reviewed_by = self.dupe
        self.tli.reviewed = timezone.now()
        self.tli.save()
        self.ti = qa_utils.create_test_instance(self.tli, created_by=self.dupe)
        self.se = sl_utils.create_service_event(user_created_by=self.dupe)
        self.se.user_modified_by = self.dupe
        self.se.save()
        self.comment = Comment.objects.create(
            content_type=ContentType.objects.get_for_model(self.tli),
            object_pk=str(self.tli.pk),
            site_id=1,
            user=self.dupe,
            comment="a comment",
        )
        self.group = Group.objects.create(name="physicists")
        self.dupe.groups.add(self.group)
        self.perm = Permission.objects.get(codename="add_testlistinstance")
        self.dupe.user_permissions.add(self.perm)

    def owned_by(self, user):
        return {
            "tli_created": qa_models.TestListInstance.objects.filter(created_by=user).count(),
            "tli_modified": qa_models.TestListInstance.objects.filter(modified_by=user).count(),
            "tli_reviewed": qa_models.TestListInstance.objects.filter(reviewed_by=user).count(),
            "ti_created": qa_models.TestInstance.objects.filter(created_by=user).count(),
            "se_created": sl_models.ServiceEvent.objects.filter(user_created_by=user).count(),
            "se_modified": sl_models.ServiceEvent.objects.filter(user_modified_by=user).count(),
            "comments": Comment.objects.filter(user=user).count(),
            "groups": user.groups.count(),
            "perms": user.user_permissions.count(),
        }


class TestMergeUsers(MergeFixture):

    def test_everything_moves_to_the_kept_user(self):
        before = self.owned_by(self.dupe)
        assert all(before.values())

        merge_users(self.keep, self.dupe)

        assert self.owned_by(self.keep) == before
        assert not any(self.owned_by(self.dupe).values())
        self.tli.refresh_from_db()
        assert self.tli.created_by == self.keep and self.tli.reviewed_by == self.keep
        assert list(self.keep.groups.all()) == [self.group]
        assert list(self.keep.user_permissions.all()) == [self.perm]

    def test_duplicate_deactivated_and_kept_user_unchanged(self):
        merge_users(self.keep, self.dupe)
        self.dupe.refresh_from_db()
        self.keep.refresh_from_db()
        assert User.objects.filter(pk=self.dupe.pk).exists()
        assert not self.dupe.is_active
        assert self.keep.is_active and self.keep.is_staff and not self.keep.is_superuser
        assert self.keep.check_password("kept-password")
        assert self.keep.email == "jsmith@example.com"
        assert self.keep.username == "jsmith"
        assert self.dupe.username == "JSmith.merged-%d" % self.dupe.pk

    def test_dry_run_changes_nothing(self):
        before_dupe, before_keep = self.owned_by(self.dupe), self.owned_by(self.keep)
        result = merge_users(self.keep, self.dupe, dry_run=True)
        assert self.owned_by(self.dupe) == before_dupe
        assert self.owned_by(self.keep) == before_keep
        assert self.dupe.is_active and self.dupe.username == "JSmith"
        self.dupe.refresh_from_db()
        assert self.dupe.is_active and self.dupe.username == "JSmith"
        assert result.new_username == "JSmith.merged-%d" % self.dupe.pk
        moved = {(c.label, c.field): c.moved for c in result.counts}
        assert moved[("qa.TestListInstance", "created_by")] == 1
        assert moved[("qa.TestListInstance", "reviewed_by")] == 1
        assert moved[("service_log.ServiceEvent", "user_created_by")] == 1
        assert moved[("auth.User_groups", "user")] == 1

    def test_dry_run_result_matches_real_merge(self):
        assert merge_users(self.keep, self.dupe, dry_run=True) == merge_users(self.keep, self.dupe)

    def test_failure_midway_rolls_everything_back(self):
        before = self.owned_by(self.dupe)
        real_move = merge._move_rows
        calls = []

        def move_then_fail(*args, **kwargs):
            calls.append(args)
            if len(calls) == 20:
                # some rows have already moved by now, so the rollback has work to undo
                assert any(self.owned_by(self.keep).values())
                raise RuntimeError("boom")
            return real_move(*args, **kwargs)

        with mock.patch.object(merge, "_move_rows", side_effect=move_then_fail):
            with pytest.raises(RuntimeError):
                merge_users(self.keep, self.dupe)

        assert len(calls) == 20
        assert self.owned_by(self.dupe) == before
        assert not any(self.owned_by(self.keep).values())
        self.dupe.refresh_from_db()
        assert self.dupe.is_active

    def test_unique_collisions_keep_the_kept_users_rows(self):
        self.keep.groups.add(self.group)

        result = merge_users(self.keep, self.dupe)

        by_field = {(c.label, c.field): c for c in result.counts}
        assert by_field[("auth.User_groups", "user")].left == 1
        assert list(self.keep.groups.all()) == [self.group]
        assert self.owned_by(self.keep)["tli_created"] == 1

    def test_api_token_is_not_moved(self):
        """Moving it would let whoever holds the duplicate's key act as the kept account."""
        token = Token.objects.create(user=self.dupe)

        result = merge_users(self.keep, self.dupe)

        token.refresh_from_db()
        assert token.user == self.dupe
        assert not Token.objects.filter(user=self.keep).exists()
        assert result.not_moved == [merge.NotMoved("authtoken.Token", "user", 1, merge.NOT_MOVED["authtoken.Token"])]
        assert ("authtoken.Token", "user") not in {(c.label, c.field) for c in result.counts}

    def test_hours_with_no_third_party_on_the_same_event_stay_with_the_duplicate(self):
        """A NULL counts as a value in the collision check: SQL Server and
        ensure_hours_unique refuse two such rows even though SQLite and PostgreSQL don't."""
        keep_hours = sl_utils.create_hours(service_event=self.se, user=self.keep)
        dupe_hours = sl_utils.create_hours(service_event=self.se, user=self.dupe)
        other_se = sl_utils.create_service_event()
        moving_hours = sl_utils.create_hours(service_event=other_se, user=self.dupe)

        result = merge_users(self.keep, self.dupe)

        by_field = {(c.label, c.field): c for c in result.counts}
        assert by_field[("service_log.Hours", "user")] == merge.MergeCount("service_log.Hours", "user", 1, 1)
        for hours, user in ((keep_hours, self.keep), (dupe_hours, self.dupe), (moving_hours, self.keep)):
            hours.refresh_from_db()
            assert hours.user == user

    def test_duplicate_renamed_to_free_its_username(self):
        result = merge_users(self.keep, self.dupe)
        assert (result.old_username, result.new_username) == ("JSmith", "JSmith.merged-%d" % self.dupe.pk)
        assert not User.objects.filter(username="JSmith").exists()

    def test_rename_fits_the_username_field_and_avoids_existing_names(self):
        max_length = User._meta.get_field("username").max_length
        self.dupe.username = "j" * max_length
        self.dupe.save()
        suffix = ".merged-%d" % self.dupe.pk
        taken = "j" * (max_length - len(suffix)) + suffix
        User.objects.create_user(taken.upper())

        result = merge_users(self.keep, self.dupe)

        self.dupe.refresh_from_db()
        assert self.dupe.username == result.new_username
        assert len(self.dupe.username) == max_length
        assert self.dupe.username.endswith(suffix + "-1")
        assert User.objects.filter(username__iexact=self.dupe.username).count() == 1

    def test_second_merge_does_not_rename_again(self):
        merge_users(self.keep, self.dupe)
        self.dupe.refresh_from_db()
        result = merge_users(self.keep, self.dupe)
        assert result.old_username == result.new_username == "JSmith.merged-%d" % self.dupe.pk
        assert not result.deactivated
        assert not any(c.moved for c in result.counts)

    def test_directory_sign_in_after_merge_finds_the_kept_account(self):
        merge_users(self.keep, self.dupe)

        with mock.patch("qatrack.accounts.backends.ldap", create=True):
            ad = ActiveDirectoryGroupMembershipSSLBackend()
        attrs = {'email': "", 'first_name': "", 'last_name': "", 'member_of': set()}
        user = ad.get_or_create_user("JSmith", attrs)
        assert user.pk == self.keep.pk and user.is_active

        user = QATrackAdfsAuthCodeBackend().create_user({"winaccountname": "JSmith", "group": []})
        assert user.pk == self.keep.pk and user.is_active

    def test_inactive_kept_account_refused_unless_allowed(self):
        self.keep.is_active = False
        self.keep.save()
        with pytest.raises(MergeError):
            merge_users(self.keep, self.dupe)
        assert self.owned_by(self.keep)["tli_created"] == 0
        merge_users(self.keep, self.dupe, allow_inactive_keep=True)
        assert self.owned_by(self.keep)["tli_created"] == 1

    def test_groups_and_permissions_gained_are_listed(self):
        via_group = Permission.objects.get(codename="change_serviceevent")
        self.group.permissions.add(via_group)
        already = Permission.objects.get(codename="add_serviceevent")
        self.keep.user_permissions.add(already)
        self.dupe.user_permissions.add(already)
        other = Group.objects.create(name="shared")
        self.keep.groups.add(other)
        self.dupe.groups.add(other)

        result = merge_users(self.keep, self.dupe, dry_run=True)

        assert result.groups_gained == ["physicists"]
        assert result.permissions_gained == ["qa.add_testlistinstance", "service_log.change_serviceevent"]

    def test_every_user_reference_is_accounted_for(self):
        """If you add a model with a foreign key, one-to-one, many-to-many or generic key to
        the user, decide how a merge should treat it (moved, the default; or listed in
        merge.NOT_MOVED with a reason) and then add it here."""
        refs = {(m._meta.label, f) for m, f, _ in merge.user_references()}
        assert refs == USER_REFERENCES

    def test_merge_with_itself_is_refused(self):
        with pytest.raises(MergeError):
            merge_users(self.keep, User.objects.get(pk=self.keep.pk))

    def test_hidden_relations_are_found(self):
        """ServiceEvent's user fields have related_name='+', so User._meta.related_objects
        alone would miss them."""
        refs = {(m._meta.label, f) for m, f, _ in merge.user_references()}
        assert ("service_log.ServiceEvent", "user_created_by") in refs
        assert ("auth.User_groups", "user") in refs
        assert ("django_comments.Comment", "object_pk") in refs

    def test_generic_foreign_keys_move(self):
        user_ct = ContentType.objects.get_for_model(User)
        about_dupe = Comment.objects.create(
            content_type=user_ct, object_pk=str(self.dupe.pk), site_id=1, user=self.keep, comment="about",
        )
        merge_users(self.keep, self.dupe)
        about_dupe.refresh_from_db()
        assert about_dupe.object_pk == str(self.keep.pk)
        self.comment.refresh_from_db()
        assert self.comment.object_pk == str(self.tli.pk)


class TestMergeUsersCommand(MergeFixture):

    def call(self, *args, **kwargs):
        out = StringIO()
        call_command("merge_users", *args, stdout=out, **kwargs)
        return out.getvalue()

    def test_dry_run_changes_nothing(self):
        before = self.owned_by(self.dupe)
        out = self.call("jsmith", "JSmith", "--dry-run")
        assert "qa.TestListInstance.created_by: 1" in out
        assert "would be renamed from JSmith to JSmith.merged-%d" % self.dupe.pk in out
        assert "nothing was changed" in out
        assert self.owned_by(self.dupe) == before
        self.dupe.refresh_from_db()
        assert self.dupe.is_active and self.dupe.username == "JSmith"

    def test_accounts_flags_are_shown(self):
        out = self.call("jsmith", "JSmith", "--dry-run")
        assert "Keep: jsmith (id %d, no name, jsmith@example.com; active: yes, staff: yes, superuser: no)" % (
            self.keep.pk) in out
        assert "Duplicate: JSmith (id %d, no name, no email; active: yes, staff: no, superuser: yes)" % (
            self.dupe.pk) in out

    def test_dry_run_lists_groups_and_permissions_gained(self):
        out = self.call("jsmith", "JSmith", "--dry-run")
        assert "jsmith would gain groups: physicists" in out
        assert "jsmith would gain permissions: qa.add_testlistinstance" in out

    def test_warns_that_flags_are_not_copied(self):
        out = self.call("jsmith", "JSmith", "--dry-run")
        assert "staff/superuser flags are not copied; set them by hand if intended" in out
        self.keep.is_superuser = True
        self.keep.save()
        out = self.call("jsmith", "JSmith", "--dry-run")
        assert "flags are not copied" not in out

    def test_api_token_reported_as_not_moved(self):
        Token.objects.create(user=self.dupe)
        out = self.call("jsmith", "JSmith", "--no-input")
        assert "authtoken.Token.user: 1 not moved. API token not moved; issue a new one for KEEP if it needs one." in out
        assert Token.objects.get().user == self.dupe

    def test_inactive_kept_account_refused_unless_allowed(self):
        self.keep.is_active = False
        self.keep.save()
        with pytest.raises(CommandError, match="inactive"):
            self.call("jsmith", "JSmith", "--no-input")
        self.call("jsmith", "JSmith", "--no-input", "--allow-inactive-keep")
        assert self.owned_by(self.keep)["tli_created"] == 1

    def test_merge_reports_rename_and_follow_up(self):
        out = self.call("jsmith", "JSmith", "--no-input")
        assert "was renamed from JSmith to JSmith.merged-%d" % self.dupe.pk in out
        assert "Merged JSmith into jsmith" in out
        assert "rename jsmith to the directory's username" in out

    def test_nothing_to_do_on_second_run(self):
        self.call("jsmith", "JSmith", "--no-input")
        out = self.call("jsmith", "JSmith.merged-%d" % self.dupe.pk, "--no-input")
        assert "Nothing to do" in out
        assert "Merged" not in out

    def test_no_input_merges(self):
        self.call("jsmith", "JSmith", "--no-input")
        self.dupe.refresh_from_db()
        assert not self.dupe.is_active
        assert self.owned_by(self.keep)["tli_created"] == 1

    def test_by_id(self):
        self.call(str(self.keep.pk), str(self.dupe.pk), "--ids", "--no-input")
        assert self.owned_by(self.keep)["se_created"] == 1

    def test_confirmation_declined_changes_nothing(self):
        with mock.patch("builtins.input", return_value="no"):
            with pytest.raises(CommandError, match="cancelled"):
                self.call("jsmith", "JSmith")
        self.dupe.refresh_from_db()
        assert self.dupe.is_active
        assert self.owned_by(self.keep)["tli_created"] == 0

    def test_confirmation_accepted_merges(self):
        with mock.patch("builtins.input", return_value="yes"):
            self.call("jsmith", "JSmith")
        self.dupe.refresh_from_db()
        assert not self.dupe.is_active

    def test_same_user_refused(self):
        with pytest.raises(CommandError):
            self.call("jsmith", "jsmith", "--no-input")

    def test_unknown_user_refused(self):
        with pytest.raises(CommandError):
            self.call("jsmith", "nobody", "--no-input")
