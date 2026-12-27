"""Select a matching, newer XPI from an add-on update manifest."""

from functools import cmp_to_key
from hashlib import sha256

import requests

from ..clients.downloader import XPIDownloader
from ..exceptions import XPIParseError
from ..models.xpi import XpiDetail
from ..parsers.xpi_parser import XPIParser
from ..utils.logging import get_logger
from ..utils.version import compare_versions

logger = get_logger("services.updates")


def find_update(
    update_url: str,
    addon_id: str,
    current_version: str,
    downloader: XPIDownloader,
    parser: XPIParser,
    priority_sources: list[str] | None = None,
    target: str | None = None,
) -> tuple[str, XpiDetail] | None:
    """Return the newest verified candidate. Keep the current XPI on failure."""
    try:
        response = requests.get(update_url, timeout=30)
        response.raise_for_status()
        updates = response.json()["addons"][addon_id]["updates"]
        candidates = [
            item
            for item in updates
            if isinstance(item, dict)
            and isinstance(item.get("version"), str)
            and isinstance(item.get("update_link"), str)
            and item["update_link"].startswith(("https://", "http://"))
            and compare_versions(item["version"], current_version) > 0
        ]
        version_key = cmp_to_key(compare_versions)
        candidates.sort(key=lambda item: version_key(item["version"]), reverse=True)
    except (requests.RequestException, KeyError, ValueError, TypeError):
        logger.debug("Could not read update metadata for %s", addon_id)
        return None

    for item in candidates:
        link = item["update_link"]
        # Different candidates must not share a cache entry. Keep untrusted
        # manifest values out of file paths, including the version string.
        key = sha256(f"{addon_id}\0{item['version']}\0{link}".encode()).hexdigest()
        try:
            path = downloader.download(link, f"update-{key}.xpi")
            if not path:
                continue
            details = parser.parse(path, priority_sources)
        except (OSError, XPIParseError):
            logger.debug("Could not read update candidate for %s", addon_id)
            continue
        if (
            details
            and details.id == addon_id
            and isinstance(details.version, str)
            and details.version
            and compare_versions(details.version, item["version"]) == 0
            and compare_versions(details.version, current_version) > 0
            and (not target or details.check_compatible(target))
        ):
            return link, details
    return None
