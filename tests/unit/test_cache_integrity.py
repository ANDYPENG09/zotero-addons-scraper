"""Offline regression tests for cache and downloader failure paths."""

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from zotero_scraper.cache.release_cache import CachedRelease, ReleaseCache, RepoCache
from zotero_scraper.clients.downloader import XPIDownloader
from zotero_scraper.clients.github import GitHubClient, ReleaseAsset
from zotero_scraper.config.settings import CacheConfig, GitHubConfig, ScraperConfig
from zotero_scraper.models.addon import AddonRelease
from zotero_scraper.models.xpi import XpiDetail
from zotero_scraper.services.cache_builder import ReleaseCacheBuilder
from zotero_scraper.services.scraper import AddonScraper
from zotero_scraper.utils.files import save_json


def cached(tag="v1", version="1", low="6.0", high="7.*"):
    return CachedRelease(
        tag=tag,
        published_at="2024-01-01T00:00:00Z",
        xpi_asset_id=1,
        xpi_name="test.xpi",
        xpi_download_url="https://example.invalid/file.xpi",
        addon_id="fixture",
        addon_version=version,
        min_zotero_version=low,
        max_zotero_version=high,
    )


def test_compatible_selection_respects_limits_and_excludes_broken_ranges():
    cache = RepoCache(
        checked_releases=[
            cached("new", "11.0", "7.0", "8.*"),
            cached("old", "2.0"),
            cached("bad", "12.0", "7.5", "7.1"),
            cached("future", "13.0", "7.8", "8.*"),
        ]
    )
    assert cache.get_best_release_for_zotero("6").tag == "old"
    assert cache.get_best_release_for_zotero("7").tag == "new"
    assert cache.get_best_release_for_zotero("8").tag == "future"
    assert cache.get_best_release_for_zotero("9") is None
    assert cached(high="7.0").is_compatible_with("7")


def test_max_wildcard_is_not_narrowed_by_second_manifest():
    detail = XpiDetail()
    detail.append_info({"id": "fixture", "min_version": "7.0", "max_version": "7.*"})
    detail.append_info({"id": "fixture", "min_version": "6.0", "max_version": "7.1"})
    assert (detail.min_version, detail.max_version) == ("6.0", "7.*")


def test_atomic_json_and_cache_retry(tmp_path, monkeypatch):
    repo = "owner/addon.json"
    cache = ReleaseCache(tmp_path)
    cache.add_release(repo, cached())
    cache.save()
    assert cache.get_repos() == [repo]
    path = tmp_path / "owner#addon.json.json"
    original = path.read_bytes()
    with pytest.raises(TypeError):
        save_json(path, [1, object()])
    assert path.read_bytes() == original

    cache.add_release(repo, cached("v2", "2"))
    with monkeypatch.context() as context:

        def fail(*args):
            raise OSError("simulated disk error")

        context.setattr(Path, "replace", fail)
        with pytest.raises(OSError):
            cache.save()
    assert path.read_bytes() == original
    assert list(tmp_path.iterdir()) == [path]
    cache.save()
    assert len(json.loads(path.read_text())["checked_releases"]) == 2


def test_interrupted_refresh_keeps_complete_files(tmp_path, monkeypatch):
    downloader = XPIDownloader(CacheConfig(tmp_path / "cache", tmp_path / "runtime"))
    for folder in (downloader.runtime_dir, downloader.cache_dir):
        (folder / "test.xpi").write_bytes(b"previous")

    def broken_stream(chunk_size):
        yield b"incomplete"
        raise OSError("connection lost")

    response = MagicMock()
    response.__enter__.return_value = response
    response.iter_content.side_effect = broken_stream
    monkeypatch.setattr(downloader, "get", lambda *a, **kw: response)
    url = "https://fixtures.invalid/test.xpi"
    assert downloader.download(url, "test.xpi", force_download=True) is None
    response.__exit__.assert_called_once()
    for folder in (downloader.runtime_dir, downloader.cache_dir):
        assert (folder / "test.xpi").read_bytes() == b"previous"
        assert len(list(folder.iterdir())) == 1
    for filename in ("../outside", r"..\outside", "/absolute"):
        with pytest.raises(ValueError):
            downloader.download(url, filename)


def test_failed_download_is_retried_without_inflating_parse_count(
    tmp_path, requests_mock
):
    config = ScraperConfig(cache=CacheConfig(tmp_path / "cache", tmp_path / "runtime"))
    cache = ReleaseCache(tmp_path / "releases")
    builder = ReleaseCacheBuilder(config, cache)
    asset = "https://fixtures.invalid/unavailable.xpi"
    requests_mock.get(
        "https://api.github.com/repos/owner/repo/releases",
        json=[
            {
                "tag_name": "newest",
                "assets": [
                    {"id": 1, "name": "addon.xpi", "browser_download_url": asset},
                ],
            },
            {"tag_name": "older", "assets": []},
        ],
    )
    download = requests_mock.get(asset, status_code=503)
    for _ in range(2):
        stats = builder.build_cache(["owner/repo"], max_releases_per_repo=1)
        assert stats["new_releases_parsed"] == 0
        [entry] = cache.get_repo_cache("owner/repo").checked_releases
        assert entry.tag == "newest" and entry.parse_error == "Download failed"
    assert download.call_count == 4


def test_legacy_scraper_only_accepts_compatible_update(
    tmp_path, requests_mock, monkeypatch
):
    config = ScraperConfig(cache=CacheConfig(tmp_path / "cache", tmp_path / "runtime"))
    service = AddonScraper(config)
    asset = ReleaseAsset(1, "Test.XPI", "https://fixtures.invalid/file", "", "")
    assert service._find_xpi_asset([asset]) is asset
    details = XpiDetail(
        id="demo", version="1", update_url="https://fixtures.invalid/url"
    )
    release = AddonRelease(targetZoteroVersion="7", tagName="v1")
    requests_mock.get(
        details.update_url,
        json={
            "addons": {
                "demo": {
                    "updates": [
                        {"version": "3", "update_link": "https://fixtures.invalid/3"},
                        {"version": "2", "update_link": "https://fixtures.invalid/2"},
                    ]
                }
            }
        },
    )
    monkeypatch.setattr(service.downloader, "download", lambda link, filename: link)

    def parse(link, priority):
        assert priority == ["json"]
        version = link[-1]
        return XpiDetail(
            id="demo", version=version, min_version="8" if version == "3" else "7"
        )

    monkeypatch.setattr(service.xpi_parser, "parse", parse)
    assert service._check_for_updates(release, details, ["json"])
    assert release.xpiVersion == "2"
    assert release.xpiDownloadUrl.github.endswith("/2")


def test_issue_deduplication_uses_valid_timestamp_and_accepts_null_body(requests_mock):
    client = GitHubClient(GitHubConfig())
    requests_mock.get(
        "https://api.github.com/repos/owner/repo/issues",
        json=[{"body": None}, {"body": "previous\n----sample"}],
    )
    assert client._issue_exists("owner", "repo", "sample")
    assert requests_mock.last_request.qs["since"][0].endswith("+00:00")
