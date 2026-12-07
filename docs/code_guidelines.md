# Code style and tooling

Use Python 3.14 and [uv](https://docs.astral.sh/uv/). The application minimum remains Python 3.11.
`pyproject.toml` declares dependencies and `uv.lock` records the preferred versions.

```shell
uv sync
uv run python intg-lutron/driver.py
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest
```

Ruff uses a 120 character line length. Its lint, import sorting, formatting, mypy,
and pytest settings mirror uc-intg-demo, with this project's modules and tests.
Existing pylint, flake8, Black, and isort tools remain available in the dev group.
The test, lint, typing, and build groups can also be installed independently.

Change dependencies with `uv add LIBRARY` or `uv add --dev TOOL`, then commit both
`pyproject.toml` and `uv.lock`. Use `uv lock --upgrade-package PACKAGE` for a deliberate
upgrade. Normal `uv sync` and `uv run` reconcile metadata automatically, including
version-only changes. No lockfile freshness hook is required.

Install the local version-checking hook once per clone with `bash setup.sh`.
It checks driver.json and pyproject.toml from the commit being tagged.

The existing `dev/docker-compose.yml` uses the production Dockerfile and a source
bind mount. Run `docker compose -f dev/docker-compose.yml up --build` after changing
dependencies. The environment lives in `/opt/venv`, outside the source mount.
Restart the service to pick up Python source edits.
