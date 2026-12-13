"""Structural checks for the Markdown documentation sources."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

REPO_ROOT = Path(__file__).resolve().parents[1]
DOCS_ROOT = REPO_ROOT / "docs"
DOC_SOURCES = re.compile(r"\{doc\}`([^`]+)`")
MARKDOWN_LINKS = re.compile(r"!?\[[^\]]*\]\(\s*(?:<([^>]+)>|([^\s)]+))")
FENCE_START = re.compile(r"^\s*(`{3,}|~{3,})")
TOCTREE_BLOCKS = re.compile(r"```{toctree}\s*\n(.*?)\n```", re.DOTALL)
HEADINGS = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")


def _markdown_sources() -> list[Path]:
    """Return the README and Markdown pages that are part of the docs set."""
    return [REPO_ROOT / "README.md", *sorted(DOCS_ROOT.rglob("*.md"))]


def _without_fenced_code(text: str) -> str:
    """Remove fenced code blocks so examples are not treated as prose links."""
    lines: list[str] = []
    fence_character: str | None = None
    fence_length = 0

    for line in text.splitlines():
        match = FENCE_START.match(line)
        if fence_character is not None:
            if (
                match is not None
                and match.group(1)[0] == fence_character
                and len(match.group(1)) >= fence_length
            ):
                fence_character = None
            continue
        if match is not None:
            fence_character = match.group(1)[0]
            fence_length = len(match.group(1))
            continue
        lines.append(line)

    return "\n".join(lines)


def test_documentation_has_no_rst_sources_or_references() -> None:
    """Reject obsolete RST pages and references in user-facing Markdown."""
    assert not list(DOCS_ROOT.rglob("*.rst"))

    for source in _markdown_sources():
        text = _without_fenced_code(source.read_text(encoding="utf-8"))
        assert ".rst" not in text, (
            f"RST reference found in {source.relative_to(REPO_ROOT)}"
        )


def test_local_markdown_links_resolve() -> None:
    """Ensure every local inline Markdown link points to an existing target."""
    for source in _markdown_sources():
        text = _without_fenced_code(source.read_text(encoding="utf-8"))
        for match in MARKDOWN_LINKS.finditer(text):
            target = match.group(1) or match.group(2)
            if target is None:
                continue
            parsed = urlsplit(target)
            if parsed.scheme or parsed.netloc:
                continue

            local_target = unquote(parsed.path)
            target_path = (source.parent / local_target).resolve()
            assert target_path.exists(), (
                f"Broken Markdown link in {source.relative_to(REPO_ROOT)}: {target}"
            )


def test_myst_document_references_resolve() -> None:
    """Ensure each MyST ``{doc}`` reference names a Markdown page."""
    for source in _markdown_sources():
        text = _without_fenced_code(source.read_text(encoding="utf-8"))
        for match in DOC_SOURCES.finditer(text):
            target = unquote(match.group(1).split("#", 1)[0]).lstrip("/")
            target_path = DOCS_ROOT / target
            if target_path.suffix != ".md":
                target_path = target_path.with_suffix(".md")
            assert target_path.is_file(), (
                f"Broken MyST document reference in {source.relative_to(REPO_ROOT)}: "
                f"{match.group(1)}"
            )


def _toctree_targets() -> set[str]:
    """Return all document targets listed in the index MyST toctrees."""
    index_text = (DOCS_ROOT / "index.md").read_text(encoding="utf-8")
    targets: set[str] = set()
    for block in TOCTREE_BLOCKS.findall(index_text):
        for line in block.splitlines():
            target = line.strip()
            if target and not target.startswith(":"):
                targets.add(target.removesuffix(".md"))
    return targets


def _markdown_headings(lines: list[str]) -> list[tuple[int, int, str]]:
    """Return Markdown headings outside fenced code blocks."""
    headings: list[tuple[int, int, str]] = []
    fence_character: str | None = None
    fence_length = 0

    for index, line in enumerate(lines):
        match = FENCE_START.match(line)
        if fence_character is not None:
            if (
                match is not None
                and match.group(1)[0] == fence_character
                and len(match.group(1)) >= fence_length
            ):
                fence_character = None
            continue
        if match is not None:
            fence_character = match.group(1)[0]
            fence_length = len(match.group(1))
            continue
        match = HEADINGS.match(line)
        if match is not None:
            headings.append((len(match.group(1)), index, match.group(2)))

    return headings


def test_index_toctree_includes_every_markdown_page() -> None:
    """Require every documentation page, including the CLI reference, in a toctree."""
    index_path = DOCS_ROOT / "index.md"
    expected = {
        path.relative_to(DOCS_ROOT).with_suffix("").as_posix()
        for path in DOCS_ROOT.rglob("*.md")
        if path != index_path
    }
    targets = _toctree_targets()

    assert targets == expected
    assert all((DOCS_ROOT / f"{target}.md").is_file() for target in targets)


def test_handwritten_markdown_has_one_h1_and_no_empty_sections() -> None:
    """Check heading structure while ignoring headings inside fenced examples."""
    generated_reference = DOCS_ROOT / "cli-reference.md"
    for source in sorted(DOCS_ROOT.rglob("*.md")):
        if source == generated_reference:
            continue
        lines = source.read_text(encoding="utf-8").splitlines()
        headings = _markdown_headings(lines)
        assert sum(level == 1 for level, _, _ in headings) == 1, source.name

        for heading_index, (level, line_index, title) in enumerate(headings):
            end = len(lines)
            for next_level, next_line_index, _ in headings[heading_index + 1 :]:
                if next_level <= level:
                    end = next_line_index
                    break
            section_lines = lines[line_index + 1 : end]
            assert any(line.strip() for line in section_lines), (
                f"Empty section in {source.relative_to(DOCS_ROOT)}: {title}"
            )


def test_generated_cli_reference_is_current() -> None:
    """Verify the checked-in Click reference is current."""
    result = subprocess.run(
        [sys.executable, "docs/generate_cli_reference.py", "--check"],
        cwd=REPO_ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
