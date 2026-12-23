# ADR 0002: Retry Policy Hardening and Package Compatibility (`DISC-004-B` / #6)

- **Status:** Proposed for P0 Gate (`DISC-004`) / Implemented in P1 (`SEN-002`, `SEN-005`)
- **Related Issues:** `#4`, `#6`, `#10`, `#11`, `#12`, `#13`, `#22`, `#23`, `#24`

## Context

`src/sentinel/retry.py` currently validates only `max_attempts >= 1` and `0 <= jitter < 1`. It does not reject NaN/infinite/negative delays, invalid multipliers, or non-positive timeouts; jitter can push a computed delay above `max_delay`; large retry indices can overflow `multiplier ** (retry_number - 1)`; and there is no total execution budget across attempts + backoff sleeps.

## Decision

### 1. Retry Parameter Validation

`RetryPolicy.__post_init__` enforces strict, deterministic validation while preserving existing default field values (`max_attempts=3`, `base_delay=0.1`, `multiplier=2.0`, `max_delay=2.0`, `jitter=0.1`, `attempt_timeout=1.0`, `total_timeout=None`):

- `max_attempts`: must be an `int` (not `bool`) and `>= 1`.
- `base_delay`: must be finite and `>= 0.0`.
- `multiplier`: must be finite and `>= 1.0`.
- `max_delay`: must be finite and `>= 0.0`.
- `jitter`: must be finite and `0.0 <= jitter < 1.0`.
- `attempt_timeout`: must be finite and `> 0.0`.
- `total_timeout`: optional `float | None = None`; when provided, must be finite and `> 0.0`.

### 2. Overflow-Safe Backoff and Post-Jitter Ceiling

`RetryPolicy.delay_for(retry_number, rng)`:

- Requires `retry_number >= 1` (int, not bool).
- Computes base backoff without floating-point overflow by handling `base_delay == 0`, `max_delay == 0`, `multiplier == 1`, or exponent overflow cleanly so `raw_delay` is always finite and `<= max_delay`.
- Applies uniform multiplicative jitter in `[1 - jitter, 1 + jitter]` when `jitter > 0`.
- **Caps actual delay after jitter** to `[0.0, max_delay]`: `min(max(jittered, 0.0), self.max_delay)`. Every returned delay is guaranteed finite and `0.0 <= delay <= max_delay`.

### 3. Total Retry Budget Semantics

- `check_with_retry` and `run_health_checks` accept an injectable monotonic `clock: Clock = time.monotonic` alongside `sleep` and `rng`.
- When `policy.total_timeout is None` (default): legacy unbounded-total behavior is preserved exactly; each attempt gets `policy.attempt_timeout`, and up to `max_attempts` are executed.
- When `policy.total_timeout` is set:
  - Record `deadline = clock() + policy.total_timeout` before attempt 1.
  - Before each attempt: compute `remaining = deadline - clock()`. If `remaining <= 0`, stop immediately without starting a new attempt and return `Status.DOWN` with the last error (or a budget-exhausted message if no attempt could start).
  - Run the attempt under `asyncio.timeout(min(policy.attempt_timeout, remaining))`.
  - After a failed attempt (when `attempt < policy.max_attempts`): compute `remaining = deadline - clock()`. If `remaining <= 0`, return `Status.DOWN` immediately without sleeping. Otherwise compute `delay = policy.delay_for(attempt, rng)`. If `delay >= remaining` (sleeping would leave zero time for the next attempt), return `Status.DOWN` immediately without wasting a sleep that cannot lead to a retry. Otherwise `await sleep(delay)` and re-check `deadline - clock() > 0` before starting the next attempt.
  - Never sleep after the final attempt.

### 4. Cancellation, Sibling Isolation, and Unexpected Errors

- `FeedUnavailable` and `TimeoutError` are expected failure modes: they increment attempt counts, trigger retries within budget, and terminate as `Status.DOWN` without cancelling sibling tasks in `asyncio.TaskGroup`.
- `asyncio.CancelledError` is NEVER caught or converted to `Status.DOWN`; it propagates cleanly out of both check execution and backoff sleep.
- Unexpected exceptions (e.g., `ValueError`, `RuntimeError`, `TypeError`) are programming bugs: they are NEVER swallowed by `check_with_retry` and cause `run_health_checks`'s `asyncio.TaskGroup` to cancel siblings and surface an `ExceptionGroup`.
- Empty checker sequence (`run_health_checks([])`) returns `HealthReport(results=())` with `healthy is True` and `down == ()`.
- Result ordering always matches input `checkers` order regardless of completion order.

### 5. Package Distribution & Compatibility

- Build backend remains Hatchling (`pyproject.toml`) with zero runtime dependencies (`dependencies = []`) and Python `>=3.11`.
- Distribute prereleases to Radio Atlas development via immutable wheel / sdist artifacts or pinned git commit SHA + verified SHA-256 checksums.
- Do not silently break `0.1.0` imports (`sentinel.interfaces`, `sentinel.feeds`, `sentinel.retry`, `sentinel.monitor`).
