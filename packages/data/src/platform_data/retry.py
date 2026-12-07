"""Retry with exponential backoff and full jitter (spec 05 "Retries").

Only :data:`~platform_data.provider.RETRYABLE_KINDS` are retried. ``terms``,
``not_found`` and ``bad_data`` return on the first attempt. The default policy makes 3
attempts in total. Delay before retry ``n`` (n starts at 1) is
``uniform(0, min(max_delay, base_delay * 2**(n-1)))``. ``rng`` and ``sleep`` are
injectable for tests.
"""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from dataclasses import dataclass

from platform_data.provider import ProviderError
from platform_data.result import Err, Ok, Result


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    attempts: int = 3
    base_delay: float = 1.0
    max_delay: float = 30.0

    def __post_init__(self) -> None:
        if self.attempts < 1:
            raise ValueError("attempts must be at least 1")
        if self.base_delay < 0 or self.max_delay < 0:
            raise ValueError("delays must not be negative")

    def delay(self, retry_number: int, rng: random.Random) -> float:
        ceiling = min(self.max_delay, self.base_delay * (2 ** (retry_number - 1)))
        return rng.uniform(0.0, ceiling)


def call_with_retry[T](
    operation: Callable[[], Result[T, ProviderError]],
    policy: RetryPolicy | None = None,
    *,
    sleep: Callable[[float], None] = time.sleep,
    rng: random.Random | None = None,
) -> Result[T, ProviderError]:
    """Run ``operation``, retrying ``Err`` results whose error is retryable.

    Returns the first ``Ok``, the first non-retryable ``Err``, or the last ``Err`` once
    attempts are exhausted. Exceptions raised by ``operation`` propagate unchanged.
    """
    policy = policy or RetryPolicy()
    jitter = rng or random.Random()
    for attempt in range(1, policy.attempts + 1):
        result = operation()
        if isinstance(result, Ok):
            return result
        if not isinstance(result, Err) or not result.error.retryable:
            return result
        if attempt == policy.attempts:
            return result
        sleep(policy.delay(attempt, jitter))
    raise AssertionError("unreachable")  # pragma: no cover
