Tests and Other QC
==================


.. toctree::
   :maxdepth: 1
   :caption: Contents:

   categories
   frequencies
   statuses
   tests
   test_lists
   test_list_cycles
   assign_to_unit
   tolerances
   setting_refs_and_tols
   auth
   contacts
   auto_review
   email
   auto_schedule
   testpack


.. _initial_qa_config:

Initial Configuration
---------------------

Before you start defining tests and test lists for the first time it is a good
idea to begin by doing some initial configuration.

#. :ref:`Add Test Categories <qa_categories>`
#. :ref:`Add Test List Frequencies <qa_frequencies>`
#. :ref:`Add Test List Statuses <qa_statuses>`
#. :ref:`Add Test Tolerances <qa_tolerances>`

After that is complete, you can move on to:

#. :ref:`Add Tests <qa_tests>`
#. :ref:`Add Test Lists <qa_test_lists>`
#. :ref:`Add Test List Cycles <qa_test_list_cycles>` (optional)
#. :ref:`Assign Test Lists to Units <qa_assign_to_unit>`
#. :ref:`Set Test References and Tolerances <qa_ref_tols>`

A step-by-step tutorial to walk you through the process of :ref:`configuring a new
test list and assigning it to a unit <tutorial_step_by_step>` available on our
:ref:`Tutorials Page <tutorials>`.

.. _qa_admin_classic:

About the Screenshots: Classic QC Admin Pages
---------------------------------------------

The pictures in these pages show the QC admin pages as they look by default,
with their cards and the Test List Builder. If your site has
:ref:`QC_ADMIN_CLASSIC <setting_qc_admin_classic>` turned on, you'll see the
older pages instead: Django's standard forms and lists, as they were before the
redesign. Both save the same information and check it the same way, so the
steps here still apply; only the look differs.

A few features only exist in the newer pages, so in classic mode you won't find:

* the Test List Builder's search, drag-and-drop cards, sublist cards and
  *Duplicate* button (the classic Test List page has a table of test and
  sublist ids that you reorder by dragging the rows);
* the machine view of a test list, and the Reference & Tolerance, New Tolerance
  and Assign to Machine dialogues (use **Set References & Tolerances**,
  **Tolerances** and **Assign Test Lists to Units** instead);
* the Test List *Preview* tab that shows the Perform QC page;
* the *Save As…* dialogue (Django's **Save as new** button makes the copy);
* the test list cycle's day builder (the classic page lists the days in a
  table of test list ids and their order);
* the test list picker and contents preview when assigning test lists to units;
* the *Used In* cards, the frequency's *Next due dates* list (the classic page
  shows a calendar of sample occurrences instead) and the live previews of
  tolerances, status labels and number formats.

Admin Tutorials
---------------

For a list of tutorials avaialable please visit our :ref:`Tutorials Page <tutorials>`.
