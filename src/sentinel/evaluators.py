"""Pure, versioned freshness and integrity evaluators.

Evaluators are deterministic and side-effect free: they accept injected UTC
clocks and explicit evidence, never invent healthy statuses when evidence is
absent, and preserve independent dimensions when composed into
``InstrumentHealth``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime

from sentinel.contracts import (
    Availability,
    Freshness,
    InstrumentHealth,
    Integrity,
    PipelineStage,
    ReasonCode,
    UtcClock,
    ensure_utc,
    utc_now,
)


@dataclass(frozen=True, slots=True)
class FreshnessPolicy:
    """Versioned age threshold policy for evaluating observation freshness."""

    max_age_seconds: float
    max_future_skew_seconds: float = 0.0
    policy_version: str = "1.0.0"

    def __post_init__(self) -> None:
        if (
            isinstance(self.max_age_seconds, bool)
            or not isinstance(self.max_age_seconds, (int, float))
            or not math.isfinite(self.max_age_seconds)
            or self.max_age_seconds < 0
        ):
            raise ValueError("max_age_seconds must be a finite non-negative number")
        if (
            isinstance(self.max_future_skew_seconds, bool)
            or not isinstance(self.max_future_skew_seconds, (int, float))
            or not math.isfinite(self.max_future_skew_seconds)
            or self.max_future_skew_seconds < 0
        ):
            raise ValueError("max_future_skew_seconds must be a finite non-negative number")
        if not isinstance(self.policy_version, str) or not self.policy_version.strip():
            raise ValueError("policy_version must be a non-empty string")
        object.__setattr__(self, "max_age_seconds", float(self.max_age_seconds))
        object.__setattr__(self, "max_future_skew_seconds", float(self.max_future_skew_seconds))


@dataclass(frozen=True, slots=True)
class FreshnessEvaluation:
    """Result of evaluating observation freshness against a ``FreshnessPolicy``."""

    status: Freshness
    age_seconds: float | None
    reason_code: str
    detail: str
    policy_version: str
    assessed_at: datetime

    def __post_init__(self) -> None:
        object.__setattr__(self, "assessed_at", ensure_utc(self.assessed_at, field_name="assessed_at"))


@dataclass(frozen=True, slots=True)
class IntegrityEvidence:
    """Validation evidence supplied independently of connectivity."""

    valid: bool | None
    reason_code: str | None = None
    detail: str = ""

    def __post_init__(self) -> None:
        if self.valid is not None and not isinstance(self.valid, bool):
            raise TypeError("valid must be a bool or None")
        if self.reason_code is not None and (
            not isinstance(self.reason_code, str) or not self.reason_code.strip()
        ):
            raise ValueError("reason_code must be a non-empty string or None")
        if not isinstance(self.detail, str):
            raise TypeError("detail must be a string")


@dataclass(frozen=True, slots=True)
class IntegrityEvaluation:
    """Result of evaluating supplied payload/stage integrity evidence."""

    status: Integrity
    reason_code: str
    detail: str
    policy_version: str
    assessed_at: datetime

    def __post_init__(self) -> None:
        object.__setattr__(self, "assessed_at", ensure_utc(self.assessed_at, field_name="assessed_at"))


def evaluate_freshness(
    last_observation_at: datetime | None,
    policy: FreshnessPolicy,
    *,
    clock: UtcClock = utc_now,
) -> FreshnessEvaluation:
    """Evaluate observation recency using ``policy`` and an injected UTC clock.

    - ``None`` timestamp -> ``Freshness.UNKNOWN`` (``missing_observation_time``)
    - Timestamp ahead of ``assessed_at`` beyond ``max_future_skew_seconds``
      -> ``Freshness.UNKNOWN`` (``future_observation_time``)
    - ``age_seconds <= max_age_seconds`` -> ``Freshness.CURRENT`` (``ok``)
    - ``age_seconds > max_age_seconds`` -> ``Freshness.STALE`` (``stale_observation``)
    """
    assessed_at = ensure_utc(clock(), field_name="assessed_at")

    if last_observation_at is None:
        return FreshnessEvaluation(
            status=Freshness.UNKNOWN,
            age_seconds=None,
            reason_code=ReasonCode.MISSING_OBSERVATION_TIME.value,
            detail="no observation timestamp available",
            policy_version=policy.policy_version,
            assessed_at=assessed_at,
        )

    obs_utc = ensure_utc(last_observation_at, field_name="last_observation_at")
    age_seconds = (assessed_at - obs_utc).total_seconds()

    if age_seconds < -policy.max_future_skew_seconds:
        return FreshnessEvaluation(
            status=Freshness.UNKNOWN,
            age_seconds=age_seconds,
            reason_code=ReasonCode.FUTURE_OBSERVATION_TIME.value,
            detail=(
                f"observation timestamp is {-age_seconds:.3f}s in the future "
                f"(allowed skew {policy.max_future_skew_seconds:.3f}s)"
            ),
            policy_version=policy.policy_version,
            assessed_at=assessed_at,
        )

    if age_seconds <= policy.max_age_seconds:
        return FreshnessEvaluation(
            status=Freshness.CURRENT,
            age_seconds=age_seconds,
            reason_code=ReasonCode.OK.value,
            detail=f"observation age {age_seconds:.3f}s within {policy.max_age_seconds:.3f}s limit",
            policy_version=policy.policy_version,
            assessed_at=assessed_at,
        )

    return FreshnessEvaluation(
        status=Freshness.STALE,
        age_seconds=age_seconds,
        reason_code=ReasonCode.STALE_OBSERVATION.value,
        detail=f"observation age {age_seconds:.3f}s exceeds {policy.max_age_seconds:.3f}s limit",
        policy_version=policy.policy_version,
        assessed_at=assessed_at,
    )


def evaluate_integrity(
    evidence: IntegrityEvidence | None,
    *,
    policy_version: str = "1.0.0",
    clock: UtcClock = utc_now,
) -> IntegrityEvaluation:
    """Evaluate validation evidence independently of connectivity.

    - Absent evidence (``None`` or ``evidence.valid is None``) -> ``Integrity.UNKNOWN``
    - ``evidence.valid is True`` -> ``Integrity.VALID``
    - ``evidence.valid is False`` -> ``Integrity.INVALID``
    """
    if not isinstance(policy_version, str) or not policy_version.strip():
        raise ValueError("policy_version must be a non-empty string")
    assessed_at = ensure_utc(clock(), field_name="assessed_at")

    if evidence is None or evidence.valid is None:
        return IntegrityEvaluation(
            status=Integrity.UNKNOWN,
            reason_code=(
                evidence.reason_code
                if evidence is not None and evidence.reason_code is not None
                else ReasonCode.VALIDATION_ABSENT.value
            ),
            detail=(
                evidence.detail
                if evidence is not None and evidence.detail
                else "no integrity validation evidence supplied"
            ),
            policy_version=policy_version,
            assessed_at=assessed_at,
        )

    if evidence.valid:
        return IntegrityEvaluation(
            status=Integrity.VALID,
            reason_code=evidence.reason_code or ReasonCode.OK.value,
            detail=evidence.detail or "payload validation passed",
            policy_version=policy_version,
            assessed_at=assessed_at,
        )

    return IntegrityEvaluation(
        status=Integrity.INVALID,
        reason_code=evidence.reason_code or ReasonCode.INVALID_PAYLOAD.value,
        detail=evidence.detail or "payload validation failed",
        policy_version=policy_version,
        assessed_at=assessed_at,
    )


@dataclass(frozen=True, slots=True)
class HeartbeatPolicy:
    """Versioned TTL policy for detecting expired worker/API health assessments."""

    max_heartbeat_age_seconds: float
    max_future_skew_seconds: float = 0.0
    policy_version: str = "1.0.0"

    def __post_init__(self) -> None:
        if (
            isinstance(self.max_heartbeat_age_seconds, bool)
            or not isinstance(self.max_heartbeat_age_seconds, (int, float))
            or not math.isfinite(self.max_heartbeat_age_seconds)
            or self.max_heartbeat_age_seconds < 0
        ):
            raise ValueError("max_heartbeat_age_seconds must be a finite non-negative number")
        if (
            isinstance(self.max_future_skew_seconds, bool)
            or not isinstance(self.max_future_skew_seconds, (int, float))
            or not math.isfinite(self.max_future_skew_seconds)
            or self.max_future_skew_seconds < 0
        ):
            raise ValueError("max_future_skew_seconds must be a finite non-negative number")
        if not isinstance(self.policy_version, str) or not self.policy_version.strip():
            raise ValueError("policy_version must be a non-empty string")
        object.__setattr__(self, "max_heartbeat_age_seconds", float(self.max_heartbeat_age_seconds))
        object.__setattr__(self, "max_future_skew_seconds", float(self.max_future_skew_seconds))


@dataclass(frozen=True, slots=True)
class HeartbeatEvaluation:
    """Result of evaluating whether an assessment's ``checked_at`` heartbeat has expired."""

    expired: bool
    heartbeat_age_seconds: float
    reason_code: str
    detail: str
    policy_version: str
    assessed_at: datetime

    def __post_init__(self) -> None:
        object.__setattr__(self, "assessed_at", ensure_utc(self.assessed_at, field_name="assessed_at"))


