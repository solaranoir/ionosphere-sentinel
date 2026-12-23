# Sentinel Public API & Compatibility Boundary (`SEN-001-B` / #9)

## Design Principle

`ionosphere-sentinel` is a pure-Python (`>=3.11`), zero-runtime-dependency library. Contracts are **pure frozen Python dataclasses** — Sentinel contains **no** SQLAlchemy, FastAPI, Pydantic, or JSON serialization adapters (Radio Atlas owns serialization and persistence mapping).

## Public Modules & Exports

All stable public symbols are re-exported from the top-level `sentinel` package (`sentinel.__all__`) and remain importable from their dedicated modules:

### 1. Structured Health Contracts (`sentinel.contracts`)
- `InstrumentHealth` — frozen record carrying `instrument_id`, `source`, `stage` (`PipelineStage | str`), UTC timestamps (`checked_at`, `last_observation_at`, `last_success_at`), independent dimensions (`availability`, `freshness`, `integrity`), `attempts`, `latency_ms`, `error_code`, `detail`, `policy_version`, and `reasons`.
- Independent enums: `Availability`, `Freshness`, `Integrity`, `Coverage`, `QualityLevel`, `PipelineStage`, `ReasonCode`.
- Temporal utilities: `UtcInterval` (half-open `[start, end)`), `ensure_utc`, `utc_now`, `UtcClock`.
- Compatibility mapper: `from_legacy_health_result(result, *, checked_at, ...)`.

### 2. Pure Evaluators (`sentinel.evaluators`)
- `FreshnessPolicy`, `FreshnessEvaluation`, `evaluate_freshness`
- `IntegrityEvidence`, `IntegrityEvaluation`, `evaluate_integrity`
- `HeartbeatPolicy`, `HeartbeatEvaluation`, `evaluate_heartbeat`, `apply_heartbeat_expiry`
- `compose_instrument_health`

### 3. Retry & Concurrency (`sentinel.retry`, `sentinel.monitor`)
- `RetryPolicy`, `Sleep`, `Clock`, `check_with_retry`
- `HealthReport`, `default_feeds`, `run_health_checks`

### 4. Legacy Interfaces (`sentinel.interfaces`) — Preserved Intact
- `FeedUnavailable(ConnectionError)`
- `Status` (`HEALTHY`, `DOWN`)
- `HealthResult` (`feed`, `status`, `attempts`, `detail`)
- `HealthChecker` (`Protocol`)

### 5. Deterministic Simulation Fixtures (`sentinel.simulation`, compatibility shim `sentinel.feeds`)
- Synthetic feeds: `SolarWindFeed`, `SunspotFeed`, `IonosondeFeed` (explicitly marked `is_synthetic = True` and never making live network calls).
- Scripted fault fixtures: `ScriptedOutcome`, `ScriptedHealthChecker`, `FakeClock`, and scenario builders (`transient_outage_checker`, `persistent_outage_checker`, `timeout_checker`, `stale_observation_checker`, `invalid_evidence_checker`, `unexpected_error_checker`).
- `sentinel.feeds` re-exports the three synthetic feed classes so all `0.1.0` imports keep working without modification.

## Mapping Legacy `HealthResult` to `InstrumentHealth`

```python
from datetime import datetime, timezone
from sentinel import HealthResult, Status, from_legacy_health_result

legacy = HealthResult(feed="solar-wind", status=Status.HEALTHY, attempts=1, detail="speed=420 km/s, Kp=2.0")
structured = from_legacy_health_result(
    legacy,
    checked_at=datetime(2026, 12, 23, 18, 0, tzinfo=timezone.utc),
    source="noaa_swpc",
)
# structured.availability == Availability.REACHABLE
# structured.freshness == Freshness.UNKNOWN  (never inferred from detail string)
# structured.integrity == Integrity.UNKNOWN  (never inferred from detail string)
```
