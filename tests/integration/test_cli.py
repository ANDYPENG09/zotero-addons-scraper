"""Run the same main.py as CI against synthetic GitHub, update and XPI data."""

import io
import json
import runpy
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest

from zotero_scraper.cache.release_cache import ReleaseCache
from zotero_scraper.clients.github import GitHubClient
from zotero_scraper.config.settings import GitHubConfig
from zotero_scraper.models.addon import AddonInfo
from zotero_scraper.services.publisher import PublisherService

ENTRY = Path(__file__).resolve().parents[2] / "main.py"
API = "https://api.github.com"
RELEASES = f"{API}/repos/owner/repo/releases"
ASSET = "https://fixtures.invalid/addon.xpi"
UPDATE = "https://fixtures.invalid/updates.json"


def xpi(version="1", addon_id="demo", **settings):
    data = io.BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr(
            "manifest.json",
            json.dumps(
                {
                    "name": "Example",
                    "version": version,
                    "applications": {"zotero": {"id": addon_id, **settings}},
                }
            ),
        )
    return data.getvalue()


def release(asset_id=1, url=ASSET, tag="v1"):
    return {
        "tag_name": tag,
        "published_at": "2024-01-01T00:00:00Z",
        "assets": [
            {
                "id": 90,
                "name": "sources.zip",
                "content_type": "application/x-zip-compressed",
                "browser_download_url": "https://fixtures.invalid/sources.zip",
            },
            {
                "id": asset_id,
                "name": "addon.XPI",
                "content_type": "application/octet-stream",
                "browser_download_url": url,
            },
        ],
    }


@pytest.fixture
def cli(monkeypatch, tmp_path, requests_mock):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NETRC", str(tmp_path / "no-netrc"))
    configs = tmp_path / "addons"
    configs.mkdir()
    (configs / "owner@repo").write_text('{"tags":["notes"],"recommended":true}')

    def run(*args):
        monkeypatch.setattr(sys, "argv", [str(ENTRY), *args])
        with pytest.raises(SystemExit) as result:
            runpy.run_path(str(ENTRY), run_name="__main__")
        return result.value.code

    return run


@pytest.mark.parametrize("options", [(), ("--parallel", "--max-workers", "2")])
def test_build_reuse_and_one_sided_bounds(cli, requests_mock, options):
    requests_mock.get(
        RELEASES, json=[release(), dict(release(tag="draft"), draft=True)]
    )
    asset = requests_mock.get(ASSET, content=xpi(strict_min_version="8.0"))
    requests_mock.get(f"{API}/users/owner", json={"name": "Test"})
    requests_mock.get(f"{API}/repos/owner/repo", json={"stargazers_count": 0})

    assert cli("--build-cache-only", *options) == 0
    assert not Path("addon_infos.json").exists()
    assert cli("--create_release", "False", *options) == 0
    assert asset.call_count == 1
    assert [
        r.url for r in requests_mock.request_history if r.url.endswith(".zip")
    ] == []
    cache = ReleaseCache(Path("release_cache")).get_repo_cache("owner/repo")
    assert cache.get_checked_tags() == {"v1"}
    assert cache.last_checked
    output = Path("addon_infos.json")
    [info] = json.loads(output.read_text())
    assert info["tags"] == ["notes"] and info["recommended"]
    assert info["stars"] == info["star"] == 0
    assert info["author"]["name"] == "Test"
    assert [r["targetZoteroVersion"] for r in info["releases"]] == [
        "11",
        "10",
        "9",
        "8",
    ]
    assert [r.zotero_check_version for r in AddonInfo.from_dict(info).releases] == [
        "11.*",
        "10.*",
        "9.*",
        "8.*",
    ]
    assert all(r["xpiDownloadUrl"]["github"] == ASSET for r in info["releases"])
    assert cli("--skip-build-cache", "--create_release", "False") == 0
    assert json.loads(output.read_text()) == [info]


def test_late_asset_replacement_and_transient_failure(cli, requests_mock):
    replacement = "https://fixtures.invalid/replacement.xpi"
    requests_mock.get(
        RELEASES,
        [
            {"json": [dict(release(), assets=[])]},
            {"json": [release()]},
            {"json": [release(2, replacement)]},
        ],
    )
    requests_mock.get(ASSET, content=xpi())
    requests_mock.get(
        replacement,
        [
            {"status_code": 503},
            {"status_code": 503},
            {"content": xpi("2")},
        ],
    )
    for expected in (None, "1", "1", "2"):
        assert cli("--build-cache-only") == 0
        cache = ReleaseCache(Path("release_cache")).get_repo_cache("owner/repo")
        [cached] = cache.checked_releases
        assert cached.addon_version == expected
    assert cached.xpi_asset_id == 2


def test_updates_choose_newest_verified_identity_and_version(cli, requests_mock):
    requests_mock.get(RELEASES, json=[release()])
    requests_mock.get(ASSET, content=xpi(update_url=UPDATE))
    candidates = [
        {"version": str(v), "update_link": f"https://fixtures.invalid/{v}.xpi"}
        for v in [2, 4, 3, 5]
    ]
    requests_mock.get(UPDATE, json={"addons": {"demo": {"updates": candidates}}})
    requests_mock.get(candidates[3]["update_link"], content=xpi("5", "different-addon"))
    requests_mock.get(candidates[1]["update_link"], content=xpi("1"))
    requests_mock.get(candidates[2]["update_link"], content=xpi("3"))
    assert cli("--build-cache-only") == 0
    cache = ReleaseCache(Path("release_cache")).get_repo_cache("owner/repo")
    [entry] = cache.checked_releases
    assert entry.addon_id == "demo"
    assert entry.addon_version == "3"
    assert entry.xpi_download_url == candidates[2]["update_link"]
    assert not any(r.url.endswith("/2.xpi") for r in requests_mock.request_history)


