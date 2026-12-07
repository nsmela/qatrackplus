"""Give older Yes/No references the Boolean type.

Older versions of the Unit Test Info admin saved the reference of a Boolean
(Yes/No) test with the numerical type: value 1 for Yes, 0 for No. Pass/fail only
ever looks at the value, so every result was judged correctly, but anything that
shows such a reference without knowing its test reads "1" or "0" instead of "Yes"
or "No".

This sets ``type`` to ``'boolean'`` on those rows, in place. The value, the row's
id (so every result and history entry that points at it) and who set it and when
(``created``/``created_by``/``modified``/``modified_by``) are left exactly as they
were: a queryset ``update()`` does not touch ``auto_now`` fields. No result is
re-evaluated.

A Reference row is converted only when all of these hold:

- its type is not already ``'boolean'``;
- its value is exactly 0 or 1;
- at least one UnitTestInfo or TestInstance points at it;
- everything that points at it belongs to a Boolean test: every UnitTestInfo's
  test, every TestInstance's ``unit_test_info.test``, and every
  UnitTestInfoChange's ``unit_test_info.test`` (an old reference kept in a test's
  history).

So a row also used by a non-Boolean test (Copy References & Tolerances can share
one row between units), a row nothing points at, and a row on a Boolean test whose
value is neither 0 nor 1 are all left alone; the last two kinds of skip are counted
and printed.

The work is done in batches of Reference ids, walking the table by primary key, so
a site with millions of test instances never loads them into memory. Each batch
asks the database, with correlated EXISTS subqueries that stop at the first
matching row, which candidates are used by a Boolean test and which are also used
by anything else; both use the indexes on the foreign keys. The id lists that do
reach the database are at most BATCH_SIZE long, well under SQL Server's 2100
parameter limit. All of it is ordinary ORM, so each backend writes its own SQL.

Running it again finds nothing left to convert. Reversing it does nothing: the
Boolean type is the right one for these rows, and the older code read them the
same way.
"""

from django.db import migrations
from django.db.models import Exists, OuterRef, Q

# The stored values of qa.models.BOOLEAN (Test.type and Reference.type); the
# constant itself is not imported, as migrations must not depend on today's models.
BOOLEAN = 'boolean'

BATCH_SIZE = 500


def convert_legacy_boolean_references(apps, schema_editor, log=None, batch_size=BATCH_SIZE):
    """Set the Boolean type on numerical-typed 0/1 references used only by Boolean tests.

    Returns ``{'converted': n, 'shared': n, 'not_zero_or_one': n}``: how many rows
    were converted, how many were skipped because a non-Boolean test also uses
    them, and how many on Boolean tests were skipped because their value is
    neither 0 nor 1.
    """
    Reference = apps.get_model('qa', 'Reference')
    UnitTestInfo = apps.get_model('qa', 'UnitTestInfo')
    TestInstance = apps.get_model('qa', 'TestInstance')
    UnitTestInfoChange = apps.get_model('qa', 'UnitTestInfoChange')
    db = schema_editor.connection.alias if schema_editor is not None else 'default'

    ref = OuterRef('pk')
    used_by_boolean = Q(Exists(UnitTestInfo.objects.using(db).filter(reference=ref, test__type=BOOLEAN))) | Q(
        Exists(TestInstance.objects.using(db).filter(reference=ref, unit_test_info__test__type=BOOLEAN))
    )
    used_by_other = (
        Q(Exists(UnitTestInfo.objects.using(db).filter(reference=ref).exclude(test__type=BOOLEAN)))
        | Q(Exists(TestInstance.objects.using(db).filter(reference=ref).exclude(unit_test_info__test__type=BOOLEAN)))
        | Q(
            Exists(
                UnitTestInfoChange.objects.using(db).filter(reference=ref).exclude(unit_test_info__test__type=BOOLEAN)
            )
        )
    )

    counts = {'converted': 0, 'shared': 0, 'not_zero_or_one': 0}
    candidates = Reference.objects.using(db).exclude(type=BOOLEAN).filter(used_by_boolean).order_by('pk')
    last_pk = None
    while True:
        page = candidates if last_pk is None else candidates.filter(pk__gt=last_pk)
        batch = list(page.values_list('pk', 'value')[:batch_size])
        if not batch:
            break
        last_pk = batch[-1][0]

        zero_or_one = [pk for pk, value in batch if value in (0, 1)]
        counts['not_zero_or_one'] += len(batch) - len(zero_or_one)
        if not zero_or_one:
            continue
        shared = set(
            Reference.objects.using(db).filter(pk__in=zero_or_one).filter(used_by_other).values_list('pk', flat=True)
        )
        counts['shared'] += len(shared)
        convert = [pk for pk in zero_or_one if pk not in shared]
        if convert:
            # update(), not save(): created/created_by (the page's "Set by" and
            # "Date") and modified/modified_by stay exactly as they were
            counts['converted'] += Reference.objects.using(db).filter(pk__in=convert).update(type=BOOLEAN)

    if log is not None:
        log(
            '\n  Yes/No references given the Boolean type: %(converted)d converted; '
            '%(shared)d left as they were because a non-Boolean test also uses them; '
            '%(not_zero_or_one)d on Boolean tests left as they were because their value is not 0 or 1.' % counts
        )
    return counts


def forwards(apps, schema_editor):
    convert_legacy_boolean_references(apps, schema_editor, log=print)


class Migration(migrations.Migration):
    dependencies = [
        ('qa', '0062_alter_test_choices_alter_tolerance_mc_pass_choices_and_more'),
    ]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
