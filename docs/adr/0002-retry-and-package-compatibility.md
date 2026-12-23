# ADR 0002: Retry Policy Hardening and Package Compatibility (`DISC-004-B` / #6)

- **Status:** Accepted for `DISC-004-B` (#6); ready for cross-repo P0 Gate (`#4`, `solaranoir/radio-atlas#249`)
- **Related Issues:** `#4`, `#6`, `#10`, `#11`, `#12`, `#13`, `#22`, `#23`, `#24`, `solaranoir/radio-atlas#250`

## Context

`src/sentinel/retry.py` in `0.1.0` validated only `max_attempts >= 1` and `0 <= jitter < 1`. It did not reject NaN/infinite/negative delays, invalid multipliers, or non-positive timeouts; jitter could push a computed delay above `max_delay`; large retry indices could overflow `multiplier ** (retry_number - 1)`; and there was no total execution budget across attempts + backoff sleeps.

Cross-checking against Radio Atlas's `backend/app/ingestion/resilience.py` (`retry_async`, `CircuitBreaker`, `DeadLetterQueue`, `run_resilient_job`) confirmed how Sentinel's retry boundary and distribution method should integrate without destabilizing existing ingestion resilience.

## Decision

### 1. Retry Parameter Validation

`RetryPolicy.__post_init__` enforces strict, deterministic validation while preserving existing `0.1.0` default field values (`max_attempts=3`, `base_delay=0.1`, `multiplier=2.0`, `max_delay=2.0`, `jitter=0.1`, `attempt_timeout=1.0`, `total_timeout=None`):

- `max_attempts`: must be an `int` (not `bool`) and `>= 1`.
- `base_delay`: must be finite and `>= 0.0`.
- `multiplier`: must be finite and `>= 1.0`.
- `max_delay`: must be finite and `>= 0.0`.
- `jitter`: must be finite and `0.0 <= jitter < 1.0`.
- `attempt_timeout`: must be finite and `> 0.0`.
- `total_timeout`: optional `float | None = None`; when provided, must be finite and `> 0.0`.

### 2. Overflow-Safe Backoff and Post-Jitter Ceiling

`RetryPolicy.delay_for(retry_number, rng)`:

- Requires `retry_number >= 1` (`int`, not `bool`).
- Computes base backoff without floating-point overflow by handling `base_delay == 0`, `max_delay == 0`, `multiplier == 1`, or exponent overflow cleanly so `raw_delay` is always finite and `<= max_delay`.
- Applies uniform multiplicative jitter in `[1 - jitter, 1 + jitter]` when `jitter > 0`.
- **Caps actual delay after jitter** to `[0.0, max_delay]`: `min(max(jittered, 0.0), self.max_delay)`. Every returned delay is guaranteed finite and `0.0 <= delay <= max_delay`.

### 3. Total Retry Budget Semantics

- `check_with_retry` and `run_health_checks` accept an injectable monotonic `clock: Clock = time.monotonic` alongside `sleep` and `rng`.
- When `policy.total_timeout is None` (default): legacy `0.1.0` unbounded-total behavior is preserved exactly; each attempt gets `policy.attempt_timeout`, and up to `max_attempts` are executed.
- **Consumer caveat (`total_timeout`):** Any scheduled Radio Atlas worker check using `RetryPolicy` MUST explicitly set `total_timeout` so repeated slow timeouts cannot overrun a schedule window.
- When `policy.total_timeout` is set:
  - Record `deadline = clock() + policy.total_timeout` before attempt 1.
  - Before each attempt: compute `remaining = deadline - clock()`. If `remaining <= 0`, stop immediately without starting a new attempt and return `Status.DOWN` with the last error (or a budget-exhausted message if no attempt could start).
  - Run the attempt under `asyncio.timeout(min(policy.attempt_timeout, remaining))`.
  - After a failed attempt (when `attempt < policy.max_attempts`): compute `remaining = deadline - clock()`. If `remaining <= 0` or `delay >= remaining` (sleeping would leave zero time for another attempt), return `Status.DOWN` immediately without wasting a sleep. Otherwise `await sleep(delay)` and re-check `deadline - clock() > 0` before starting the next attempt.
  - Under a tight `total_timeout`, `HealthResult.attempts` may therefore be `< max_attempts` with `"total retry budget exhausted"` in `detail`.
  - Never sleep after the final attempt.

### 4. Cancellation, Sibling Isolation, Unexpected Errors, and Empty Checker Sets

- `FeedUnavailable` and `TimeoutError` are expected failure modes: they increment attempt counts, trigger retries within budget, and terminate as `Status.DOWN` without cancelling sibling tasks in `asyncio.TaskGroup`.
- `asyncio.CancelledError` is NEVER caught or converted to `Status.DOWN`; it propagates cleanly out of both check execution and backoff sleep so worker shutdowns remain responsive.
- Unexpected exceptions (e.g., `ValueError`, `RuntimeError`, `TypeError`) are programming bugs: they are NEVER swallowed by `check_with_retry` and cause `run_health_checks`'s `asyncio.TaskGroup` to cancel siblings and surface an `ExceptionGroup`.
- **Consumer caveat (error mapping):** Radio Atlas adapters invoking Sentinel health checks MUST map expected transport/HTTP/broker failures to `FeedUnavailable` (or `TimeoutError`); unmapped errors will cancel sibling checks and surface as `ExceptionGroup`.
- **Empty checker set (`run_health_checks([])`):** Returns `HealthReport(results=())` with `healthy is True` and `down == ()` to preserve `0.1.0` backwards compatibility (`all(...)` on an empty tuple is vacuously `True`).
- **Consumer caveat (empty reports):** Because ADR 0001 treats absent evidence as `UNKNOWN` rather than healthy, Radio Atlas and structured consumers MUST check `bool(report.results)` or consume `InstrumentHealth` rather than treating an empty `HealthReport` as proof of system health.
- Result ordering always matches input `checkers` order regardless of completion order.

### 5. Radio Atlas Resilience Boundary (P1–P2)

- Radio Atlas's existing `backend/app/ingestion/resilience.py` (`retry_async`, `CircuitBreaker`, `DeadLetterQueue`, `run_resilient_job`) catches any `Exception` (except `CancelledError`), records breaker failures/dead letters, and returns `None`.
- **Decision:** Keep Radio Atlas's ingestion retry and circuit-breaker implementation untouched during P1 and P2. Sentinel's `RetryPolicy` is used strictly for Sentinel health checks. Extracting a shared generic retry primitive is explicitly deferred until dedicated parity tests prove identical exception, cancellation, and circuit-breaker semantics.

### 6. Immutable Package Distribution & Compatibility (`#24`, `radio-atlas#250`)

- Build backend remains Hatchling (`pyproject.toml`) with zero runtime dependencies (`dependencies = []`) and Python `>=3.11`.
- **Approved distribution method (Option A — Immutable GitHub Release + Pinned Reference):**
  1. After human sign-off of P0 (`#4`, `radio-atlas#249`), bump version and tag an immutable prerelease on GitHub (e.g. `v0.2.0a1`) attaching the reproducible Hatchling `.whl` and its SHA-256 checksum.
  2. Pin `ionosphere-sentinel` in Radio Atlas development (`solaranoir/radio-atlas#250`) via an immutable git commit SHA / tag reference (`ionosphere-sentinel @ git+https://github.com/solaranoir/ionosphere-sentinel.git@<commit-or-tag>`) or the release wheel URL + verified SHA-256 hash. No external package registry is required for P1–P2.
- Do not silently break `0.1.0` imports (`sentinel.interfaces`, `sentinel.feeds`, `sentinel.retry`, `sentinel.monitor`).
