# Ionosphere Sentinel

**Portable scientific observability and data-assurance library for HF radio propagation pipelines.**

Ionosphere Sentinel is the zero-dependency Python core paired with **[SolaraSphere: Radio Atlas](https://github.com/solaranoir/radio-atlas)**. While Radio Atlas answers *what HF radio activity and space-weather conditions were observed*, Sentinel provides the independent contracts, evaluators, retry policies, and deterministic fault fixtures needed to establish *whether instruments and collection pipelines were healthy enough to support interpretation*.

- **Python:** `>=3.11` (CI verified on Python `3.11` and `3.12`)
- **Runtime dependencies:** None (`dependencies = []`)
- **Current prerelease:** [`v0.2.0a1`](https://github.com/solaranoir/ionosphere-sentinel/releases/tag/v0.2.0a1) (P1 Portable Core)

---

## Why Sentinel Exists

A drop in reported HF spots can come from real geomagnetic/propagation shifts, receiver participation changes, an MQTT disconnect, silent database write drops under a storage guard, or stale upstream space-weather feeds. Sentinel separates those concerns into independent, immutable dimensions:

- **`Availability`** (`reachable`, `unavailable`, `unknown`) — connectivity or stage execution outcome
- **`Freshness`** (`current`, `stale`, `unknown`) — observation recency against a versioned source cadence policy (evaluated strictly on observation/generation time, never forecast target times)
- **`Integrity`** (`valid`, `invalid`, `unknown`) — payload/schema validity evaluated independently of reachability
- **Heartbeat / assessment expiry** — projects stale persisted snapshots to `unknown` (`heartbeat_expired`) when a separate ingestion worker stops reporting

Absent evidence always resolves to **`unknown`**, never implicitly healthy.

---

## Architectural Boundaries

- **Sentinel owns:** Pure frozen Python dataclass contracts (`sentinel.contracts`), pure versioned evaluators (`sentinel.evaluators`), hardened retry/concurrency primitives (`sentinel.retry`, `sentinel.monitor`), and offline synthetic simulation/fault fixtures (`sentinel.simulation`).
- **Radio Atlas owns:** Provider scheduling, PostgreSQL/Alembic persistence, FastAPI serialization/endpoints, anomaly decisions, and UI. Sentinel has **no** SQLAlchemy, FastAPI, Pydantic, or live network client dependencies.
- **Backwards compatibility:** All `0.1.0` imports (`sentinel.interfaces`, `sentinel.feeds`, `sentinel.retry`, `sentinel.monitor`) remain intact alongside the structured `InstrumentHealth` contracts.

---

## Installation

### Local Development

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest -v -W error
```

### Pinned Consumer Install (`v0.2.0a1` Prerelease)

Consumers such as `radio-atlas` pin an immutable SHA-256-verified archive (requiring no `git` binary in containers):

```toml
dependencies = [
    "ionosphere-sentinel @ https://github.com/solaranoir/ionosphere-sentinel/archive/9cfd4835dd81a3c74fa14190455ed8ecae51c4ca.tar.gz#sha256=8269ac4987969db612d60e0525127e3754e689245f9776700310a6138be44147",
]
```

---

## Quickstart

### 1. Compose Independent Health Dimensions & Apply Heartbeat Expiry

```python
from datetime import datetime, timedelta, timezone
from sentinel import (
    Availability,
    FreshnessPolicy,
    HeartbeatPolicy,
    IntegrityEvidence,
    PipelineStage,
    apply_heartbeat_expiry,
    compose_instrument_health,
    evaluate_freshness,
    evaluate_integrity,
)

now = datetime(2026, 12, 23, 18, 0, tzinfo=timezone.utc)
obs_at = now - timedelta(minutes=45)

freshness = evaluate_freshness(
    obs_at,
    FreshnessPolicy(max_age_seconds=1800, max_future_skew_seconds=5, policy_version="2026.1"),
    clock=lambda: now,
)
integrity = evaluate_integrity(
    IntegrityEvidence(valid=True),
    policy_version="2026.1",
    clock=lambda: now,
)

snapshot = compose_instrument_health(
    instrument_id="noaa:solar_wind",
    source="noaa_swpc",
    stage=PipelineStage.COMMIT,
    availability=Availability.REACHABLE,
    checked_at=now,
    freshness_eval=freshness,
    integrity_eval=integrity,
    last_observation_at=obs_at,
    last_success_at=now,
    attempts=1,
)
# snapshot.availability == Availability.REACHABLE
# snapshot.freshness    == Freshness.STALE
# snapshot.integrity    == Integrity.VALID

# Later, if the ingestion worker misses its heartbeat TTL, readers degrade to UNKNOWN
# while preserving original forensic timestamps (checked_at, last_observation_at, last_success_at):
expired = apply_heartbeat_expiry(
    snapshot,
    HeartbeatPolicy(max_heartbeat_age_seconds=180),
    clock=lambda: now + timedelta(minutes=10),
)
assert expired.availability is Availability.UNKNOWN
assert expired.error_code == "heartbeat_expired"
```

### 2. Concurrent Checks with Bounded Retry Policy & Deterministic Simulation

```python
import asyncio
import random
from sentinel import FakeClock, RetryPolicy, run_health_checks
from sentinel.simulation import persistent_outage_checker, transient_outage_checker

async def demo() -> None:
    clock = FakeClock()
    policy = RetryPolicy(
        max_attempts=3,
        base_delay=0.1,
        multiplier=2.0,
        max_delay=1.0,
        jitter=0.1,
        attempt_timeout=1.0,
        total_timeout=2.5,
    )
    report = await run_health_checks(
        [transient_outage_checker(failures=2), persistent_outage_checker()],
        policy,
        sleep=clock.sleep,
        rng=random.Random(42),
        clock=clock.monotonic,
    )
    for result in report.results:
        print(result.feed, result.status, result.attempts, result.detail)

asyncio.run(demo())
```

---

## Package Layout

```text
src/sentinel/
├── __init__.py       # Explicit public API exports (__all__, __version__)
├── contracts.py      # InstrumentHealth, independent enums, UtcInterval, ensure_utc, legacy mapper
├── evaluators.py     # FreshnessPolicy, IntegrityEvidence, HeartbeatPolicy, compose_instrument_health
├── interfaces.py     # Legacy 0.1.0 contracts (HealthChecker, FeedUnavailable, Status, HealthResult)
├── retry.py          # Validated RetryPolicy, post-jitter cap, total_timeout budget, check_with_retry
├── monitor.py        # TaskGroup concurrent runner (run_health_checks, HealthReport, default_feeds)
├── simulation.py     # Offline synthetic feeds, FakeClock, ScriptedHealthChecker & fault scenarios
└── feeds.py          # Backwards-compatible re-export shim for sentinel.simulation feeds
```

---

## Core Design Notes

A few principles that guide the library:

- **`check_health()` raises instead of returning a status.** Feeds only report what they observed. Retry policy, attempt counting, and `DOWN` classification live in one testable place (`retry.py` / `monitor.py`).
- **`FeedUnavailable` subclasses `ConnectionError`.** Callers can catch it specifically while generic network-error handling still works; unexpected programming exceptions propagate loudly via `ExceptionGroup` rather than masquerading as feed outages.
- **Results are frozen dataclasses.** `InstrumentHealth` and `HealthResult` represent immutable facts about a moment in time and carry UTC-aware timestamps only.
- **`Protocol`, not a base class.** Real adapters and test fakes satisfy `HealthChecker` structurally without inheritance.
- **Everything nondeterministic is injectable.** Clocks (`clock`), backoff sleeps (`sleep`), random generators (`rng`), and scripted failure schedules make every offline test deterministic and instant.
- **Synthetic simulation stays strictly separated from real sensors.** The simulated ionosonde's `foF2 × 3.0` MUF(3000) estimate is a synthetic placeholder explicitly tagged `[synthetic]`, never a production propagation model; real GIRO/SILSO adapters are planned separately in P5.

---

## Documentation & ADRs

- [Public API & Compatibility Boundary](docs/public-api.md)
- [ADR 0001: Structured Health & Temporal Contract](docs/adr/0001-health-and-temporal-contract.md)
- [ADR 0002: Retry Policy Hardening & Package Compatibility](docs/adr/0002-retry-and-package-compatibility.md)
- [Evaluator Composition Examples](docs/evaluator-composition.md)
- [P1 Verification Evidence Matrix](docs/verification-matrix.md)
- [P1 Release & Reproducibility Evidence](docs/release-evidence-p1.md)
- [P0 Baseline Report](docs/baseline-report.md)
- [Changelog](CHANGELOG.md)

---

## Roadmap Status

- **P0 (Discovery & Cross-Repo Contracts):** Complete (`#2`–`#6`, `radio-atlas#241`–`#249`)
- **P1 (Portable Sentinel Core & `v0.2.0a1` Prerelease):** Complete (`#1`, `#7`–`#26`, `radio-atlas#250`)
- **P2 (Observation Pipeline Assurance in Radio Atlas):** In progress (`solaranoir/radio-atlas#293`)
- **P4–P7 (Sentinel Roadmap):** Tracked in issues `#27` (portable quality policies), `#28` (real GIRO/SILSO adapters), `#29` (PyRayHF research snapshots), and `#30` (optional external read-only probes).

---

## Testing & Packaging

```bash
# Run offline deterministic suite with warnings as errors
pytest -v -W error

# Build reproducible sdist + wheel with Hatchling
SOURCE_DATE_EPOCH=1700000000 python -m build
```

Live external tests (when added in P5) stay strictly opt-in via `RADIO_ATLAS_LIVE_TESTS=1 pytest -m live` so external outages never break deterministic CI.
