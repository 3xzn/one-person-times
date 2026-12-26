# One Person Times · 一人时报

A rolling Chinese-language newspaper for one reader. [中文](README.md)

Choose sources and write your editorial preferences. Each run gathers new items, groups reports about the same event, scores news, analysis and tools separately, and writes leads or full articles. Items stay on the board for 24 hours from arrival. GitHub and npm updates have a separate section. Two more pages track source health and estimated costs.

## Offline preview

Use Python 3.11+ in a virtual environment. From the repository root run

~~~sh
python -m pip install -r requirements.txt
python tools/demo.py
~~~

Open `runtime/demo/index.html`. The demo uses fictional stories, an in-memory database and no API keys.

## Personal edition

Run `python tools/sources_admin.py` locally to manage subscriptions. To customize all settings, copy `app/config.toml`, `app/sources.toml` and `app/prompts/editor.md` to siblings named `config.local.toml`, `sources.local.toml` and `editor.local.md`. Local files replace the corresponding defaults and are ignored by Git.

~~~sh
cd app
python -m gazette init
python -m gazette test-sources
python -m gazette round --skip-llm
~~~

The last two commands contact external sources. Unscored items stay off the board. To enable writing, set DEEPSEEK_API_KEY in the process environment, review model settings and prices, then run `python -m gazette round`. This sends material to the model provider and may incur charges. Open `runtime/site/index.html` under the project root. Run `python -m gazette render` to refresh from SQLite without a model call.

Each run exits after one cycle. See [deployment](deploy/README.md) for a systemd timer. Keep the output private, especially the cost and health pages. Verify generated claims against the linked originals.

Run `python -m unittest discover -s tests` at the repository root. The project license is pending confirmation. Third-party services, content and optional tools retain their own terms.
