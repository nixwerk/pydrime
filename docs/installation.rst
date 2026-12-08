Installation
============

Requirements
------------
* Python 3.10 or higher
* pip or uv package manager
* syncengine ``>=0.4.0,<0.5`` (installed automatically as a dependency)

From Source
-----------

Clone the repository and install:

.. code-block:: bash

   git clone https://github.com/nixwerk/pydrime.git
   cd pydrime

   # Using pip
   pip install -e .

   # Or using uv (recommended)
   uv pip install -e .

With Development Dependencies
-----------------------------

To install with development dependencies (for testing and linting):

.. code-block:: bash

   uv pip install -e ".[dev]"

Verify Installation
-------------------

Check that pydrime is installed correctly:

.. code-block:: bash

   pydrime --version
   pydrime --help

Configuration
-------------

Before using pydrime, you need to configure your Drime Cloud API key. See :doc:`quickstart` for configuration instructions.