def evaluate_heartbeat(
    checked_at: datetime,
    policy: HeartbeatPolicy,
    *,
    clock: UtcClock = utc_now,
) -> HeartbeatEvaluation:
    """Evaluate whether a persisted health assessment has expired.

    - ``heartbeat_age < -max_future_skew_seconds`` -> expired (``heartbeat_expired``)
    - ``heartbeat_age <= max_heartbeat_age_seconds`` -> active (``ok``)
    - ``heartbeat_age > max_heartbeat_age_seconds`` -> expired (``heartbeat_expired``)
    """
    assessed_at = ensure_utc(clock(), field_name="assessed_at")
    checked_utc = ensure_utc(checked_at, field_name="checked_at")
    age_seconds = (assessed_at - checked_utc).total_seconds()

    if age_seconds < -policy.max_future_skew_seconds:
        return HeartbeatEvaluation(
            expired=True,
            heartbeat_age_seconds=age_seconds,
            reason_code=ReasonCode.HEARTBEAT_EXPIRED.value,
            detail=(
                f"heartbeat timestamp is {-age_seconds:.3f}s in the future "
                f"(allowed skew {policy.max_future_skew_seconds:.3f}s)"
            ),
            policy_version=policy.policy_version,
            assessed_at=assessed_at,
        )

    if age_seconds <= policy.max_heartbeat_age_seconds:
        return HeartbeatEvaluation(
            expired=False,
            heartbeat_age_seconds=age_seconds,
            reason_code=ReasonCode.OK.value,
            detail=f"heartbeat age {age_seconds:.3f}s within {policy.max_heartbeat_age_seconds:.3f}s limit",
            policy_version=policy.policy_version,
            assessed_at=assessed_at,
        )

    return HeartbeatEvaluation(
        expired=True,
        heartbeat_age_seconds=age_seconds,
        reason_code=ReasonCode.HEARTBEAT_EXPIRED.value,
        detail=(
            f"heartbeat age {age_seconds:.3f}s exceeds "
            f"{policy.max_heartbeat_age_seconds:.3f}s limit"
        ),
        policy_version=policy.policy_version,
        assessed_at=assessed_at,
    )


