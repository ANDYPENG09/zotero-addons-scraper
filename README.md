# Zotero Addons Scraper
![GitHub Build Status](https://img.shields.io/github/actions/workflow/status/syt2/zotero-addons-scraper/main.yml?logo=githubactions)
![GitHub Last Commit Time](https://img.shields.io/github/last-commit/syt2/zotero-addons-scraper/publish?logo=github)
![jsdelivr hits](https://img.shields.io/jsdelivr/gh/hw/syt2/zotero-addons-scraper?logo=jsdelivr)


This is a script repository for scraping [Zotero](https://www.zotero.org) add-ons, intended for use with [Zotero Addons](https://github.com/syt2/zotero-addons).  
> Switch to `addon-scraper` source in [Zotero Addons](https://github.com/syt2/zotero-addons) to use this repository.

## Workflows
This repository utilizes GitHub Actions workflow for automation. 
including the following steps:
- Retrieve [Zotero](https://www.zotero.org) add-on information specified in [addons](addons) folder
- Parse add-on information into JSON data
- Publish the JSON data to the [`publish`](https://github.com/syt2/zotero-addons-scraper/blob/publish/addon_infos.json) branch and the [latest release](https://github.com/syt2/zotero-addons-scraper/releases/latest)

## Contributing
Adding a new add-on entry `{owner}@{repo}` in the [addons](addons) folder.

Optionally, add up to two tags by writing JSON content to the file:
```json
{"tags": ["reader", "utility"]}
```

Available tags:

| Tag | Description |
|---|---|
| `ai` | AI-powered features (summarization, chat, translation via LLM) |
| `metadata` | Metadata retrieval, citation counts, impact factor, formatting |
| `reader` | PDF reading experience, annotation, highlighting |
| `notes` | Note-taking, markdown export, knowledge management |
| `attachment` | File management, attachment organization, OCR |
| `interface` | UI enhancements, themes, column customization |
| `integration` | Integration with external services (Notion, Obsidian, Word, etc.) |
| `utility` | Zotero system tools (automation, deduplication, plugin management) |

## Usage
1. `fork` this repository
2. Enable actions and scheduled workflow in `Actions` page of forked repository

### Local checks

With Python 3.10+ and the dependencies in `requirements-dev.txt`, run these
commands from the repository root. The tests use mocked HTTP and synthetic XPIs.

```sh
PYTHONPATH=src python -m pytest
PYTHONPATH=src python -m zotero_scraper.tag_review --files addons/*
```

The scraper itself uses the network. `python main.py --build-cache-only` updates
release metadata without publishing. Use `--full-rebuild` to reparse previously
cached manifests after a parser change. To generate a local catalog from that
cache, run `python main.py --skip-build-cache --create_release False`. This still
fetches author and repository metadata.

Publication requires `--github_repository owner/repo`. Empty catalogs and
failed uploads return a nonzero exit code. Cleanup runs after a successful
upload and retains the latest three generated snapshots, including the new one.
