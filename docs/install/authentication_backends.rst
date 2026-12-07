.. _auth_backends:

Authentication Backends
=======================

QATrack+ has a few different methods of authenticating users:

* The built in Django backend. No additional configuration is required but
  users and their group memberships need to be managed manually.
* :ref:`Active Directory <active_directory>`.  Use your hospitals AD system for managing
  users and groups.
* :ref:`Active Directory Federiation Services <auth_adfs>`.  Use your hospitals AD FS system for managing
  users and groups.

.. _active_directory:

Active Directory
----------------

Using an existing Active Directory server to do your user authentication is a
great way to simply the management of users for your QATrack+ system.  It's
especially convenient for your users that they don't have to remember "yet
another password" and can simply use their network logon.  QATrack+ comes with
an Active Directory backend and it's configuration will be described below.

Installation of python-ldap
...........................

Windows
~~~~~~~

There are binaries available on this page: https://github.com/cgohlke/python-ldap-build.
Download the relevant wheel for your Python installation (e.g.
python_ldap-3.4.5-cp312-cp312-win_amd64.whl) and install the file directly into your venv:

.. code-block:: console

    uv pip install C:\path\to\python_ldap-3.4.5-cp312-cp312-win_amd64.whl


To confirm your installation is working, activate your virtual env and verify the import works

.. code-block:: console

    cd C:\deploy\qatrackplus
    .\.venv\Scripts\Activate.ps1
    python -c "import ldap; print(ldap.__version__)"

If that command prints the ldap version then ldap is installed correctly.

Linux
~~~~~


There are some pre-requisistes that need to be installed before python-ldap. 

At the time of writing on Ubuntu this looks like:

.. code-block:: console

    sudo apt-get install build-essential python3-dev python2.7-dev \
        libldap2-dev libsasl2-dev slapd ldap-utils

    source ~/venvs/qatrack3/bin/activate
    pip install python-ldap

See https://www.python-ldap.org/en/latest/installing.html for more details.


Configuring QATrack+ to use your Active Directory Server
........................................................

Copy the following lines to your `local_settings.py` file:

.. code-block:: python

    #-----------------------------------------------------------------------------
    # Authentication backend settings
    AUTHENTICATION_BACKENDS = (
        'django.contrib.auth.backends.ModelBackend',
        'qatrack.accounts.backends.ActiveDirectoryGroupMembershipSSLBackend',
    )

    # active directory settings (not required if only using ModelBackend
    AD_DNS_NAME = 'your.ad.server.yourhospital.com'

    # If using non-SSL use these
    AD_LDAP_PORT = 389
    AD_LDAP_URL = 'ldap://%s:%s' % (AD_DNS_NAME, AD_LDAP_PORT)

    # If using SSL use these:
    # AD_LDAP_PORT=636
    # AD_LDAP_URL='ldaps://%s:%s' % (AD_DNS_NAME,AD_LDAP_PORT)

    AD_CERT_FILE = None  # AD_CERT_FILE='/path/to/your/cert.txt'

    AD_SEARCH_DN = "dc=yourdomain,dc=yourhospital,dc=com"
    AD_NT4_DOMAIN = "YOURDOMAIN"  # Network domain that AD server is part of

    AD_SEARCH_FIELDS = ['mail', 'givenName', 'sn', 'sAMAccountName', 'memberOf']

    AD_DEBUG_FILE = "C:/deploy/qatrackplus/logs/ad_log.txt"
    AD_DEBUG = False # set to True and restart QATrack+ Web Service if you need to debug AD Connection