def apply_heartbeat_expiry(
    health: InstrumentHealth,
    policy: HeartbeatPolicy,
    *,
    clock: UtcClock = utc_now,
) -> InstrumentHealth:
    """Project an ``InstrumentHealth`` snapshot under a ``HeartbeatPolicy``.

    If ``health.checked_at`` is within the heartbeat TTL, returns ``health``
    unchanged. If expired, returns a new frozen ``InstrumentHealth`` whose
    availability, freshness, and integrity are degraded to ``UNKNOWN`` with
    ``ReasonCode.HEARTBEAT_EXPIRED``, while preserving original forensic
    timestamps (``checked_at``, ``last_observation_at``, ``last_success_at``).
    """
    evaluation = evaluate_heartbeat(health.checked_at, policy, clock=clock)
    if not evaluation.expired:
        return health

    reasons = tuple(dict.fromkeys((*health.reasons, ReasonCode.HEARTBEAT_EXPIRED.value)))
    return InstrumentHealth(
        instrument_id=health.instrument_id,
        source=health.source,
        stage=health.stage,
        checked_at=health.checked_at,
        last_observation_at=health.last_observation_at,
        last_success_at=health.last_success_at,
        availability=Availability.UNKNOWN,
        freshness=Freshness.UNKNOWN,
        integrity=Integrity.UNKNOWN,
        attempts=health.attempts,
        latency_ms=health.latency_ms,
        error_code=ReasonCode.HEARTBEAT_EXPIRED.value,
        detail=health.detail or evaluation.detail,
        policy_version=health.policy_version,
        reasons=reasons,
    )


