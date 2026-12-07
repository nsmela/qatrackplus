"""
Merging a duplicate user account into the account to keep.

A site that switches to a directory backend can end up with two accounts for one person
(#772). Everything a user owns points at the account's id, so merging means repointing
those rows from the duplicate to the account being kept, in one transaction, and then
deactivating the duplicate. The duplicate is never deleted, so nothing is lost if the
wrong pair was chosen.

The rows to move are found from the model metadata rather than from a list, so a model
added later is covered without changing this file:

* every foreign key and one-to-one field that points at the user model, including the
  ones declared with ``related_name='+'`` and the tables behind many-to-many fields such
  as ``groups`` and ``user_permissions``;
* every ``GenericForeignKey`` whose content type is the user model.

A row is left with the duplicate, not moved, when moving it would break a unique
constraint because the kept account already has the matching row (the same group, the
same hours on a service event). The kept account's row always wins. Conditions on a
``UniqueConstraint`` are ignored, so a row is sometimes left behind that could have
moved, but a move never fails on a constraint. A NULL in the unique set counts as a
value: two ``Hours`` rows on one service event with no third party collide. Standard SQL
would accept both, but SQL Server's unique indexes treat NULLs as equal and QATrack+'s
own ``ensure_hours_unique`` check refuses the pair, so such a row stays with the
duplicate.

Some rows are never moved, whatever the kept account has; ``NOT_MOVED`` lists them with
the reason.

The duplicate keeps its rows that were not moved. It is deactivated and renamed to
``<username>.merged-<id>``, so that the directory username it held is free and the next
directory sign-in finds the kept account instead of the inactive duplicate.

The kept account itself is never changed: its username, password, flags, name and email
stay as they are. It gains the duplicate's groups and permissions, though, so
``merge_users`` refuses an inactive kept account unless asked.
"""

import re
from collections import namedtuple

from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.db.models import Q

MergeCount = namedtuple("MergeCount", ["label", "field", "moved", "left"])
MergeCount.__doc__ = """Rows of one model field: how many moved, and how many were left with the duplicate."""

NotMoved = namedtuple("NotMoved", ["label", "field", "count", "reason"])
NotMoved.__doc__ = """Rows of one model field that ``NOT_MOVED`` leaves with the duplicate, and why."""

MergeResult = namedtuple(
    "MergeResult",
    ["counts", "not_moved", "groups_gained", "permissions_gained", "old_username", "new_username", "deactivated"],
)
MergeResult.__doc__ = """
What a merge did, or with ``dry_run`` would do:

* ``counts``: a MergeCount for each model field that had rows to move;
* ``not_moved``: a NotMoved for each ``NOT_MOVED`` model the duplicate has rows of;
* ``groups_gained``: names of the groups the kept account is not in and will be;
* ``permissions_gained``: ``app_label.codename`` of the permissions the kept account does
  not have, directly or through a group, and will;
* ``old_username``, ``new_username``: the duplicate's username before and after (the same
  if it had already been renamed by an earlier merge);
* ``deactivated``: whether the duplicate was active and is deactivated.
"""

# Rows that refer to the user but must not move, keyed by model label, with the reason
# shown to whoever runs the merge. Add a model here only for a reason like this one.
NOT_MOVED = {
    # A token authenticates as its user. Moving the duplicate's would let whoever holds
    # its key act as the kept account; left behind, it belongs to an inactive account,
    # which DRF rejects.
    "authtoken.Token": "API token not moved; issue a new one for KEEP if it needs one",
}


class MergeError(ValueError):
    pass


def user_references():
    """
    Returns every place a row can refer to a user, as (model, field name, extra filter)
    tuples. ``extra`` is a function of the user model's content type, for generic keys.
    """
    User = get_user_model()
    refs = []
    for rel in User._meta.get_fields(include_hidden=True):
        if not rel.auto_created or rel.concrete or rel.many_to_many:
            # many-to-many relations are reached through their table's foreign keys
            continue
        model = rel.related_model
        if model._meta.proxy or not model._meta.managed:
            continue
        refs.append((model, rel.field.name, None))

    for model in apps.get_models():
        if model._meta.proxy or not model._meta.managed:
            continue
        for field in model._meta.private_fields:
            if isinstance(field, GenericForeignKey):
                refs.append((model, field.fk_field, field.ct_field))
    return refs


def _unique_sets(model, field_name):
    """Every set of fields that must be unique together and includes ``field_name``."""
    sets = []
    if model._meta.get_field(field_name).unique:
        sets.append((field_name,))
    sets.extend(tuple(u) for u in model._meta.unique_together if field_name in u)
    for constraint in model._meta.constraints:
        fields = getattr(constraint, "fields", None)
        if fields and field_name in fields:
            sets.append(tuple(fields))
    return sets


