from unittest import mock

from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.auth.models import Group, Permission, User
from django.test import Client
from django.urls import reverse
from rest_framework.authtoken.models import Token

from qatrack.accounts.tests.test_merge import MergeFixture
from qatrack.qa import models as qa_models
from qatrack.qa.utils import get_internal_user

DUPLICATES_URL = reverse("admin:accounts_user_duplicates")
MERGE_URL = reverse("admin:accounts_user_merge")


def merge_query(keep, duplicate):
    return {"keep": keep.pk, "duplicate": duplicate.pk}


class MergeAdminFixture(MergeFixture):
    """MergeFixture's pair (jsmith keeps, JSmith is the duplicate) and a signed-in superuser."""

    def setUp(self):
        super().setUp()
        self.admin = User.objects.create_superuser("boss", "boss@example.com", "password")
        self.client.force_login(self.admin)

    def snapshot(self):
        return (
            self.owned_by(self.keep),
            self.owned_by(self.dupe),
            list(User.objects.order_by("pk").values_list("username", "is_active")),
            LogEntry.objects.count(),
        )


class TestPermissions(MergeAdminFixture):

    def user_admin(self):
        """A staff user, not superuser, with every permission on users."""
        staff = User.objects.create_user("staff", password="password", is_staff=True)
        staff.user_permissions.add(*Permission.objects.filter(content_type__app_label="auth", content_type__model="user"))
        return staff

    def urls(self):
        return [DUPLICATES_URL, MERGE_URL + "?keep=%d&duplicate=%d" % (self.keep.pk, self.dupe.pk)]

    def test_anonymous_sent_to_login(self):
        self.client.logout()
        for url in self.urls():
            resp = self.client.get(url)
            assert resp.status_code == 302 and "login" in resp.url
        resp = self.client.post(MERGE_URL, merge_query(self.keep, self.dupe))
        assert resp.status_code == 302 and "login" in resp.url
        self.dupe.refresh_from_db()
        assert self.dupe.is_active

    def test_staff_who_is_not_superuser_refused(self):
        self.client.force_login(self.user_admin())
        before = self.snapshot()
        for url in self.urls():
            assert self.client.get(url).status_code == 403
        assert self.client.post(MERGE_URL, merge_query(self.keep, self.dupe)).status_code == 403
        assert self.snapshot() == before

    def test_superuser_allowed(self):
        for url in self.urls():
            assert self.client.get(url).status_code == 200

    def test_changelist_link_and_action_for_superuser_only(self):
        resp = self.client.get(reverse("admin:auth_user_changelist"))
        assert DUPLICATES_URL in resp.content.decode()
        assert "merge_selected_users" in resp.content.decode()

        self.client.force_login(self.user_admin())
        resp = self.client.get(reverse("admin:auth_user_changelist"))
        assert resp.status_code == 200
        assert DUPLICATES_URL not in resp.content.decode()
        assert "merge_selected_users" not in resp.content.decode()


