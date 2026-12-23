"""Tests for pure freshness and integrity evaluators and composition examples."""

from datetime import datetime, timedelta, timezone

import pytest

from sentinel.contracts import Availability, Freshness, Integrity, ReasonCode
from sentinel.evaluators import (
    FreshnessPolicy,
    IntegrityEvidence,
    compose_instrument_health,
    evaluate_freshness,
    evaluate_integrity,
)

BASE_NOW = datetime(2026, 12, 23, 18, 0, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    ("obs_offset_seconds", "max_age", "max_skew", "expected_status", "expected_reason"),
    [
        (None, 300.0, 0.0, Freshness.UNKNOWN, ReasonCode.MISSING_OBSERVATION_TIME.value),
        (0.0, 300.0, 0.0, Freshness.CURRENT, ReasonCode.OK.value),
        (-300.0, 300.0, 0.0, Freshness.CURRENT, ReasonCode.OK.value),
        (-300.001, 300.0, 0.0, Freshness.STALE, ReasonCode.STALE_OBSERVATION.value),
        (0.001, 300.0, 0.0, Freshness.UNKNOWN, ReasonCode.FUTURE_OBSERVATION_TIME.value),
        (5.0, 300.0, 5.0, Freshness.CURRENT, ReasonCode.OK.value),
        (5.001, 300.0, 5.0, Freshness.UNKNOWN, ReasonCode.FUTURE_OBSERVATION_TIME.value),
    ],
)
def test_evaluate_freshness_boundaries(
    obs_offset_seconds: float | None,
    max_age: float,
    max_skew: float,
    expected_status: Freshness,
    expected_reason: str,
) -> None:
    policy = FreshnessPolicy(
        max_age_seconds=max_age,
        max_future_skew_seconds=max_skew,
        policy_version="2026.1",
    )
    obs = None if obs_offset_seconds is None else BASE_NOW + timedelta(seconds=obs_offset_seconds)
    result = evaluate_freshness(obs, policy, clock=lambda: BASE_NOW)

    assert result.status is expected_status
    assert result.reason_code == expected_reason
    assert result.policy_version == "2026.1"
    assert result.assessed_at == BASE_NOW


def test_evaluate_freshness_normalizes_timezone_and_rejects_naive() -> None:
    policy = FreshnessPolicy(max_age_seconds=600.0)
    minus_five = timezone(timedelta(hours=-5))
    obs_est = datetime(2026, 12, 23, 12, 55, 0, tzinfo=minus_five)  # 17:55 UTC (age = 300s)

    result = evaluate_freshness(obs_est, policy, clock=lambda: BASE_NOW)
    assert result.status is Freshness.CURRENT
    assert result.age_seconds == pytest.approx(300.0)

    with pytest.raises(ValueError, match="timezone-aware"):
        evaluate_freshness(datetime(2026, 12, 23, 17, 55, 0), policy, clock=lambda: BASE_NOW)


@pytest.mark.parametrize(
    ("evidence", "expected_status", "expected_reason"),
    [
        (None, Integrity.UNKNOWN, ReasonCode.VALIDATION_ABSENT.value),
        (IntegrityEvidence(valid=None), Integrity.UNKNOWN, ReasonCode.VALIDATION_ABSENT.value),
        (
            IntegrityEvidence(valid=None, reason_code="validator_skipped"),
            Integrity.UNKNOWN,
            "validator_skipped",
        ),
        (IntegrityEvidence(valid=True), Integrity.VALID, ReasonCode.OK.value),
        (IntegrityEvidence(valid=False), Integrity.INVALID, ReasonCode.INVALID_PAYLOAD.value),
        (
            IntegrityEvidence(valid=False, reason_code="schema_mismatch", detail="missing Kp"),
            Integrity.INVALID,
            "schema_mismatch",
        ),
    ],
)
def test_evaluate_integrity_table(
    evidence: IntegrityEvidence | None,
    expected_status: Integrity,
    expected_reason: str,
) -> None:
    result = evaluate_integrity(evidence, policy_version="2026.1", clock=lambda: BASE_NOW)
    assert result.status is expected_status
    assert result.reason_code == expected_reason
    assert result.policy_version == "2026.1"
    assert result.assessed_at == BASE_NOW


def test_composition_example_reachable_stale() -> None:
    obs_at = BASE_NOW - timedelta(minutes=45)
    policy = FreshnessPolicy(max_age_seconds=900, policy_version="2026.1")

    freshness = evaluate_freshness(obs_at, policy, clock=lambda: BASE_NOW)
    integrity = evaluate_integrity(IntegrityEvidence(valid=True), policy_version="2026.1", clock=lambda: BASE_NOW)

    health = compose_instrument_health(
        instrument_id="noaa-swpc-solar-wind",
        source="noaa-swpc",
        stage="normalization",
        availability=Availability.REACHABLE,
        checked_at=BASE_NOW,
        freshness_eval=freshness,
        integrity_eval=integrity,
        last_observation_at=obs_at,
        last_success_at=BASE_NOW,
        attempts=1,
    )
    assert health.availability is Availability.REACHABLE
    assert health.freshness is Freshness.STALE
    assert health.integrity is Integrity.VALID
    assert health.policy_version == "2026.1"
    assert health.reasons == (ReasonCode.STALE_OBSERVATION.value,)


def test_composition_example_unavailable_unknown() -> None:
    policy = FreshnessPolicy(max_age_seconds=900, policy_version="2026.1")
    freshness = evaluate_freshness(None, policy, clock=lambda: BASE_NOW)
    integrity = evaluate_integrity(None, policy_version="2026.1", clock=lambda: BASE_NOW)

    health = compose_instrument_health(
        instrument_id="psk-mqtt-stream",
        source="psk-reporter",
        stage="transport",
        availability=Availability.UNAVAILABLE,
        checked_at=BASE_NOW,
        freshness_eval=freshness,
        integrity_eval=integrity,
        attempts=3,
        error_code=ReasonCode.FEED_UNAVAILABLE.value,
        detail="broker disconnected",
    )
    assert health.availability is Availability.UNAVAILABLE
    assert health.freshness is Freshness.UNKNOWN
    assert health.integrity is Integrity.UNKNOWN
    assert health.reasons == (
        ReasonCode.FEED_UNAVAILABLE.value,
        ReasonCode.MISSING_OBSERVATION_TIME.value,
        ReasonCode.VALIDATION_ABSENT.value,
    )


def test_composition_example_reachable_invalid() -> None:
    obs_at = BASE_NOW - timedelta(seconds=30)
    policy = FreshnessPolicy(max_age_seconds=900, policy_version="2026.1")
    freshness = evaluate_freshness(obs_at, policy, clock=lambda: BASE_NOW)
    integrity = evaluate_integrity(
        IntegrityEvidence(valid=False, reason_code=ReasonCode.INVALID_PAYLOAD.value, detail="missing foF2"),
        policy_version="2026.1",
        clock=lambda: BASE_NOW,
    )

    health = compose_instrument_health(
        instrument_id="giro-bc840",
        source="giro",
        stage="normalization",
        availability=Availability.REACHABLE,
        checked_at=BASE_NOW,
        freshness_eval=freshness,
        integrity_eval=integrity,
        last_observation_at=obs_at,
        last_success_at=BASE_NOW,
        attempts=1,
    )
    assert health.availability is Availability.REACHABLE
    assert health.freshness is Freshness.CURRENT
    assert health.integrity is Integrity.INVALID
    assert health.reasons == (ReasonCode.INVALID_PAYLOAD.value,)