def compose_instrument_health(
    *,
    instrument_id: str,
    source: str,
    stage: PipelineStage | str,
    availability: Availability,
    checked_at: datetime,
    freshness_eval: FreshnessEvaluation | None = None,
    integrity_eval: IntegrityEvaluation | None = None,
    last_observation_at: datetime | None = None,
    last_success_at: datetime | None = None,
    attempts: int = 0,
    latency_ms: float | None = None,
    error_code: str | None = None,
    detail: str = "",
    policy_version: str | None = None,
) -> InstrumentHealth:
    """Compose independent availability, freshness, and integrity assessments.

    Each dimension keeps its own status and reason code; a reachable feed may
    still be ``STALE`` or ``INVALID``, and an unavailable feed with missing
    evidence preserves ``Freshness.UNKNOWN`` and ``Integrity.UNKNOWN``.
    """
    freshness = freshness_eval.status if freshness_eval is not None else Freshness.UNKNOWN
    integrity = integrity_eval.status if integrity_eval is not None else Integrity.UNKNOWN

    resolved_policy_version = (
        policy_version
        or (freshness_eval.policy_version if freshness_eval is not None else None)
        or (integrity_eval.policy_version if integrity_eval is not None else None)
        or "1.0.0"
    )

    reasons: list[str] = []
    if error_code and error_code != ReasonCode.OK.value:
        reasons.append(error_code)
    elif availability is Availability.UNAVAILABLE:
        reasons.append(ReasonCode.FEED_UNAVAILABLE.value)

    if freshness_eval is not None:
        if freshness_eval.reason_code != ReasonCode.OK.value:
            reasons.append(freshness_eval.reason_code)
    else:
        reasons.append(ReasonCode.MISSING_OBSERVATION_TIME.value)

    if integrity_eval is not None:
        if integrity_eval.reason_code != ReasonCode.OK.value:
            reasons.append(integrity_eval.reason_code)
    else:
        reasons.append(ReasonCode.VALIDATION_ABSENT.value)

    deduped_reasons = tuple(dict.fromkeys(reasons))

    resolved_error_code = error_code
    if resolved_error_code is None and deduped_reasons:
        resolved_error_code = deduped_reasons[0]

    return InstrumentHealth(
        instrument_id=instrument_id,
        source=source,
        stage=stage,
        checked_at=checked_at,
        last_observation_at=last_observation_at,
        last_success_at=last_success_at,
        availability=availability,
        freshness=freshness,
        integrity=integrity,
        attempts=attempts,
        latency_ms=latency_ms,
        error_code=resolved_error_code,
        detail=detail,
        policy_version=resolved_policy_version,
        reasons=deduped_reasons,
    )