class TestDuplicatesList(MergeAdminFixture):

    def test_groups_case_variants_and_shared_emails(self):
        User.objects.create_user("jdoe", email="Jane.Doe@example.com")
        User.objects.create_user("jane", email="jane.doe@EXAMPLE.com")
        User.objects.create_user("unique", email="unique@example.com")
        User.objects.create_user("noemail1", email="")
        User.objects.create_user("noemail2", email="")

        resp = self.client.get(DUPLICATES_URL)

        by_username = [sorted(u.username for u, _ in group) for group in resp.context["username_groups"]]
        by_email = [sorted(u.username for u, _ in group) for group in resp.context["email_groups"]]
        assert by_username == [["JSmith", "jsmith"]]
        assert by_email == [["jane", "jdoe"]]
        content = resp.content.decode()
        assert "unique" not in content and "noemail1" not in content

    def test_each_account_links_to_merge_into_the_others(self):
        resp = self.client.get(DUPLICATES_URL)
        (group,) = resp.context["username_groups"]
        user, others = group[1]
        assert user == self.dupe
        assert [o for o, _ in others] == [self.keep]
        url = others[0][1]
        assert url == MERGE_URL + "?keep=%d&duplicate=%d" % (self.keep.pk, self.dupe.pk)
        assert url.replace("&", "&amp;") in resp.content.decode()

    def test_no_duplicates(self):
        self.dupe.username = "someone.else"
        self.dupe.save()
        resp = self.client.get(DUPLICATES_URL)
        assert resp.context["username_groups"] == [] and resp.context["email_groups"] == []
        assert "No usernames differ only in letter case." in resp.content.decode()

    def test_accounts_already_merged_are_not_listed_again(self):
        self.keep.email = self.dupe.email = "j.smith@example.com"
        self.keep.save()
        self.dupe.save()
        assert len(self.client.get(DUPLICATES_URL).context["email_groups"]) == 1

        self.client.post(MERGE_URL, merge_query(self.keep, self.dupe))

        resp = self.client.get(DUPLICATES_URL)
        assert resp.context["username_groups"] == [] and resp.context["email_groups"] == []

    def test_three_accounts_in_one_group(self):
        User.objects.create_user("JSMITH")
        (group,) = self.client.get(DUPLICATES_URL).context["username_groups"]
        assert sorted(u.username for u, _ in group) == ["JSMITH", "JSmith", "jsmith"]
        assert all(len(others) == 2 for _, others in group)

    def test_grouping_does_not_depend_on_how_the_database_folds_case(self):
        # SQLite's LOWER() leaves non-ASCII letters alone; Python's lower() does not
        User.objects.create_user("ÉRIC")
        User.objects.create_user("éric")
        groups = self.client.get(DUPLICATES_URL).context["username_groups"]
        assert ["ÉRIC", "éric"] in [sorted(u.username for u, _ in group) for group in groups]

    def test_pages_can_not_be_framed(self):
        for url in [DUPLICATES_URL, MERGE_URL + "?keep=%d&duplicate=%d" % (self.keep.pk, self.dupe.pk)]:
            assert self.client.get(url)["X-Frame-Options"] == "DENY"


class TestMergeConfirmation(MergeAdminFixture):

    def test_get_changes_nothing_and_shows_the_dry_run(self):
        Token.objects.create(user=self.dupe)
        before = self.snapshot()

        resp = self.client.get(MERGE_URL, merge_query(self.keep, self.dupe))

        assert resp.status_code == 200
        assert self.snapshot() == before
        content = resp.content.decode()
        result = resp.context["result"]
        assert result.groups_gained == ["physicists"]
        assert result.permissions_gained == ["qa.add_testlistinstance"]
        assert "physicists" in content and "qa.add_testlistinstance" in content
        counts = {(c.label, c.field): (c.moved, c.left) for c in result.counts}
        assert counts[("qa.TestListInstance", "created_by")] == (1, 0)
        assert "qa.TestListInstance.created_by" in content
        assert "Test List Instances (Created by)" in content
        assert "JSmith.merged-%d" % self.dupe.pk in content
        assert "authtoken.Token.user" in content and "API token is not moved" in content
        assert "Staff and superuser flags are not" in content
        assert 'name="csrfmiddlewaretoken"' in content
        assert "Back up your database" in content

    def test_swap_link(self):
        resp = self.client.get(MERGE_URL, merge_query(self.keep, self.dupe))
        assert resp.context["swap_url"] == MERGE_URL + "?keep=%d&duplicate=%d" % (self.dupe.pk, self.keep.pk)

    def test_post_merges(self):
        before = self.owned_by(self.dupe)

        resp = self.client.post(MERGE_URL, merge_query(self.keep, self.dupe))

        assert resp.status_code == 200
        assert resp.context["done"]
        assert self.owned_by(self.keep) == before
        assert not any(self.owned_by(self.dupe).values())
        self.dupe.refresh_from_db()
        assert not self.dupe.is_active
        assert self.dupe.username == "JSmith.merged-%d" % self.dupe.pk
        assert User.objects.filter(pk=self.dupe.pk).exists()
        assert qa_models.TestListInstance.objects.get(pk=self.tli.pk).created_by == self.keep

        entry = LogEntry.objects.get(object_id=str(self.keep.pk), action_flag=CHANGE)
        assert entry.user == self.admin
        assert "JSmith" in entry.change_message and self.dupe.username in entry.change_message

        content = resp.content.decode()
        assert "has been merged into" in content
        assert "rename jsmith" in content  # the follow-up advice
        assert 'type="submit"' not in content.split('id="content-main"')[1]

    def test_action_leads_to_confirmation_with_older_account_kept(self):
        resp = self.client.post(reverse("admin:auth_user_changelist"), {
            "action": "merge_selected_users",
            "_selected_action": [self.dupe.pk, self.keep.pk],
        })
        assert resp.status_code == 302
        assert resp.url == MERGE_URL + "?keep=%d&duplicate=%d" % (self.keep.pk, self.dupe.pk)
        assert self.client.get(resp.url).status_code == 200

    def test_action_needs_exactly_two(self):
        before = self.snapshot()
        resp = self.client.post(reverse("admin:auth_user_changelist"), {
            "action": "merge_selected_users",
            "_selected_action": [self.dupe.pk, self.keep.pk, self.admin.pk],
        }, follow=True)
        assert "Select exactly two users to merge." in resp.content.decode()
        assert self.snapshot() == before


