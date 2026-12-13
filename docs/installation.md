# Installation

## Requirements

- Python 3.10 or higher
- pip or uv package manager
- `syncengine >=0.4.0,<0.5` (installed automatically as a dependency)

## From Source

Clone the repository and install:

```bash
git clone https://github.com/nixwerk/pydrime.git
cd pydrime

# Using pip
python -m pip install -e .

# Or using uv (recommended)
uv pip install -e .
```

## With Development Dependencies

To install with development dependencies (for testing and linting):

```bash
uv pip install -e '.[dev]'
```

## Documentation Dependencies

Install the documentation toolchain from a source checkout:

```bash
python -m pip install -e '.[docs]'
```

For contributors using uv:

```bash
uv pip install -e '.[docs]'
```

Build the documentation with warnings treated as errors:

```bash
python docs/make.py html
```

For a combined contributor environment:

```bash
uv pip install -e '.[dev,docs]'
```

## Verify Installation

Check that pydrime is installed correctly:

```bash
pydrime --version
pydrime --help
```

## Configuration

Before using pydrime, configure your Drime Cloud API key. See {doc}`quickstart` for
configuration instructions.
