# Evaluator Composition Examples (`SEN-003-C` / #17)

Sentinel evaluates **availability**, **freshness**, and **integrity** independently and composes them into an immutable `InstrumentHealth` snapshot without introducing anomaly scoring or global coverage claims.

All three canonical scenarios below are executed verbatim as deterministic tests in `tests/test_evaluators.py`.

## 1. Reachable but Stale Observation

An upstream endpoint answered HTTP 200 (reachable) and passed schema validation (valid), but its newest measurement is 45 minutes old against a 15-minute cadence policy:

```python
from datetime import datetime, timedelta, timezone
from sentinel import (
    Availability,
    Freshness,
    FreshnessPolicy,
    Integrity,
    IntegrityEvidence,
    compose_instrument_health,
    evaluate_freshness,
    evaluate_integrity,
)

now = datetime(2026, 12, 23, 18, 0, tzinfo=timezone.utc)
obs_at = now - timedelta(minutes=45)
policy = FreshnessPolicy(max_age_seconds=900, policy_version="2026.1")

freshness = evaluate_freshness(obs_at, policy, clock=lambda: now)
integrity = evaluate_integrity(IntegrityEvidence(valid=True), policy_version="2026.1", clock=lambda: now)

health = compose_instrument_health(
    instrument_id="noaa-swpc-solar-wind",
    source="noaa-swpc",
    stage="normalization",
    availability=Availability.REACHABLE,
    checked_at=now,
    freshness_eval=freshness,
    integrity_eval=integrity,
    last_observation_at=obs_at,
    last_success_at=now,
    attempts=1,
)
assert health.availability is Availability.REACHABLE
assert health.freshness is Freshness.STALE
assert health.integrity is Integrity.VALID
assert health.policy_version == "2026.1"
```

## 2. Unavailable with Unknown Freshness and Unknown Integrity

The transport failed before any payload arrived; missing evidence stays `UNKNOWN` rather than inventing a stale or invalid status:

```python
freshness = evaluate_freshness(None, policy, clock=lambda: now)
integrity = evaluate_integrity(None, policy_version="2026.1", clock=lambda: now)

health = compose_instrument_health(
    instrument_id="psk-mqtt-stream",
    source="psk-reporter",
    stage="transport",
    availability=Availability.UNAVAILABLE,
    checked_at=now,
    freshness_eval=freshness,
    integrity_eval=integrity,
    attempts=3,
    error_code="feed_unavailable",
    detail="broker disconnected",
)
assert health.availability is Availability.UNAVAILABLE
assert health.freshness is Freshness.UNKNOWN
assert health.integrity is Integrity.UNKNOWN
```

## 3. Reachable with Invalid Payload

The endpoint responded quickly with a recent timestamp, but schema validation failed (`Integrity.INVALID`):

```python
obs_at = now - timedelta(seconds=30)
freshness = evaluate_freshness(obs_at, policy, clock=lambda: now)
integrity = evaluate_integrity(
    IntegrityEvidence(valid=False, reason_code="invalid_payload", detail="missing foF2 field"),
    policy_version="2026.1",
    clock=lambda: now,
)

health = compose_instrument_health(
    instrument_id="giro-bc840",
    source="giro",
    stage="normalization",
    availability=Availability.REACHABLE,
    checked_at=now,
    freshness_eval=freshness,
    integrity_eval=integrity,
    last_observation_at=obs_at,
    last_success_at=now,
    attempts=1,
)
assert health.availability is Availability.REACHABLE
assert health.freshness is Freshness.CURRENT
assert health.integrity is Integrity.INVALID
```