You will also obviously have to modify `AD_DNS_NAME1, `AD_SEARCH_DN` and
`AD_NT4_DOMAIN` to suit your own Active Directory setup.  The complete set of
Active Directory settings are described here: :ref:`Active Directory Settings
<settings_ad>`.

With SSL (``ldaps``), set ``AD_CERT_FILE`` when your directory server's
certificate comes from your organization's own certificate authority (CA): the
path to that CA's certificate, in PEM format, in a file the user QATrack+ runs
as can read. See ``AD_CERT_FILE`` in :ref:`Active Directory Settings
<settings_ad>`, and if you run QATrack+ with Docker, :ref:`docker_ldaps`.

After you have saved that file, you will need to restart your application
server (or for example your CherryPy service).

.. _auth_adfs:

Active Directory Federation Services (ADFS)
-------------------------------------------

As of version 3.1.0 comes with an ADFS backend for Single Sign On (SSO).  This
can provide a convenient way for your users to log into QATrack+ using their
hospital network login.

There are two backends you can potentially use for using ADFS for SSO.  There
is the raw `django_adfs.backends.AdfsAuthCodeBackend` which you can read more
about at https://django-auth-adfs.readthedocs.io/en/latest/settings_ref.html
and there is the `qatrack.accounts.backends.QATrackAdfsAuthCodeBackend` which
is a wrapper around the `AdfsAuthCodeBackend` with some QATrack+ specific
functionality added. In order to enable one of these backends you need to set your
`AUTHENTICATION_BACKENDS` setting like:

.. code:: python

    AUTHENTICATION_BACKENDS = [
        'qatrack.accounts.backends.QATrackAccountBackend',
        'qatrack.accounts.backends.QATrackAdfsAuthCodeBackend',
        # or comment above and uncomment below
        # 'django_adfs.backends.AdfsAuthCodeBackend'
    ]


Configuring your ADFS Server
............................

Please see the following guides to configure your ADFS Server to allow
access for QATrack+:

.. toctree::
    :maxdepth: 1

    adfs_server_2016
    adfs_server_2012


.. _auth_adfs_settings:

Configuring QATrack+ to use ADFS
................................

Copy the following lines to your `local_settings.py` file:

.. code:: python

    AUTHENTICATION_BACKENDS = [
        'qatrack.accounts.backends.QATrackAccountBackend',
        'qatrack.accounts.backends.QATrackAdfsAuthCodeBackend',
    ]

    # AD FS settings.
    AUTH_ADFS = {
        "SERVER": "some.adfs.server.com",
        "CLIENT_ID": "qatrackplus",
        "RELYING_PARTY_ID": "https://your.qatrackserver.com",
        "AUDIENCE": "https://your.qatrackserver.com",
        "CLAIM_MAPPING": {
            "first_name": "given_name",
            "last_name": "family_name",
            "email": "email"
        },
        "USERNAME_CLAIM": "winaccountname",
        "GROUPS_CLAIM": "group",
    }


If you require a different configuration for some reason, more options and settings
are described in https://django-auth-adfs.readthedocs.io/en/latest/settings_ref.html


.. _auth_existing_accounts:

Moving existing users to Active Directory or ADFS
-------------------------------------------------

If your users already have QATrack+ accounts, a little preparation before you
switch Active Directory or ADFS on makes sure each person signs in to the
account that holds their QC history, instead of getting a new, empty one.

QATrack+ finds a user's account by username. When someone signs in through
Active Directory, ADFS or Windows integrated authentication, QATrack+ uses the
account whose username matches the one the directory gives, ignoring letter
case, so ``JSmith`` from the directory signs in to an existing ``jsmith``
account. Only differences in letter case are matched: ``admın`` (with a dotless
ı) or a name with accents does not match ``admin``. If no account matches, a new
one is created. So any other difference
gives that person a second account: ``john.smith`` locally and ``jsmith`` in the
directory, for example, or ``HOSPITAL\jsmith`` or ``jsmith@hospital.org`` from the
directory. If several accounts differ only in case (``jsmith`` and ``JSMITH``)
and none matches exactly, QATrack+ can't tell which one is right, so it creates
a new account as before and writes a warning to the log. A matching account that
has been deactivated is still the match: that person can't sign in until it is
activated again, where before a fresh account would have been created for them.

Before you switch over:

#. Find out exactly what username the directory gives. For Active Directory
   this is the ``sAMAccountName`` (``AD_LU_ACCOUNT_NAME``); for ADFS it is the
   claim named in ``USERNAME_CLAIM`` (``winaccountname`` above). Sign in once
   with a test account and check ``auth.log`` in your logs folder to see it,
   including any domain prefix.
#. If the directory adds a prefix like ``HOSPITAL\``, strip it with
   ``AD_CLEAN_USERNAME_STRING`` or ``AD_CLEAN_USERNAME`` (Active Directory) or
   ``ACCOUNTS_CLEAN_USERNAME`` (ADFS). See :ref:`Active Directory Settings
   <settings_ad>` and :ref:`ACCOUNTS_CLEAN_USERNAME <accounts_clean_username>`.
#. Rename any existing account whose username is not the directory username
   in the admin's user list. Renaming an account keeps all of its history.
#. With ADFS you can also add ``"CREATE_NEW_USERS": False`` to ``AUTH_ADFS``
   while you switch over, so that ADFS signs people in only to accounts that
   already exist and never creates one. Turn it back on (or remove it) once
   everyone is signed in, if you want new staff to get accounts automatically.
   With the plain ``django_auth_adfs`` backend, which matches usernames
   exactly, this setting is the only protection against duplicate accounts.

