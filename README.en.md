<p align="center">
  <a href="README.md">简体中文</a>　 · 　<a href="README.en.md"><strong>English</strong></a>
</p>

![一人时报 · One Person Times](docs/masthead.svg)

# One Person Times · What if a newspaper had just one reader?

**Choose the sources and set the editorial standards. AI reads, groups and writes the stories. Each item gets its own 24 hours on the page.**

[![v0.8.0](https://img.shields.io/badge/version-0.8.0-a8322a)](CHANGELOG.md)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-33332e)](requirements.txt)
[![SQLite](https://img.shields.io/badge/storage-SQLite-665744)](app/gazette/db.py)
[![MITNC-1.1](https://img.shields.io/badge/license-MITNC--1.1-a8322a)](LICENSE)

[Sample edition](#sample-edition) · [Story selection](#story-selection) · [Offline preview](#offline-preview) · [Your edition](#your-edition) · [Keep it running](#keep-it-running) · [License](#license)

## Sample edition

A paper you meant to read turns up in the morning. At lunch, a small game studio posts a development diary. By evening, several outlets have covered the same model launch.

One Person Times is a self-hosted, Chinese-language newspaper. Follow a particular research area, author or channel. **Reports about one event can share a single entry with links to the original sources.** Skim the lead, expand a full article when available, or click the headline to read the original.

[![A Chinese demo edition with stories about offline transcription, late buses and job access, and a game map that changes with the tide](docs/edition.png)](docs/edition.png)

*The demo script generates this page using fictional stories. Click the image to enlarge it.*

Suppose the study on late buses came out last week but first reached your page at **17:40 today**. It stays up through midnight and leaves on the first update after **17:40 tomorrow**. Extend the lookback window for a slow-moving source to give older papers a chance to appear.

The newest batch comes first, with higher scores first within each batch. Switch to score order, filter by source, score or story type, or search headlines and leads.

## Story selection

A release date, a research finding and a tool that saves half a day matter for different reasons. Assign a track to each source. The model uses the corresponding section of the [editorial guide](app/prompts/editor.md).

| Track | Editorial question | Typical material |
| --- | --- | --- |
| News · `event` | What changed, and who is affected? | Releases, policy changes, updates |
| Analysis · `thought` | What does the author argue, and how far does the evidence go? | Papers, essays, videos |
| Tools · `tool` | What becomes possible, and under what conditions? | Software, plugins, developer tools |

By default, **6 points earns a place on the page and 7 makes a story eligible for a full article**. Individual sources can have higher thresholds. Writing also depends on quotas and budget. GitHub and npm updates have their own supplement. The UP section shows scores and reasons for recent Bilibili videos and posts, including those that missed the cutoff.

## Offline preview

Start at the repository root with **Python 3.11 or later**.

<details open>
<summary><strong>Windows · PowerShell</strong></summary>

~~~powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python tools/demo.py
~~~

</details>

<details>
<summary><strong>macOS / Linux</strong></summary>

~~~sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python tools/demo.py
~~~

</details>

Open the printed URL or `runtime/demo/index.html`. Once dependencies are installed, the demo runs offline with an in-memory database. It needs no key and leaves your live edition untouched.

## Your edition

### 1. Pick sources

From the repository root, open the local source manager.

~~~sh
python tools/sources_admin.py
~~~

Start with arXiv and Python Blog. Saving creates `app/sources.local.toml`. Stop the manager with Ctrl+C before continuing in the same terminal.

### 2. Tell the editor what matters

For example, an independent game developer might add this instruction to the editorial guide.

> Give priority to development diaries that explain which design a small team abandoned, why they dropped it and what they changed after playtesting. Skip posts that offer only a trailer and a release countdown.

Copy each file you want to customize into the same directory under the personal filename below. Local files replace the corresponding defaults in full. Git ignores them by default.

| Setting | Example | Personal filename |
| --- | --- | --- |
| Subscriptions, tracks and lookback | [sources.toml](app/sources.toml) | `sources.local.toml` |
| Editorial interests and scoring | [editor.md](app/prompts/editor.md) | `editor.local.md` |
| Masthead, time zone, thresholds, model and costs | [config.toml](app/config.toml) | `config.local.toml` |

### 3. Check sources and run an edition

Initialize SQLite and check the feeds without a model key. The check contacts external sites and processes inbox files if local delivery is enabled.

~~~sh
cd app
python -m gazette init
python -m gazette test-sources
~~~

Set `DEEPSEEK_API_KEY` in the process environment. The CLI does not automatically load `.env`. Review [model settings, rates and limits](docs/configuration.md) before running a full cycle.

> **Privacy and cost**　A full cycle sends material and editorial instructions to the model provider and may incur charges. Check generated claims against the originals. To save items without scoring them, use `python -m gazette round --skip-llm`. Unscored items stay off the page.

~~~sh
python -m gazette round
python -m gazette status
~~~

Open **`runtime/site/index.html`** under the repository root. If the page is empty, check source health, then inspect the cost page for model calls and budget limits.

## Keep it running

Each `round` runs once. Refreshing the browser only reloads static pages. The [Linux deployment guide](deploy/README.md) shows how to enable the included ten-minute systemd timer. The 24-hour display window does not erase historical records from SQLite.

| Task | Where to start |
| --- | --- |
| Add feeds, adjust budgets or enable video processing | [Configuration and data flow](docs/configuration.md) |
| Render existing stories again | Run `python -m gazette render` from `app/` |
| Audit usage | Run `python tools/token_audit.py runtime/gazette.db` from the root |
| Explore the code or contribute | [Source](app/gazette/) · [Contributing](CONTRIBUTING.md) · [Tests](.github/workflows/test.yml) |
| Control access or report a security issue | [Security and privacy](SECURITY.md) |

## License

**[MIT + No Capture 1.1 (MITNC-1.1)](LICENSE)** is a source-available license outside the OSI Open Source Definition. It permits non-excluded parties to use, modify, distribute and sell the work subject to its terms. Preserve the copyright notice, full license and required identifiers when redistributing. See [LICENSE](LICENSE) for the exclusions and conditions.

Third-party dependencies, services, models and source material retain their own terms.
