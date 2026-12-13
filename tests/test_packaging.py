"""Wheel packaging smoke tests."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import venv
import zipfile
from pathlib import Path

import pytest


def test_built_wheel_contains_and_runs_cli(tmp_path: Path) -> None:
    """Build a wheel and verify the installed CLI package and entry point."""
    uv = shutil.which("uv")
    if uv is None:
        pytest.skip("uv is required to install the wheel into a temporary environment")

    project_root = Path(__file__).resolve().parents[1]
    source_root = tmp_path / "source"
    source_root.mkdir()
    for filename in ("pyproject.toml", "README.md", "LICENSE"):
        shutil.copy2(project_root / filename, source_root / filename)
    shutil.copytree(
        project_root / "pydrime",
        source_root / "pydrime",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )

    wheel_dir = tmp_path / "dist"
    environment = os.environ.copy()
    environment["SETUPTOOLS_SCM_PRETEND_VERSION_FOR_PYDRIME"] = "0.0.0"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "build",
            "--wheel",
            "--outdir",
            str(wheel_dir),
        ],
        cwd=source_root,
        env=environment,
        check=True,
    )
    wheel_path = next(wheel_dir.glob("*.whl"))

    with zipfile.ZipFile(wheel_path) as wheel:
        entries = set(wheel.namelist())
        assert "pydrime/cli/__init__.py" in entries
        assert "pydrime/cli/upload_command.py" in entries
        entry_points_file = next(
            name for name in entries if name.endswith(".dist-info/entry_points.txt")
        )
        assert "pydrime = pydrime.cli:main" in wheel.read(entry_points_file).decode()

    environment_root = tmp_path / "venv"
    venv.EnvBuilder(system_site_packages=False).create(environment_root)
    scripts_dir = environment_root / ("Scripts" if os.name == "nt" else "bin")
    python = scripts_dir / ("python.exe" if os.name == "nt" else "python")
    subprocess.run(
        [uv, "pip", "install", "--python", str(python), str(wheel_path)],
        check=True,
    )

    import_result = subprocess.run(
        [
            str(python),
            "-c",
            "import pydrime; import pydrime.cli; print(pydrime.__file__)",
        ],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    )
    assert str(environment_root) in import_result.stdout

    cli = scripts_dir / ("pydrime.exe" if os.name == "nt" else "pydrime")
    cli_result = subprocess.run(
        [str(cli), "--version"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    )
    assert "version" in cli_result.stdout.lower()


def test_python_and_syncengine_requirements_match_supported_runtime() -> None:
    project_root = Path(__file__).resolve().parents[1]
    project_metadata = (project_root / "pyproject.toml").read_text(encoding="utf-8")

    assert 'requires-python = ">=3.10"' in project_metadata
    assert '"syncengine>=0.4.0,<0.5"' in project_metadata
    assert '"build>=1.2.0"' in project_metadata
    assert "Programming Language :: Python :: 3.9" not in project_metadata
