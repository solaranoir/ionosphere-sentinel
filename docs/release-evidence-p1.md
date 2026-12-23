# P1 Distribution & Release Evidence (`SEN-005-A` / #23, `SEN-005-B` / #24)

## Build Environment & Inputs

- **Python:** `Python 3.12.16` (Linux x86_64)
- **Build Backend:** `hatchling` via `python -m build --no-isolation`
- **Controlled Build Timestamp:** `SOURCE_DATE_EPOCH=1700000000`
- **Package Version:** `0.1.0` (proposed prerelease tag after human review/gate approval `#24`/`#25`: `v0.2.0a1`)
- **Runtime Dependencies:** `[]` (verified via `importlib.metadata.requires("ionosphere-sentinel")` and `pip install --no-deps`)
- **Real Network Feeds Enabled:** None (all feeds in `sentinel.simulation` are synthetic and offline)

## Reproducibility Check (Two Independent Builds)

Command run twice into clean output directories (`/tmp/sentinel-dist-1`, `/tmp/sentinel-dist-2`):

```bash
SOURCE_DATE_EPOCH=1700000000 python -m build --outdir /tmp/sentinel-dist-1 --no-isolation
SOURCE_DATE_EPOCH=1700000000 python -m build --outdir /tmp/sentinel-dist-2 --no-isolation
```

| Artifact | Build 1 SHA-256 | Build 2 SHA-256 | Match |
| --- | --- | --- | --- |
| `ionosphere_sentinel-0.1.0-py3-none-any.whl` | `aae1eb2135ab21d4afaaac564ccc88c268f80772d34fafe853e33d5f01b9a43c` | `aae1eb2135ab21d4afaaac564ccc88c268f80772d34fafe853e33d5f01b9a43c` | Yes (bit-for-bit identical) |
| `ionosphere_sentinel-0.1.0.tar.gz` (prior to adding this report file) | `f3298bb7cfdb2567011fbe53cd215d42adddee61c127113b29ba1ecc053e8684` | `f3298bb7cfdb2567011fbe53cd215d42adddee61c127113b29ba1ecc053e8684` | Yes (bit-for-bit identical) |

*Note:* Adding or editing documentation files in the repository changes the `tar.gz` sdist hash (because Hatchling includes repo docs in the sdist), while the wheel (`packages = ["src/sentinel"]`) remains bit-for-bit identical whenever `src/sentinel/` and `pyproject.toml` are unchanged.

## Clean-Environment Wheel Install Smoke Check

```bash
python3 -m venv /tmp/sentinel-wheel-smoke
/tmp/sentinel-wheel-smoke/bin/pip install --no-deps dist/ionosphere_sentinel-0.1.0-py3-none-any.whl
```

- All 37 public exports in `sentinel.__all__` imported cleanly.
- Legacy imports (`sentinel.interfaces`, `sentinel.feeds`, `sentinel.monitor`, `sentinel.retry`) verified.
- Offline test suite: **68 passed in 0.45s** with `pytest -v -W error` (zero warnings).

## Pending Human Gate Actions (Before Publishing / Tagging)

1. Review and approve P0 cross-repo contracts (`#4`, `#5`, `#6`, and `solaranoir/radio-atlas#249`).
2. Bump version to `0.2.0a1` and tag immutable prerelease only after explicit approval (`#24`).
3. Pin the approved prerelease commit/wheel in Radio Atlas development (`solaranoir/radio-atlas#250`).
4. Record human P1 exit gate approval (`#25`).
