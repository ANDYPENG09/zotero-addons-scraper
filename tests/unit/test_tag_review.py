"""Unit tests for addon tag review."""

import sys
from pathlib import Path

import pytest

from zotero_scraper.tag_review import (
    AddonConfigEntry,
    AddonTagReviewer,
    TagSuggestion,
    _parse_json_object,
    main,
    render_summary,
)


def write_addon_file(path: Path, content: str) -> Path:
    """Write addon config content to a test file."""
    path.write_text(content, encoding="utf-8")
    return path


def test_addon_config_entry_loads_empty_file(temp_dir):
    """Empty addon entries should load as an empty config object."""
    path = write_addon_file(temp_dir / "owner@repo", "")

    entry = AddonConfigEntry.load(path)

    assert entry.repo == "owner/repo"
    assert entry.tags == []


def test_review_allows_missing_tags(temp_dir):
    """Empty addon files should pass when tags are omitted."""
    path = write_addon_file(temp_dir / "owner@repo", "")
    reviewer = AddonTagReviewer()

    result = reviewer.review_file(path)

    assert result.status == "ok"
    assert result.current_tags == []


def test_review_rejects_unknown_tags(temp_dir):
    """Unknown taxonomy values should fail validation."""
    path = write_addon_file(temp_dir / "owner@repo", '{"tags": ["unknown"]}\n')
    reviewer = AddonTagReviewer()

    result = reviewer.review_file(path)

    assert result.status == "failed"
    assert "Unknown tags" in result.messages[0]


def test_review_accepts_any_tag_order(temp_dir):
    """Tag order should not affect validation."""
    path = write_addon_file(
        temp_dir / "owner@repo",
        '{"tags": ["reader", "ai"]}\n',
    )
    reviewer = AddonTagReviewer()

    result = reviewer.review_file(path)

    assert result.status == "ok"
    assert result.current_tags == ["reader", "ai"]


def test_review_accepts_valid_tags(temp_dir):
    """A valid addon config should pass validation."""
    path = write_addon_file(
        temp_dir / "owner@repo",
        '{"tags": ["ai", "notes"], "recommended": true}\n',
    )
    reviewer = AddonTagReviewer()

    result = reviewer.review_file(path)

    assert result.status == "ok"
    assert result.current_tags == ["ai", "notes"]


def test_review_rejects_too_many_tags(temp_dir):
    """Addon entries should use at most two tags."""
    path = write_addon_file(
        temp_dir / "owner@repo",
        '{"tags": ["ai", "notes", "utility"]}\n',
    )
    reviewer = AddonTagReviewer()

    result = reviewer.review_file(path)

    assert result.status == "failed"
    assert "At most 2 tags" in result.messages[0]


def test_parse_json_object_allows_fenced_model_output():
    """Model JSON output may be wrapped in a markdown fence."""
    parsed = _parse_json_object(
        '```json\n{"tags": ["ai"], "confidence": "high", "reason": "LLM"}\n```'
    )

    assert parsed["tags"] == ["ai"]


@pytest.mark.parametrize("name", ["owner@..", "@repo", "owner@", "a@b@c", "a@b?x"])
def test_invalid_filename_rejected(name):
    assert not AddonTagReviewer().review_text(Path(name), "").ok


def test_non_string_tags_fail_cli_and_write_summary(tmp_path, monkeypatch):
    path = write_addon_file(tmp_path / "owner@repo", '{"tags":[{"notes":1}]}')
    summary = tmp_path / "summary.md"
    monkeypatch.setattr(sys, "argv", [
        "tag_review", "--files", str(path), "--summary-file", str(summary),
    ])
    assert main() == 1
    text = summary.read_text()
    assert "All tags must be strings" in text and "failed" in text


def test_review_summary_escapes_untrusted_values_and_keeps_rows_together():
    reviewer = AddonTagReviewer()
    invalid = reviewer.review_text(Path("a@b"), '{"tags":["x|y\\n@name"]}')
    valid = reviewer.review_text(Path("c@d"), '{"tags":["reader"]}')
    suggestion = TagSuggestion(
        valid.path, valid.repo, ["reader"], "high", "[link](ignored)\r\n<b>@name"
    )
    text = render_summary([invalid, valid], [suggestion])
    assert "@name" not in text and "<b>" not in text and "[link]" not in text
    assert "x\\|y" in text
    assert text.index("| `c@d` | ok") < text.index("Unknown tags")


def test_pr_invalid_file_skips_readme_and_model(tmp_path, monkeypatch, requests_mock):
    files = "https://api.github.com/repos/example/catalog/pulls/1/files"
    raw = "https://fixtures.invalid/changed"
    requests_mock.get(files, [
        {"json": [
            {"filename": "addons/owner@unavailable", "status": "added"},
            {"filename": "addons/owner@repo", "status": "added", "raw_url": raw},
        ]},
        {"json": []},
    ])
    requests_mock.get(raw, text='{"tags":[1]}')
    monkeypatch.setattr(sys, "argv", [
        "tag_review", "--pr-number", "1", "--repository", "example/catalog",
        "--github-token", "fixture", "--github-api-url", "https://api.github.com",
        "--ai-review", "--model-base-url", "https://model.invalid",
        "--model-api-key", "fixture", "--model-name", "fixture",
        "--summary-file", str(tmp_path / "summary.md"),
    ])
    assert main() == 1
    assert "Could not read addon config" in (tmp_path / "summary.md").read_text()
    assert len(requests_mock.request_history) == 3
    assert requests_mock.last_request.url == raw
    assert "Authorization" not in requests_mock.last_request.headers
