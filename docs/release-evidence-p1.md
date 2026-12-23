# P1 Distribution & Release Evidence (`SEN-005-A` / #23, `SEN-005-B` / #24)

## Build Environment & Inputs

- **Python:** `Python 3.12.16` (Linux x86_64)
- **Build Backend:** `hatchling` via `python -m build --no-isolation`
- **Controlled Build Timestamp:** `SOURCE_DATE_EPOCH=1700000000`
- **Package Version:** `0.2.0a1` (GitHub prerelease tag: `v0.2.0a1`, approved after P0 exit gate)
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
| `ionosphere_sentinel-0.2.0a1-py3-none-any.whl` | `a73ae31b95536419a7dc18af2e960468b56c7d72b9205dfdcb6c5e5d4084c5f4` | `a73ae31b95536419a7dc18af2e960468b56c7d72b9205dfdcb6c5e5d4084c5f4` | Yes (bit-for-bit identical) |

*Note:* Adding or editing documentation files in the repository changes the `tar.gz` sdist hash (because Hatchling includes repo docs in the sdist), while the wheel (`packages = ["src/sentinel"]`) remains bit-for-bit identical whenever `src/sentinel/` and `pyproject.toml` are unchanged.

## Clean-Environment Wheel Install Smoke Check

```bash
python3 -m venv /tmp/sentinel-wheel-smoke
/tmp/sentinel-wheel-smoke/bin/pip install --no-deps dist/ionosphere_sentinel-0.2.0a1-py3-none-any.whl
```

- All 42 public exports in `sentinel.__all__` imported cleanly (`sentinel.__version__ == "0.2.0a1"`).
- Legacy imports (`sentinel.interfaces`, `sentinel.feeds`, `sentinel.monitor`, `sentinel.retry`) verified.
- Offline test suite: **74 passed in 0.29s** with `pytest -q -W error` (zero warnings).

## Release & Gate Sequence

1. P0 exit gate approved and closed (`ionosphere-sentinel#4`, `radio-atlas#249`).
2. Merge `release/v0.2.0a1` PR to `main`, then tag & publish GitHub prerelease `v0.2.0a1` attaching the reproducible `.whl`, `.tar.gz`, and `.sha256` (`#24`).
3. Pin `v0.2.0a1` in `solaranoir/radio-atlas` dev dependencies only (`solaranoir/radio-atlas#250`).
4. Record human P1 exit gate approval (`#25`, `#22`, `#1`).
