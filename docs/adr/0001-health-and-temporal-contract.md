# ADR 0001: Structured Health and Temporal Contract (`DISC-004-A` / #5)

- **Status:** Proposed for P0 Gate (`DISC-004`) / Implemented in P1 (`SEN-001`, `SEN-003`)
- **Related Issues:** `#4`, `#5`, `#7`, `#8`, `#9`, `#14`, `#15`, `#16`, `#17`

## Context

Radio Atlas needs independent, reproducible pipeline evidence to distinguish a physical HF propagation decline from collection failure, database write rejection, or stale environmental inputs. Sentinel's `0.1.0` contract (`HealthResult(feed, status, attempts, detail)`) collapses connectivity into a binary `Status` (`healthy` / `down`) and embeds measurements or errors in a free-form string.

## Decision

### 1. Independent Health Dimensions

Introduce explicit `StrEnum` types with **unknown defaults** whenever evidence is absent:

| Enum | Values | Semantics |
| --- | --- | --- |
| `Availability` | `reachable`, `unavailable`, `unknown` | Whether the instrument or pipeline stage could be reached / executed. |
| `Freshness` | `current`, `stale`, `unknown` | Whether the latest observation timestamp satisfies the source's cadence policy. |
| `Integrity` | `valid`, `invalid`, `unknown` | Whether supplied payload/validation evidence passed checks. Independent of connectivity. |
| `Coverage` | `adequate`, `limited`, `unknown` | Use-specific analytical coverage (reserved for P4 interval policies; not inferred by connectivity probes). |
| `QualityLevel` | `verified`, `degraded`, `compromised`, `unknown` | Use-specific quality classification (P4; radio observation quality evaluated independently of environmental context). |

Key invariant: **a reachable endpoint is never proof of fresh or valid data**, and **absent evidence always maps to `unknown`**, never implicitly healthy.

### 2. Structured `InstrumentHealth` Contract

Define an immutable (`@dataclass(frozen=True, slots=True)`) `InstrumentHealth` record containing every field specified in the Sentinel Project Brief:

- `instrument_id: str` — stable identifier (e.g. `"noaa-swpc-solar-wind"`, `"psk-mqtt-ingest"`).
- `source: str` — logical data source (e.g. `"noaa-swpc"`, `"psk-reporter"`, `"giro-synthetic"`).
- `stage: str` — pipeline stage (e.g. `"connectivity"`, `"transport"`, `"normalization"`, `"commit"`, `"storage_guard"`, `"rollup"`).
- `checked_at: datetime` — **assessment time** (UTC-aware).
- `last_observation_at: datetime | None` — **event/measurement time** (UTC-aware if present).
- `last_success_at: datetime | None` — timestamp of most recent successful check/commit (UTC-aware if present).
- `availability: Availability` — defaults to `Availability.UNKNOWN`.
- `freshness: Freshness` — defaults to `Freshness.UNKNOWN`.
- `integrity: Integrity` — defaults to `Integrity.UNKNOWN`.
- `attempts: int` — non-negative attempt count (`>= 0`).
- `latency_ms: float | None` — observed duration in milliseconds (`>= 0`, finite) if measured.
- `error_code: str | None` — stable machine-readable reason/error code (`ReasonCode` value or custom code).
- `detail: str` — human-readable diagnostic string; **never parsed** to derive scientific measurements, freshness, or integrity.
- `policy_version: str` — immutable version string of the evaluation policy applied (e.g. `"1.0.0"`).
- `reasons: tuple[str, ...]` — ordered tuple of stable machine-readable reason codes explaining the dimension outcomes.

### 3. Temporal Semantics

1. **UTC-only timestamps:** All `datetime` fields (`checked_at`, `last_observation_at`, `last_success_at`, and interval bounds) MUST be timezone-aware (`tzinfo is not None and utcoffset() is not None`). Naive datetimes raise `ValueError`. Non-UTC aware datetimes are normalized to `datetime.timezone.utc`.
2. **Event time vs. assessment time:** `last_observation_at` records when the physical or pipeline event occurred; `checked_at` records when Sentinel assessed it. Historical replay MUST filter by assessment time `<= replay_cutoff` so future evidence never leaks backward.
3. **Half-open UTC intervals `[start, end)`:** `UtcInterval(start, end)` requires `start < end` (UTC-aware). Membership is `start <= ts < end`, avoiding double-counting across adjacent hourly/bucket boundaries.
4. **Freshness boundaries and missing/future timestamps:**
   - `last_observation_at is None` -> `Freshness.UNKNOWN` (`reason_code = ReasonCode.MISSING_OBSERVATION_TIME`).
   - `age = (assessed_at - last_observation_at).total_seconds()`.
   - If `age < -policy.max_future_skew_seconds` -> `Freshness.UNKNOWN` (`reason_code = ReasonCode.FUTURE_OBSERVATION_TIME`); future timestamps are never treated as `CURRENT`.
   - If `-policy.max_future_skew_seconds <= age <= policy.max_age_seconds` -> `Freshness.CURRENT` (`reason_code = ReasonCode.OK`).
   - If `age > policy.max_age_seconds` -> `Freshness.STALE` (`reason_code = ReasonCode.STALE_OBSERVATION`).

### 4. Legacy Compatibility Boundary

- `sentinel.interfaces` (`FeedUnavailable`, `Status`, `HealthResult`, `HealthChecker`), `sentinel.monitor` (`HealthReport`, `default_feeds`, `run_health_checks`), `sentinel.retry` (`RetryPolicy`, `check_with_retry`), and `sentinel.feeds` remain intact with unchanged behavior for existing callers.
- `from_legacy_health_result(result, *, checked_at, ...)` converts a legacy `HealthResult` into an `InstrumentHealth` record:
  - `Status.HEALTHY` -> `Availability.REACHABLE`, `last_success_at = checked_at`
  - `Status.DOWN` -> `Availability.UNAVAILABLE`, `error_code = ReasonCode.FEED_UNAVAILABLE`
  - `freshness` is always `Freshness.UNKNOWN` and `integrity` is always `Integrity.UNKNOWN` because legacy `HealthResult` carries no structured observation timestamp or validation evidence.

## Examples

1. **Reachable but stale NOAA feed:** `availability=REACHABLE`, `freshness=STALE`, `integrity=VALID`, `reasons=("stale_observation",)`.
2. **Reachable with invalid payload:** `availability=REACHABLE`, `freshness=CURRENT`, `integrity=INVALID`, `reasons=("invalid_payload",)`.
3. **Unavailable feed with absent observation:** `availability=UNAVAILABLE`, `freshness=UNKNOWN`, `integrity=UNKNOWN`, `reasons=("feed_unavailable", "missing_observation_time", "validation_absent")`.
