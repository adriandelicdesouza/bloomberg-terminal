"""A small typed result for the public provider boundary (spec 05: ``fetch -> Result``).

Use :class:`Ok` for a value and :class:`Err` for a failure. Adapters may raise
internally, but must convert to ``Err`` before returning from a public method. Both
classes are frozen and carry no behaviour beyond the helpers below.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Ok[T]:
    """A successful result holding ``value``."""

    value: T


@dataclass(frozen=True, slots=True)
class Err[E]:
    """A failed result holding ``error``."""

    error: E


type Result[T, E] = Ok[T] | Err[E]


def is_ok[T, E](result: Result[T, E]) -> bool:
    """True when ``result`` is an :class:`Ok`."""
    return isinstance(result, Ok)


def is_err[T, E](result: Result[T, E]) -> bool:
    """True when ``result`` is an :class:`Err`."""
    return isinstance(result, Err)


def unwrap[T, E](result: Result[T, E]) -> T:
    """Return the value of an :class:`Ok`.

    Raises the error itself when it is an exception, and ``RuntimeError`` otherwise.
    Use this only where a failure is a programming error or is already handled.
    """
    if isinstance(result, Ok):
        return result.value
    if isinstance(result.error, BaseException):
        raise result.error
    raise RuntimeError(f"unwrap called on Err: {result.error!r}")


def unwrap_err[T, E](result: Result[T, E]) -> E:
    """Return the error of an :class:`Err`. Raises ``ValueError`` on an :class:`Ok`."""
    if isinstance(result, Err):
        return result.error
    raise ValueError("unwrap_err called on Ok")
