from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from qatrack.accounts.merge import MergeError, merge_users


class Command(BaseCommand):
    help = (
        "Merge a duplicate user account into the account to keep: everything the duplicate "
        "owns (QC sessions, reviews, service events, comments, groups, permissions...) moves "
        "to the kept account, and the duplicate is deactivated and renamed to free its username, "
        "not deleted. The duplicate's API token is not moved. "
        "Back up your database before running this without --dry-run."
    )

    def add_arguments(self, parser):
        parser.add_argument("keep", help="Username of the account to keep (its id with --ids).")
        parser.add_argument("duplicate", help="Username of the duplicate account (its id with --ids).")
        parser.add_argument(
            "--ids", action="store_true",
            help="Read KEEP and DUPLICATE as user ids instead of usernames.",
        )
        parser.add_argument(
            "--dry-run", action="store_true",
            help="Show what would move without changing anything.",
        )
        parser.add_argument(
            "--no-input", action="store_false", dest="interactive",
            help="Don't ask for confirmation before merging.",
        )
        parser.add_argument(
            "--allow-inactive-keep", action="store_true",
            help="Merge even though the account to keep is inactive.",
        )

    def get_user(self, value, by_id):
        User = get_user_model()
        try:
            if by_id:
                return User.objects.get(pk=int(value))
            return User.objects.get(username=value)
        except (User.DoesNotExist, ValueError):
            raise CommandError("No user with %s %r." % ("id" if by_id else "username", value))

    def describe(self, label, user):
        def yes_no(flag):
            return "yes" if flag else "no"

        return "%s: %s (id %s, %s, %s; active: %s, staff: %s, superuser: %s)" % (
            label, user.username, user.pk, user.get_full_name() or "no name", user.email or "no email",
            yes_no(user.is_active), yes_no(user.is_staff), yes_no(user.is_superuser),
        )

    def handle(self, *args, **options):
        keep = self.get_user(options["keep"], options["ids"])
        duplicate = self.get_user(options["duplicate"], options["ids"])
        if keep.pk == duplicate.pk:
            raise CommandError("The account to keep and the duplicate are the same account.")

        self.stdout.write(self.describe("Keep", keep))
        self.stdout.write(self.describe("Duplicate", duplicate))

        allow_inactive_keep = options["allow_inactive_keep"]
        try:
            result = merge_users(keep, duplicate, dry_run=True, allow_inactive_keep=allow_inactive_keep)
        except MergeError as e:
            raise CommandError(str(e))

        if self.nothing_to_do(result):
            self.stdout.write(
                "Nothing to do: nothing to move, and %s is already inactive and renamed." % duplicate.username
            )
            return

        self.write_result(result, keep, dry_run=True)
        if (duplicate.is_staff and not keep.is_staff) or (duplicate.is_superuser and not keep.is_superuser):
            self.stdout.write(self.style.WARNING(
                "Warning: %s is staff or superuser and %s is not: staff/superuser flags are not "
                "copied; set them by hand if intended." % (duplicate.username, keep.username)
            ))

        if options["dry_run"]:
            self.stdout.write("Dry run: nothing was changed.")
            return

        if options["interactive"]:
            answer = input(
                "Move these rows to %s and deactivate %s? Type 'yes' to continue: " %
                (keep.username, duplicate.username)
            )
            if answer.strip().lower() != "yes":
                raise CommandError("Merge cancelled: nothing was changed.")

        result = merge_users(keep, duplicate, allow_inactive_keep=allow_inactive_keep)
        self.write_result(result, keep, dry_run=False)
        self.stdout.write(self.style.SUCCESS(
            "Merged %s into %s; %s is now inactive." % (result.old_username, keep.username, result.new_username)
        ))
        self.stdout.write(
            "If the directory's username for this person is not %s in some letter case, rename %s "
            "to the directory's username so they sign in to it." % (keep.username, keep.username)
        )

    def nothing_to_do(self, result):
        return (
            not any(c.moved for c in result.counts)
            and not result.deactivated
            and result.new_username == result.old_username
        )

    def write_result(self, result, keep, dry_run):
        verb, gain, was = ("to move", "would gain", "would be") if dry_run else ("moved", "gained", "was")
        if not result.counts:
            self.stdout.write("Nothing refers to the duplicate account.")
        for c in result.counts:
            line = "  %s.%s: %d %s" % (c.label, c.field, c.moved, verb)
            if c.left:
                line += ", %d left with the duplicate (the kept account already has them)" % c.left
            self.stdout.write(line)
        for n in result.not_moved:
            self.stdout.write("  %s.%s: %d not moved. %s." % (n.label, n.field, n.count, n.reason))
        self.stdout.write("%s %s groups: %s" % (keep.username, gain, ", ".join(result.groups_gained) or "none"))
        self.stdout.write(
            "%s %s permissions: %s" % (keep.username, gain, ", ".join(result.permissions_gained) or "none")
        )
        if result.new_username != result.old_username:
            self.stdout.write(
                "The duplicate %s renamed from %s to %s, so its username is free for the kept account." %
                (was, result.old_username, result.new_username)
            )