def _move_rows(model, field_name, ct_field, keep, duplicate, user_ct):
    """Repoints one field's rows from the duplicate to the kept user. Returns (moved, left)."""
    field = model._meta.get_field(field_name)
    if ct_field is None:
        attname = field.attname
        old, new = (getattr(u, field.target_field.attname) for u in (duplicate, keep))
        scope = {}
    else:
        attname = field_name
        old, new = duplicate.pk, keep.pk
        scope = {model._meta.get_field(ct_field).attname: user_ct.pk}

    manager = model._base_manager
    rows = manager.filter(**scope, **{attname: old})
    unique_sets = _unique_sets(model, field_name)
    if not unique_sets:
        return rows.update(**{attname: new}), 0

    moved = left = 0
    for row in rows:
        collides = False
        for names in unique_sets:
            lookup = {attname: new}
            for name in names:
                if name != field_name:
                    other = model._meta.get_field(name).attname
                    lookup[other] = getattr(row, other)
            if manager.filter(**lookup).exclude(pk=row.pk).exists():
                collides = True
                break
        if collides:
            left += 1
        else:
            manager.filter(pk=row.pk).update(**{attname: new})
            moved += 1
    return moved, left


def _permission_names(user):
    """``app_label.codename`` of every permission the user has directly or through a group."""
    perms = Permission.objects.filter(Q(user=user) | Q(group__user=user))
    return set(perms.values_list("content_type__app_label", "codename"))


def _renamed(duplicate):
    """
    The name that frees the duplicate's username: ``<username>.merged-<id>``, cut to fit
    the username field, with a further ``-<n>`` if another account (ignoring case) has it.
    A duplicate already renamed by an earlier merge keeps its name.
    """
    User = get_user_model()
    username = duplicate.get_username()
    if re.search(r"\.merged-%s(-\d+)?$" % re.escape(str(duplicate.pk)), username):
        return username
    max_length = User._meta.get_field(User.USERNAME_FIELD).max_length
    others = User._default_manager.exclude(pk=duplicate.pk)
    n = 0
    while True:
        suffix = ".merged-%s" % duplicate.pk + ("-%d" % n if n else "")
        name = username[:max_length - len(suffix)] + suffix
        if not others.filter(**{User.USERNAME_FIELD + "__iexact": name}).exists():
            return name
        n += 1


def merge_users(keep, duplicate, dry_run=False, allow_inactive_keep=False):
    """
    Moves everything that refers to ``duplicate`` over to ``keep`` (except ``NOT_MOVED``),
    then deactivates ``duplicate`` and renames it to free its username, all in one
    transaction. With ``dry_run`` the same work is done and then rolled back, so the
    result is exactly what a real merge would do.

    Returns a MergeResult. Raises MergeError if the two are the same account, or if
    ``keep`` is inactive and ``allow_inactive_keep`` is not set: the kept account gains
    the duplicate's groups and permissions, which is not expected of an inactive one.
    """
    if keep.pk == duplicate.pk:
        raise MergeError("The account to keep and the duplicate are the same account.")
    if not keep.is_active and not allow_inactive_keep:
        raise MergeError(
            "The account to keep (%s) is inactive. Activate it first, or allow merging into "
            "an inactive account." % keep.get_username()
        )

    User = get_user_model()
    user_ct = ContentType.objects.get_for_model(User)
    username_field = User.USERNAME_FIELD
    old_username = duplicate.get_username()
    was_active = duplicate.is_active
    counts = []
    not_moved = []
    with transaction.atomic():
        groups_gained = sorted(
            Group.objects.filter(user=duplicate).exclude(user=keep).values_list("name", flat=True)
        )
        permissions_gained = sorted(
            "%s.%s" % p for p in _permission_names(duplicate) - _permission_names(keep)
        )

        for model, field_name, ct_field in user_references():
            label = model._meta.label
            if label in NOT_MOVED:
                count = model._base_manager.filter(**{field_name: duplicate}).count()
                if count:
                    not_moved.append(NotMoved(label, field_name, count, NOT_MOVED[label]))
                continue
            moved, left = _move_rows(model, field_name, ct_field, keep, duplicate, user_ct)
            if moved or left:
                counts.append(MergeCount(label, field_name, moved, left))

        new_username = _renamed(duplicate)
        setattr(duplicate, username_field, new_username)
        duplicate.is_active = False
        duplicate.save(update_fields=[username_field, "is_active"])

        if dry_run:
            transaction.set_rollback(True)

    if dry_run:
        duplicate.refresh_from_db(fields=[username_field, "is_active"])
    return MergeResult(
        counts, not_moved, groups_gained, permissions_gained, old_username, new_username, was_active,
    )
