Quick Start
===========

This guide will help you get started with PyDrime quickly.

Initial Setup
-------------

Configure your API key
~~~~~~~~~~~~~~~~~~~~~~

The easiest way to set up PyDrime is using the ``init`` command:

.. code-block:: bash

   pydrime init

This will:

1. Prompt you for your Drime Cloud API key
2. Validate the key with Drime Cloud
3. Store it securely in ``~/.config/pydrime/config``
4. Set appropriate file permissions (owner read/write only)

Alternative Configuration Methods
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

**Environment Variable:**

.. code-block:: bash

   export DRIME_API_KEY="your_api_key_here"

**Configuration File:**

Create or edit ``~/.config/pydrime/config``:

.. code-block:: text

   DRIME_API_KEY=your_api_key_here

**Command-line Argument:**

.. code-block:: bash

   pydrime --api-key "your_api_key_here" upload myfile.txt

Configuration Priority
~~~~~~~~~~~~~~~~~~~~~~

The tool checks for API keys in the following order (highest to lowest priority):

1. Command-line ``--api-key`` argument
2. ``DRIME_API_KEY`` environment variable
3. ``~/.config/pydrime/config`` file
4. Local ``.env`` file

Basic Usage
-----------

Check Status
~~~~~~~~~~~~

Verify your API key and connection:

.. code-block:: bash

   pydrime status

Upload a File
~~~~~~~~~~~~~

.. code-block:: bash

   pydrime upload /path/to/file.txt

Upload to a specific workspace:

.. code-block:: bash

   pydrime upload /path/to/file.txt --workspace 123

Upload a Directory
~~~~~~~~~~~~~~~~~~

.. code-block:: bash

   pydrime upload /path/to/directory

Specify a remote path:

.. code-block:: bash

   pydrime upload /path/to/file.txt --remote-path "folder/file.txt"

Advanced Upload Options
~~~~~~~~~~~~~~~~~~~~~~~

**Progress Tracking**

By default, uploads show an interactive progress bar with file-level details. For CI/CD environments or log files, use simple text progress:

.. code-block:: bash

   # CI/CD friendly progress (line-by-line updates)
   pydrime upload /path/to/directory --simple-progress

   # Silent mode (no progress output)
   pydrime upload /path/to/directory --no-progress

**Parallel Uploads**

Speed up directory uploads by uploading multiple files in parallel:

.. code-block:: bash

   # Upload with 10 parallel workers (default is 5, max is 20)
   pydrime upload /path/to/directory -j 10

   # Maximum parallelism
   pydrime upload /path/to/directory -j 20

**Duplicate Handling**

Control what happens when a file with the same name already exists:

.. code-block:: bash

   # Skip existing files (fastest for incremental uploads)
   pydrime upload /path/to/directory --on-duplicate skip

   # Rename new files as "file (1).txt", "file (2).txt", etc.
   pydrime upload /path/to/file.txt --on-duplicate rename

   # Replace existing files (old versions moved to trash)
   pydrime upload /path/to/file.txt --on-duplicate replace

   # Ask interactively for each duplicate
   pydrime upload /path/to/directory --on-duplicate ask

**Combining Options**

.. code-block:: bash

   # Fast incremental backup: parallel + skip duplicates + simple progress
   pydrime upload ./backup -j 10 --on-duplicate skip --simple-progress

   # CI/CD deployment: replace old files with silent mode
   pydrime upload ./dist --on-duplicate replace --no-progress

List Files
~~~~~~~~~~

List files in root:

.. code-block:: bash

   pydrime ls

List files in a specific folder by ID:

.. code-block:: bash

   pydrime ls 12345

List files in a specific folder by name:

.. code-block:: bash

   pydrime ls Documents

Search for files:

.. code-block:: bash

   pydrime ls --query "report"

Download Files
~~~~~~~~~~~~~~

Download a file by name:

.. code-block:: bash

   pydrime download test.txt

Download a file by hash:

.. code-block:: bash

   pydrime download abc123hash

Download a file by ID:

.. code-block:: bash

   pydrime download 480424796