class TestMergeRefused(MergeAdminFixture):

    def assert_refused(self, data, message, method="post"):
        before = self.snapshot()
        resp = getattr(self.client, method)(MERGE_URL, data)
        assert resp.status_code == 200
        content = resp.content.decode()
        assert "These accounts can't be merged." in content
        assert message in content
        assert "result" not in resp.context
        assert self.snapshot() == before

    def test_same_account(self):
        for method in ("get", "post"):
            self.assert_refused(
                merge_query(self.keep, self.keep), "the same account", method=method,
            )

    def test_unknown_and_bad_ids(self):
        for data in [
            {"keep": self.keep.pk, "duplicate": 999999},
            {"keep": "abc", "duplicate": self.dupe.pk},
            {"keep": self.keep.pk},
            {},
        ]:
            for method in ("get", "post"):
                self.assert_refused(data, "", method=method)

    def test_inactive_kept_account(self):
        self.keep.is_active = False
        self.keep.save()
        for method in ("get", "post"):
            self.assert_refused(merge_query(self.keep, self.dupe), "is inactive", method=method)

    def test_inactive_kept_account_is_refused_by_the_page_in_its_own_words(self):
        self.keep.is_active = False
        self.keep.save()
        self.assert_refused(merge_query(self.keep, self.dupe), "activate it first", method="get")

    def test_already_merged_pair_is_refused(self):
        self.client.post(MERGE_URL, merge_query(self.keep, self.dupe))
        for method in ("get", "post"):
            self.assert_refused(merge_query(self.keep, self.dupe), "has already been merged", method=method)

    def test_merge_is_undone_if_it_can_not_be_recorded(self):
        before = self.snapshot()
        with mock.patch.object(LogEntry.objects, "log_action", side_effect=RuntimeError("no log")):
            with self.assertRaises(RuntimeError):
                self.client.post(MERGE_URL, merge_query(self.keep, self.dupe))
        assert self.snapshot() == before

    def test_merging_yourself_away(self):
        for method in ("get", "post"):
            self.assert_refused(merge_query(self.keep, self.admin), "You are signed in as boss", method=method)

    def test_merging_into_yourself_is_allowed(self):
        resp = self.client.get(MERGE_URL, merge_query(self.admin, self.dupe))
        assert "result" in resp.context

    def test_internal_user(self):
        internal = get_internal_user()
        self.assert_refused(merge_query(self.keep, internal), "The account QATrack+ Internal can&#x27;t be merged.")


class TestCsrf(MergeAdminFixture):

    def test_post_without_csrf_token_refused(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)
        before = self.snapshot()
        resp = client.post(MERGE_URL, merge_query(self.keep, self.dupe))
        assert resp.status_code == 403
        assert self.snapshot() == before

    def test_post_with_csrf_token_merges(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)
        resp = client.get(MERGE_URL, merge_query(self.keep, self.dupe))
        token = resp.cookies["csrftoken"].value
        resp = client.post(MERGE_URL, {**merge_query(self.keep, self.dupe), "csrfmiddlewaretoken": token})
        assert resp.status_code == 200
        self.dupe.refresh_from_db()
        assert not self.dupe.is_active
        assert Group.objects.get(name="physicists").user_set.filter(pk=self.keep.pk).exists()