def test_reject_invalid_modes_and_paths_before_network(cli, requests_mock):
    assert cli("--skip-build-cache", "--build-cache-only") == 2
    assert cli("--build-cache-only", "--parallel", "--max-workers", "0") == 1
    assert cli("-i", "missing", "--create_release", "False") == 1
    assert cli("--skip-build-cache", "--create_release", "False") == 1
    assert cli("--github_repository", "invalid") == 1
    Path("addons/owner@repo@other").touch()
    assert cli("--build-cache-only") == 1
    assert not requests_mock.called


def test_empty_catalog_cannot_overwrite_or_publish(cli, requests_mock):
    Path("release_cache").mkdir()
    output = Path("addon_infos.json")
    output.write_text("previous")
    assert cli("--skip-build-cache", "--github_repository", "sample/catalog") == 1
    assert output.read_text() == "previous"
    assert not requests_mock.called


def test_workflow_cli_publishes_generated_file_then_checks_retention(
    cli, requests_mock
):
    requests_mock.get(f"{API}/rate_limit", json={"rate": {}})
    requests_mock.get(RELEASES, json=[release()])
    asset = requests_mock.get(ASSET, content=xpi(strict_min_version="7.0"))
    requests_mock.get(f"{API}/users/owner", json={})
    requests_mock.get(f"{API}/repos/owner/repo", json={})
    target = f"{API}/repos/sample/catalog"
    requests_mock.post(f"{target}/releases", status_code=201, json={"id": 1})
    uploaded = []

    def capture_asset(request, context):
        uploaded.append(request.body.read())
        context.status_code = 201
        return {}

    requests_mock.post(
        "https://uploads.github.com/repos/sample/catalog/releases/1/assets",
        json=capture_asset,
    )
    requests_mock.get(f"{target}/releases", json=[])
    requests_mock.get(f"{target}/actions/caches", json={"total_count": 0})
    output = Path("published/addon_infos.json")
    assert (
        cli(
            "-i",
            "addons",
            "-o",
            str(output),
            "--release-cache-dir",
            "release_cache",
            "--github_repository",
            "sample/catalog",
            "--github_token",
            "fixture",
            "--create_release",
            "True",
        )
        == 0
    )
    assert uploaded == [output.read_bytes()]
    assert "Authorization" not in asset.last_request.headers
    assert [r.method for r in requests_mock.request_history[-4:]] == [
        "POST",
        "POST",
        "GET",
        "GET",
    ]


@pytest.mark.parametrize("failure", ["create", "upload"])
def test_publish_failure_aborts_before_cleanup(cli, requests_mock, failure):
    requests_mock.get(RELEASES, json=[release()])
    requests_mock.get(ASSET, content=xpi(strict_max_version="7.0"))
    requests_mock.get(f"{API}/users/owner", json={})
    requests_mock.get(f"{API}/repos/owner/repo", json={})
    publish = f"{API}/repos/sample/catalog/releases"
    requests_mock.post(
        publish, status_code=500 if failure == "create" else 201, json={"id": 1}
    )
    upload = requests_mock.post(
        "https://uploads.github.com/repos/sample/catalog/releases/1/assets",
        status_code=422,
    )
    assert cli("--github_repository", "sample/catalog") == 1
    assert upload.called == (failure == "upload")
    assert not any(
        r.method in {"GET", "DELETE"} and "/sample/catalog/" in r.url
        for r in requests_mock.request_history
    )
    [info] = json.loads(Path("addon_infos.json").read_text())
    assert [r["targetZoteroVersion"] for r in info["releases"]] == ["7", "6"]


def test_successful_retention_only_prunes_owned_snapshots(tmp_path, requests_mock):
    config = GitHubConfig(repository="owner/repo")
    client = GitHubClient(config)
    publisher = PublisherService(client, config)
    path = tmp_path / "catalog.json"
    path.write_text("[]")
    requests_mock.post(RELEASES, status_code=201, json={"id": 5})
    requests_mock.post(
        "https://uploads.github.com/repos/owner/repo/releases/5/assets", status_code=201
    )
    snapshots = [
        {
            "id": i,
            "tag_name": str(1700000000 + i),
            "name": str(1700000000 + i),
            "body": "publish addon_infos.json",
            "assets": [{"name": "addon_infos.json"}],
        }
        for i in range(1, 6)
    ]
    snapshots.extend(
        [
            {"id": 50, "tag_name": "v1.0"},
            dict(snapshots[0], id=51, draft=True),
            dict(snapshots[0], id=52, body="manual"),
        ]
    )
    requests_mock.get(RELEASES, json=snapshots)
    tags = f"{API}/repos/owner/repo/git/refs/tags"
    requests_mock.get(
        tags, json=[{"ref": f"refs/tags/{1700000000 + i}"} for i in range(6)]
    )
    requests_mock.delete(f"{RELEASES}/1", status_code=204)
    requests_mock.delete(f"{RELEASES}/2", status_code=403)
    requests_mock.delete(f"{tags}/1700000001", status_code=204)
    assert publisher.publish(path)
    assert [r.method for r in requests_mock.request_history[:2]] == ["POST", "POST"]
    assert [r.url for r in requests_mock.request_history if r.method == "DELETE"] == [
        f"{RELEASES}/2",
        f"{RELEASES}/1",
        f"{tags}/1700000001",
    ]