.. _auth_merge_users:

Merging duplicate accounts
..........................

If some people already have two accounts, the ``merge_users`` management
command moves everything one account owns (QC sessions, reviews, service
events, faults, comments, groups, permissions and so on) to the other. It then
deactivates the duplicate and renames it to ``<username>.merged-<id>`` (for
example ``JSmith.merged-42``), so that the directory username it held is free and
the person's next sign-in finds the kept account. The duplicate is kept, not
deleted, so nothing is lost if you pick the wrong pair, but the merge itself
can't be undone with a single command.

.. warning::

    **Back up your database first** (see :ref:`qatrack_backup`), and if you
    can, try the merge on a copy of your database before running it on your
    live site.

Start with a dry run, which shows what would happen and changes nothing. The
account to keep comes first, then the duplicate:

.. code-block:: console

    python manage.py merge_users jsmith JSmith --dry-run

It shows both accounts with their active, staff and superuser flags, how many
rows would move, the groups and permissions the kept account would gain, and
the name the duplicate would be renamed to:

.. code-block:: console

    Keep: jsmith (id 7, John Smith, jsmith@hospital.org; active: yes, staff: no, superuser: no)
    Duplicate: JSmith (id 42, no name, no email; active: yes, staff: no, superuser: no)
      qa.TestListInstance.created_by: 118 to move
      service_log.ServiceEvent.user_created_by: 6 to move
      auth.User_groups.user: 1 to move
      authtoken.Token.user: 1 not moved. API token not moved; issue a new one for KEEP if it needs one.
    jsmith would gain groups: Physicists
    jsmith would gain permissions: qa.can_review
    The duplicate would be renamed from JSmith to JSmith.merged-42, so its username is free for the kept account.
    Dry run: nothing was changed.

When it looks right, run it again without ``--dry-run``. It shows the same
summary and asks you to type ``yes`` before changing anything (``--no-input``
skips the question). If a username is awkward to type, give the two accounts'
ids with ``--ids`` instead.

Check the summary before you confirm:

* The kept account gains the duplicate's groups and permissions, so it can do
  everything either account could.
* The staff and superuser flags are not copied. If the duplicate is staff or
  superuser and the kept account is not, the command warns you; set the flags
  on the kept account by hand if that is what you want. The kept account's
  username, password, name, email and flags are never changed.
* The duplicate's API token is not moved, because whoever holds its key would
  then act as the kept account. It stays with the deactivated duplicate, where
  it no longer works; issue a new token for the kept account if it needs one.
* The kept account must be active. If it is not, the command refuses unless
  you add ``--allow-inactive-keep``.

Where both accounts already have the same thing, such as membership of the
same group or hours on the same service event, the kept account's one stays and
the duplicate keeps its own; the counts list these as "left with the
duplicate".

After the merge, the command reminds you of one more step: if the directory
gives this person a username that is not the kept account's username in some
letter case (``john.smith`` for ``jsmith``, say), rename the kept account to the
directory's username, or their next sign-in creates a new account.

You can also find and merge duplicates in the admin, without the command line.
This needs a **superuser** account, because the kept account gains the
duplicate's groups and permissions; staff who are not superusers don't see it.
In the admin, open **Users** and click **Find duplicate accounts**. It lists the
accounts whose usernames differ only in letter case, and the accounts that share
an email address, with their names, flags, last sign-in and date joined. Not
every match is a duplicate (two people can share a department email address), so
check each one. Next to each account, choose the account to merge it into (or
tick two users in the user list and choose the *Merge the two selected users*
action). The next page shows the same dry run as the command, with nothing
changed yet: both accounts, the rows that would move or stay with the duplicate,
what is not moved and why, the groups and permissions the kept account would
gain, the new name of the duplicate and the warning about staff and superuser
flags. Use *Keep the other account instead* if they are the wrong way round.
The merge only happens when you press the merge button, and it does exactly what
the command does. The same warning applies: **back up your database first**.
The admin refuses to merge into an inactive account (activate it first if it is
the right one to keep) and won't merge away the account you are signed in with.
Each merge is recorded in the kept account's history.

Mapping Active Directory Groups to QATrack+ Groups
--------------------------------------------------

You can have your users automatically added to one or more :ref:`QATrack+
groups <auth_groups>` based on their Active Directory Group memberships.  For
more information on configuring this see :ref:`Active Directory Group to
QATrack+ Groups Map <auth_ad_groups>`.


