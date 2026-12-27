"""Addon tag taxonomy shared by docs, validation, and AI review."""

import re
from pathlib import Path
from typing import Final

ADDON_TAGS: Final[dict[str, str]] = {
    "ai": "AI-powered features such as summarization, chat, or translation via LLMs.",
    "metadata": (
        "Metadata retrieval, citation counts, impact factor, formatting, "
        "or library enrichment."
    ),
    "reader": "PDF reading experience, annotation, and highlighting workflows.",
    "notes": "Note-taking, markdown export, and knowledge management workflows.",
    "attachment": "File management, attachment organization, OCR, and exports.",
    "interface": "UI enhancements, themes, columns, and layout customizations.",
    "integration": "Integration with external services such as Notion or Obsidian.",
    "utility": "General Zotero tools such as automation and plugin management.",
}

VALID_ADDON_TAGS: Final[tuple[str, ...]] = tuple(ADDON_TAGS.keys())
MAX_ADDON_TAGS: Final[int] = 2


def valid_repo(repo: str) -> bool:
    """Validate the two path components used for GitHub API requests."""
    return (
        re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", repo) is not None
        and repo.split("/")[1] not in {".", ".."}
    )


def repo_from_filename(filename: str) -> str:
    """Accept a single owner@repo pair before building paths or API URLs."""
    repo = filename.replace("@", "/", 1)
    if "@" not in filename or not valid_repo(repo):
        raise ValueError("Expected an owner@repo filename")
    return repo


def input_repos(directory: Path) -> list[str]:
    """Use the same file selection in cache building and catalog generation."""
    repos = []
    for path in directory.iterdir():
        if "@" not in path.name:
            continue
        if path.is_symlink() or not path.is_file():
            raise ValueError("Addon config must be a regular file")
        repos.append(repo_from_filename(path.name))
    return sorted(repos)


def normalize_tags(tags: list[str]) -> list[str]:
    """Return tags in canonical taxonomy order without duplicates."""
    tag_set = set(tags)
    return [tag for tag in VALID_ADDON_TAGS if tag in tag_set]


def format_tag_catalog() -> str:
    """Render the tag taxonomy as prompt-friendly text."""
    return "\n".join(
        f"- {tag}: {description}" for tag, description in ADDON_TAGS.items()
    )
