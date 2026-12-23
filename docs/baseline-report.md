# Sentinel P0 Baseline Report (`DISC-002-A` / #3)

## Environment & Reference

- **Repository:** `solaranoir/ionosphere-sentinel`
- **Baseline Commit SHA:** `a60b3c48760b0c530199d690125d66830badadaf` (`plan for sentinel development`)
- **Package Version:** `0.1.0` (`pyproject.toml`, Hatchling build backend, `requires-python >= 3.11`, `dependencies = []`)
- **Python Version:** `Python 3.12.16` (Linux x86_64)
- **Test Runner Versions:** `pytest 9.2.0`, `pytest-asyncio 1.5.0`, `pluggy 1.7.0`

## Baseline Command

```bash
python3 -m venv /tmp/sentinel-baseline-venv
/tmp/sentinel-baseline-venv/bin/pip install -e ".[dev]"
/tmp/sentinel-baseline-venv/bin/pytest -v
```

## Observed Output & Counts

- **Collected:** `0 items`
- **Passed / Failed / Skipped:** `0 / 0 / 0`
- **Duration:** `0.01s`
- **Exit Code:** `5` (`pytest` exit code for *no tests collected*)
- **Warnings:**
  1. `PytestDeprecationWarning`: `asyncio_default_fixture_loop_scope` is unset in `pyproject.toml`.
  2. `PytestConfigWarning`: No files were found in `testpaths` (`tests/` directory does not exist at baseline commit `a60b3c4`).

## Baseline Inventory & Findings

1. **Source modules present (`src/sentinel/`):**
   - `interfaces.py`: `FeedUnavailable`, `Status`, frozen `HealthResult`, `HealthChecker` protocol.
   - `feeds.py`: simulated `SolarWindFeed`, `SunspotFeed`, `IonosondeFeed`.
   - `retry.py`: `RetryPolicy` (`max_attempts`, `base_delay`, `multiplier`, `max_delay`, `jitter`, `attempt_timeout`) and `check_with_retry`.
   - `monitor.py`: `HealthReport`, `default_feeds`, `run_health_checks` (`asyncio.TaskGroup`).
2. **Packaging & repository hygiene issues discovered at baseline (tracked in #26 `[SEN-000]`):**
   - `src/sentinel/__init__.py` is absent (implicit namespace package).
   - `src/.venv/` (~1,890 files) and `src/sentinel/__pycache__/` are tracked in git because `.gitignore` only ignores `.venv/` at repository root or was added after commit.
   - `tests/` directory is missing despite `testpaths = ["tests"]` in `pyproject.toml`.
   - No GitHub Actions CI workflow exists yet.
3. **Runtime dependencies:** None (`dependencies = []`), preserving strict portability with zero SQLAlchemy or FastAPI coupling.
