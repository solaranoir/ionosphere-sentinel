# ADR 0001: Structured Health and Temporal Contract (`DISC-004-A` / #5)

- **Status:** Accepted for `DISC-004-A` (#5); ready for cross-repo P0 Gate (`#4`, `solaranoir/radio-atlas#249`)
- **Related Issues:** `#4`, `#5`, `#7`, `#8`, `#9`, `#14`, `#15`, `#16`, `#17`, `solaranoir/radio-atlas#243`, `solaranoir/radio-atlas#247`

## Context

Radio Atlas (`solaranoir/radio-atlas`) needs independent, reproducible pipeline evidence to distinguish a physical HF propagation decline from collection failure, database write rejection (`SpotStorageGuard`), or stale environmental inputs. Sentinel's `0.1.0` contract (`HealthResult(feed, status, attempts, detail)`) collapses connectivity into a binary `Status` (`healthy` / `down`) and embeds measurements or errors in a free-form string.

Cross-checking against the Radio Atlas backend (`app/health.py`, `app/ingestion/*`, `app/providers/noaa.py`, `app/providers/psk_reporter.py`, and `app/analytics/anomalies/detection.py`) established five concrete contract requirements recorded below.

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

### 2. Canonical Pipeline Stages, Instrument IDs & Reason Codes

#### `PipelineStage`
Standardize canonical stage values in `PipelineStage(StrEnum)` (while allowing `InstrumentHealth.stage` to accept `PipelineStage | str` for forward compatibility):

- `connectivity` — upstream HTTP/network reachability
- `transport` — live stream connectivity (e.g. PSK Reporter MQTT broker subscription)
- `normalization` — payload parsing, validation, and schema normalization
- `commit` — transactional database persistence
- `storage_guard` — `SpotStorageGuard` write-admission state (detects healthy transport + dropped writes)
- `rollup` — live/scheduled hourly & daily analytics rollup execution
- `api_delivery` — read-side API serving health and observation state

#### Standardized Radio Atlas `instrument_id` Naming
Because Radio Atlas's `NOAAProvider.fetch()` polls six distinct NOAA SWPC feeds with very different upstream cadences (~1 min for solar wind/mag field, ~30 min for aurora, ~3 hr for Kp, daily for solar flux/sunspot number), each sub-feed gets its own stable `instrument_id` under `source="noaa_swpc"` so freshness policies match each source's true cadence:

| `instrument_id` | `source` | Typical Cadence |
| --- | --- | --- |
| `noaa:solar_wind` | `noaa_swpc` | ~1 minute |
| `noaa:mag_field` | `noaa_swpc` | ~1 minute |
| `noaa:aurora_forecast` | `noaa_swpc` | ~30 minutes (use observation/generation time, never forecast target time) |
| `noaa:kp_index` | `noaa_swpc` | ~3 hours |
| `noaa:solar_flux` | `noaa_swpc` | Daily |
| `noaa:sunspot_number` | `noaa_swpc` | Daily |
| `psk:mqtt_stream` | `psk_reporter` | Continuous stream (transport/normalization/commit/storage_guard stages) |
| `atlas:live_rollups` | `radio_atlas` | Rollup stage heartbeat |

#### Stable `ReasonCode` Values
`ReasonCode(StrEnum)` includes:
`ok`, `feed_unavailable`, `timeout`, `budget_exhausted`, `missing_observation_time`, `future_observation_time`, `stale_observation`, `invalid_payload`, `validation_absent`, `storage_guard_paused`, `heartbeat_expired`, `quiet_stream`, and `unknown`.

### 3. Structured `InstrumentHealth` Contract (Python Dataclass Only)

Define an immutable (`@dataclass(frozen=True, slots=True)`) `InstrumentHealth` record containing every field specified in the Sentinel Project Brief:

- `instrument_id: str` — stable identifier (e.g. `"noaa:solar_wind"`, `"psk:mqtt_stream"`).
- `source: str` — logical data source (e.g. `"noaa_swpc"`, `"psk_reporter"`, `"giro-synthetic"`).
- `stage: PipelineStage | str` — pipeline stage (`PipelineStage` member or non-empty string).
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

**Serialization boundary:** Sentinel contracts remain **pure Python frozen dataclasses only** (zero runtime dependencies, no `to_dict()`, Pydantic, JSON, or SQLAlchemy helpers). Radio Atlas owns all API schema, JSON serialization, and SQLAlchemy persistence mapping.

### 4. Temporal Semantics

1. **UTC-only timestamps:** All `datetime` fields (`checked_at`, `last_observation_at`, `last_success_at`, and interval bounds) MUST be timezone-aware (`tzinfo is not None and utcoffset() is not None`). Naive datetimes raise `ValueError`. Non-UTC aware datetimes are normalized to `datetime.timezone.utc`.
2. **Event time vs. assessment time:** `last_observation_at` records when the physical or pipeline event occurred; `checked_at` records when Sentinel assessed it. Historical replay MUST filter by assessment time `<= replay_cutoff` so future evidence never leaks backward.
3. **Half-open UTC intervals `[start, end)`:** `UtcInterval(start, end)` requires `start < end` (UTC-aware). Membership is `start <= ts < end`, matching Radio Atlas's `[bucket_start, bucket_end)` analytics buckets (`app/analytics/anomalies/detection.py`) and avoiding double-counting across adjacent boundaries.
4. **Freshness boundaries, forecast feeds, and future timestamps:**
   - Freshness ALWAYS evaluates **observation / generation time**, NEVER a future forecast target time (specifically applies to `noaa:aurora_forecast`, which carries both an observation time and a forecast time).
   - `last_observation_at is None` -> `Freshness.UNKNOWN` (`reason_code = ReasonCode.MISSING_OBSERVATION_TIME`).
   - `age = (assessed_at - last_observation_at).total_seconds()`.
   - If `age < -policy.max_future_skew_seconds` -> `Freshness.UNKNOWN` (`reason_code = ReasonCode.FUTURE_OBSERVATION_TIME`). Future timestamps are never treated as `CURRENT`, and exceeding `max_future_skew_seconds` does **not** automatically set `Integrity.INVALID` unless the consumer's validator explicitly flags integrity. Per-source skew tolerance is configurable via `FreshnessPolicy.max_future_skew_seconds` (e.g. 10–30s for amateur PSK spots; 0–5s for NOAA).
   - If `-policy.max_future_skew_seconds <= age <= policy.max_age_seconds` -> `Freshness.CURRENT` (`reason_code = ReasonCode.OK`).
   - If `age > policy.max_age_seconds` -> `Freshness.STALE` (`reason_code = ReasonCode.STALE_OBSERVATION`).
5. **Assessment expiry / missed-heartbeat semantics:**
   - Because Radio Atlas's ingestion worker and API run in separate processes, a persisted row in `instrument_health_current` can become stale if the worker stops reporting.
   - `HeartbeatPolicy(max_heartbeat_age_seconds, max_future_skew_seconds=0.0, policy_version="1.0.0")` defines the maximum acceptable age of `checked_at`.
   - `evaluate_heartbeat(checked_at, policy, clock=...)` checks `heartbeat_age = (assessed_at - checked_at).total_seconds()`. If `heartbeat_age > max_heartbeat_age_seconds` (or `< -max_future_skew_seconds`), the assessment is expired (`ReasonCode.HEARTBEAT_EXPIRED`).
   - `apply_heartbeat_expiry(health, policy, clock=...)` projects an expired `InstrumentHealth` to a new frozen snapshot with `availability=Availability.UNKNOWN`, `freshness=Freshness.UNKNOWN`, `integrity=Integrity.UNKNOWN`, `error_code=ReasonCode.HEARTBEAT_EXPIRED.value`, and `ReasonCode.HEARTBEAT_EXPIRED.value` recorded in `reasons` (preserving original `checked_at`, `last_observation_at`, `last_success_at`, `attempts`, `latency_ms`, and `detail` as forensic evidence). Readers MUST NEVER serve expired green status.

### 5. Legacy Compatibility Boundary

- `sentinel.interfaces` (`FeedUnavailable`, `Status`, `HealthResult`, `HealthChecker`), `sentinel.monitor` (`HealthReport`, `default_feeds`, `run_health_checks`), `sentinel.retry` (`RetryPolicy`, `check_with_retry`), and `sentinel.feeds` remain intact with unchanged behavior for existing callers.
- `from_legacy_health_result(result, *, checked_at, ...)` converts a legacy `HealthResult` into an `InstrumentHealth` record:
  - `Status.HEALTHY` -> `Availability.REACHABLE`, `last_success_at = checked_at`
  - `Status.DOWN` -> `Availability.UNAVAILABLE`, `error_code = ReasonCode.FEED_UNAVAILABLE`
  - `freshness` is always `Freshness.UNKNOWN` and `integrity` is always `Integrity.UNKNOWN` because legacy `HealthResult` carries no structured observation timestamp or validation evidence.

## Examples (Verified Against Radio Atlas Scenarios)

1. **Reachable but stale NOAA solar wind (`noaa:solar_wind`):** `stage=PipelineStage.NORMALIZATION`, `availability=REACHABLE`, `freshness=STALE`, `integrity=VALID`, `reasons=("stale_observation",)`.
2. **PSK Reporter transport healthy, writes paused by `SpotStorageGuard` (`psk:mqtt_stream`):**
   - Transport record: `stage=PipelineStage.TRANSPORT`, `availability=REACHABLE`, `freshness=CURRENT`, `integrity=VALID`.
   - Storage guard / commit record: `stage=PipelineStage.STORAGE_GUARD`, `availability=UNAVAILABLE`, `error_code="storage_guard_paused"`, `reasons=("storage_guard_paused", ...)`.
3. **Quiet HF band on connected PSK stream (`psk:mqtt_stream`):** `stage=PipelineStage.TRANSPORT`, `availability=REACHABLE` (connected broker), `freshness=STALE` or `UNKNOWN`, `reasons=("quiet_stream", ...)` — quiet radio activity alone never marks transport `UNAVAILABLE`.
4. **Worker crash / missed heartbeat:** Stored row had `availability=REACHABLE` at `T0`; after `T0 + max_heartbeat_age_seconds`, `apply_heartbeat_expiry(...)` projects `availability=UNKNOWN`, `freshness=UNKNOWN`, `integrity=UNKNOWN`, `error_code="heartbeat_expired"`.
5. **Reachable with invalid payload (`giro-bc840` or malformed NOAA JSON):** `availability=REACHABLE`, `freshness=CURRENT`, `integrity=INVALID`, `reasons=("invalid_payload",)`.