Download a folder (automatically includes all contents):

.. code-block:: bash

   pydrime download my_folder

Download to a specific location:

.. code-block:: bash

   pydrime download my_folder --output /path/to/save

Download multiple files:

.. code-block:: bash

   pydrime download file1.txt file2.txt folder1

Skip existing files (useful for incremental downloads):

.. code-block:: bash

   pydrime download my_folder --on-duplicate skip

Rename duplicates to keep both versions:

.. code-block:: bash

   pydrime download test.txt --on-duplicate rename

Overwrite existing files (default):

.. code-block:: bash

   pydrime download test.txt --on-duplicate overwrite

Create Directory
~~~~~~~~~~~~~~~~

.. code-block:: bash

   pydrime mkdir "My Folder"

Create in a specific parent folder:

.. code-block:: bash

   pydrime mkdir "Subfolder" --parent-id 12345

Navigate Directories
~~~~~~~~~~~~~~~~~~~~

Change to a directory:

.. code-block:: bash

   # By ID
   pydrime cd 12345

   # By name
   pydrime cd "My Folder"

   # Go to parent
   pydrime cd ..

   # Go to root
   pydrime cd

Show current directory:

.. code-block:: bash

   pydrime pwd

Rename Files
~~~~~~~~~~~~

.. code-block:: bash

   # Rename by ID
   pydrime rename 12345 "New Name.txt"

   # Rename by name
   pydrime rename "oldname.txt" "newname.txt"

Delete Files
~~~~~~~~~~~~

.. code-block:: bash

   # Delete by ID
   pydrime rm 12345

   # Delete by name
   pydrime rm test.txt

   # Delete folder by name
   pydrime rm my_folder

Share Files
~~~~~~~~~~~

Create a shareable link:

.. code-block:: bash

   # Share by ID
   pydrime share 12345

   # Share by name
   pydrime share test.txt

With password protection:

.. code-block:: bash

   pydrime share 12345 --password "mypassword"

With expiration:

.. code-block:: bash

   pydrime share 12345 --expires "2025-12-31T23:59:59.000000Z"

Validate Uploads
~~~~~~~~~~~~~~~~

After uploading files, verify they exist in Drime Cloud with correct sizes:

.. code-block:: bash

   # Validate a single file
   pydrime validate test.txt

   # Validate a folder
   pydrime validate my_folder

   # Validate multiple paths
   pydrime validate file1.txt folder1 file2.txt

   # Use in scripts (check exit code)
   pydrime validate uploaded_files && echo "All files validated successfully"

The validate command is particularly useful for:

* Verifying uploads completed successfully
* CI/CD pipelines to ensure data integrity
* Checking backups match local files

Sync Files
~~~~~~~~~~

Synchronize local directory with Drime Cloud:

.. code-block:: bash

   # Default two-way sync
   pydrime sync ./my_folder

   # Sync with specific remote path
   pydrime sync ./docs -r remote_docs

   # Using sync modes explicitly
   pydrime sync /home/user/docs:twoWay:/Documents
   pydrime sync ./backup:sourceBackup:/Backup

Canonical syncengine modes:
~~~~~~~~~~~~~~~~~~~~~~~~~~~

* ``twoWay`` - Mirror changes in both directions
* ``sourceToDestination`` - Apply local changes to Drime only
* ``sourceBackup`` - Upload local changes without deleting remote entries
* ``destinationToSource`` - Apply Drime changes locally only
* ``destinationBackup`` - Download remote changes without deleting local entries

Pydrime also accepts these legacy aliases: ``tw`` for ``twoWay``; ``std`` and
``localToCloud`` for ``sourceToDestination``; ``sb`` and ``localBackup`` for
``sourceBackup``; ``dts`` and ``cloudToLocal`` for ``destinationToSource``; and
``db`` and ``cloudBackup`` for ``destinationBackup``. Use canonical names in new
sync configurations.

Preview sync changes without syncing:

.. code-block:: bash

   pydrime sync ./data --dry-run

Find Duplicates
~~~~~~~~~~~~~~~

Find and optionally delete duplicate files:

.. code-block:: bash

   # Show duplicates (dry run)
   pydrime file duplicates

   # Find in specific folder
   pydrime file duplicates --folder "My Documents" --recursive

   # Actually delete duplicates
   pydrime --yes file duplicates --delete

Deletion prompts by default. In non-interactive or ``--quiet`` use, provide global
``--yes``. With ``--json``, deletion without ``--yes`` returns ``interaction_required``
and does not delete files.

Storage Usage
~~~~~~~~~~~~~

Check storage for the configured workspace, or select one explicitly:

.. code-block:: bash

   pydrime usage
   pydrime usage --workspace 123

Drime reports used and remaining space. PyDrime calculates total capacity as
``used + available`` and shows the percentage used.

Workspace Management
~~~~~~~~~~~~~~~~~~~~

Show the configured workspace, list workspaces, and select a workspace by ID or name:

.. code-block:: bash

   pydrime workspace
   pydrime workspace list
   pydrime workspace use Research
   pydrime workspace show Research
   pydrime workspace create "Research"
   pydrime workspace rename Research "Research Team"
   pydrime workspace avatar Research ./avatar.png
   pydrime workspace stats Research
   pydrime workspace roles
   pydrime workspace delete Research

Names match case-insensitively. Use an ID when names are ambiguous. ``0`` and
``personal`` select personal storage for ``use``, ``show``, and ``stats``. Switching
workspaces resets the current folder to root. Deleting the active team workspace returns
the CLI to personal storage and root. Personal storage cannot be renamed, deleted, or
assigned an avatar. Deletion requires confirmation, and non-interactive use requires
``--yes``.

Drime User and Integrity Operations
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: bash

   pydrime whoami
   pydrime notifications --per-page 20 --page 1
   pydrime update-entry 123 --name "report.pdf" --description "Quarterly report"
   pydrime folder available-name "report.pdf" --parent 456 --workspace 123
   pydrime file duplicates
   pydrime file verify-integrity 123 --file ./report.pdf
   pydrime file extract 321 --parent 0 --password

The archive password option prompts using hidden input. Do not pass archive
passwords as command-line values. Destructive file and workspace commands prompt
for confirmation by default; pass ``--yes`` for non-interactive use. In JSON mode,
duplicate deletion without ``--yes`` returns ``interaction_required`` without deleting
files. ``--json`` is rejected for ``vault lock`` and ``vault unlock`` (stdout is a
shell protocol) and the long-running ``server restic``, ``server s3``, and
``server webdav`` commands.

Server Features
~~~~~~~~~~~~~~~

WebDAV and REST server functionality has been moved to separate packages:

* **pywebdavserver** - Mount Drime Cloud as a network drive
* **pyrestserver** - Use Drime Cloud as a restic backup destination

Install them separately if needed:

.. code-block:: bash

   pip install pywebdavserver
   pip install pyrestserver

See their respective documentation for usage instructions.

Python API Usage
----------------

Basic Example
~~~~~~~~~~~~~

.. code-block:: python

   from pydrime import DrimeClient
   from pathlib import Path

   # Initialize client
   client = DrimeClient(api_key="your_api_key_here")

   # Upload a file
   result = client.upload_file(Path("myfile.txt"))
   print(f"Uploaded: {result}")

   # List files
   files = client.list_files()
   for file in files.get("data", []):
       print(f"{file['name']} - {file['type']}")

   # Download a file
   saved_path = client.download_file("abc123hash")
   print(f"Downloaded to: {saved_path}")

Error Handling
~~~~~~~~~~~~~~

.. code-block:: python

   from pydrime import DrimeClient, DrimeAPIError, DrimeAuthenticationError

   try:
       client = DrimeClient(api_key="your_api_key_here")
       result = client.upload_file(Path("myfile.txt"))
   except DrimeAuthenticationError:
       print("Invalid API key!")
   except DrimeAPIError as e:
       print(f"API error: {e}")

Next Steps
----------

* See :doc:`cli` for complete CLI reference
* See :doc:`api` for Python API documentation
* See :doc:`exceptions` for error handling
