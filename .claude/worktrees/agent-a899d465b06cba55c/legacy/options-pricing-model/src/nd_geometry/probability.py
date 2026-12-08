from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.stats import norm

from .analysis import evaluate_rows
from .model import Model


@dataclass(frozen=True)
class RiskEvent:
    """A risk that occurs with some probability and, when it occurs, sets an input.

    When it does not occur, the input takes the `quiet` value. Severity is drawn
    uniformly from [low, high] when it does occur.
    """

    input_name: str
    probability: float
    low: float
    high: float
    quiet: float = 0.0
    severities: tuple[float, ...] | None = None

    def __post_init__(self) -> None:
        if not 0.0 <= self.probability <= 1.0:
            raise ValueError("probability must be between 0 and 1")
        if not self.low <= self.high:
            raise ValueError("event low must be <= high")
        if self.severities is not None:
            if not self.severities:
                raise ValueError("severities must not be empty")
            if not all(self.low <= value <= self.high for value in self.severities):
                raise ValueError("every historical severity must lie within [low, high]")

    @classmethod
    def from_history(
        cls,
        input_name: str,
        probability: float,
        severities: tuple[float, ...],
        quiet: float = 0.0,
    ) -> RiskEvent:
        """Build an event whose severity is resampled from observed sizes."""
        return cls(
            input_name=input_name,
            probability=probability,
            low=min(severities),
            high=max(severities),
            quiet=quiet,
            severities=tuple(severities),
        )


@dataclass(frozen=True)
class MonteCarloResult:
    """Joint draws of model inputs and outputs, with which risk events occurred."""

    model: Model
    events: tuple[RiskEvent, ...]
    inputs: np.ndarray
    outputs: np.ndarray
    occurred: np.ndarray
    seed: int

    def quantiles(
        self, output: str, quantiles: tuple[float, ...] = (0.1, 0.5, 0.9)
    ) -> dict[float, float]:
        """Return quantiles of one output across all draws."""
        column = self.outputs[:, self.model.output_names.index(output)]
        return {q: float(np.quantile(column, q)) for q in quantiles}

    def event_frequencies(self) -> dict[str, float]:
        """Return the share of draws in which each event occurred."""
        return {
            event.input_name: float(self.occurred[:, index].mean())
            for index, event in enumerate(self.events)
        }


def _sample_occurrence(
    rng: np.random.Generator,
    events: tuple[RiskEvent, ...],
    draws: int,
    correlation: np.ndarray | None,
) -> np.ndarray:
    """Return an (draws, events) boolean array of which events occurred.

    Without a correlation matrix, events are independent. With one, a Gaussian
    copula links them: latent normals with that correlation are thresholded at
    each event's probability, so every marginal probability is preserved exactly.
    """
    count = len(events)
    if count == 0:
        return np.zeros((draws, 0), dtype=bool)
    if correlation is None:
        return np.column_stack([rng.uniform(size=draws) < event.probability for event in events])

    matrix = np.asarray(correlation, dtype=float)
    if matrix.shape != (count, count):
        raise ValueError("correlation must be a k x k matrix, where k is the number of events")
    if not np.allclose(matrix, matrix.T) or not np.allclose(np.diag(matrix), 1.0):
        raise ValueError("correlation must be symmetric with ones on the diagonal")
    eigenvalues, eigenvectors = np.linalg.eigh(matrix)
    if eigenvalues.min() < -1e-10:
        raise ValueError("correlation must be positive semi-definite")

    loadings = eigenvectors * np.sqrt(np.clip(eigenvalues, 0.0, None))
    latent = rng.standard_normal((draws, count)) @ loadings.T
    thresholds = norm.ppf(np.array([event.probability for event in events]))
    return latent < thresholds


def monte_carlo(
    model: Model,
    events: tuple[RiskEvent, ...] = (),
    draws: int = 10_000,
    seed: int = 0,
    fixed: dict[str, float] | None = None,
    correlation: np.ndarray | None = None,
) -> MonteCarloResult:
    """Sample market inputs uniformly and risk events independently, then evaluate the model.

    By default events are independent, so two occurring together has probability
    equal to the product of their probabilities. Pass `correlation` (a k x k matrix
    for k events) to make them dependent; marginal probabilities are unchanged.
    `fixed` pins inputs to a value for every draw.
    """
    names = model.input_names
    event_inputs = [event.input_name for event in events]
    if len(set(event_inputs)) != len(event_inputs):
        raise ValueError("each event must drive a different input")
    for event in events:
        if event.input_name not in names:
            raise ValueError(f"event input {event.input_name!r} is not a model input")
        spec = model.inputs[names.index(event.input_name)]
        if not spec.low <= event.quiet <= spec.high:
            raise ValueError(f"quiet value for {event.input_name!r} must lie in the input range")
    for name in fixed or {}:
        if name not in names:
            raise ValueError(f"fixed input {name!r} is not a model input")
        if name in event_inputs:
            raise ValueError(f"cannot fix {name!r}: a risk event drives it")
    if draws < 1:
        raise ValueError("draws must be >= 1")

    rng = np.random.default_rng(seed)
    lows = np.array([item.low for item in model.inputs])
    highs = np.array([item.high for item in model.inputs])
    inputs = lows + rng.uniform(size=(draws, len(names))) * (highs - lows)

    occurred = _sample_occurrence(rng, events, draws, correlation)
    for index, event in enumerate(events):
        column = names.index(event.input_name)
        if event.severities is not None:
            severity = rng.choice(np.asarray(event.severities), size=draws)
        else:
            severity = event.low + rng.uniform(size=draws) * (event.high - event.low)
        inputs[:, column] = np.where(occurred[:, index], severity, event.quiet)

    for name, value in (fixed or {}).items():
        inputs[:, names.index(name)] = value

    outputs = evaluate_rows(model, inputs)
    return MonteCarloResult(
        model=model,
        events=tuple(events),
        inputs=inputs,
        outputs=outputs,
        occurred=occurred,
        seed=seed,
    )


def _drop_event_correlation(
    correlation: np.ndarray | None,
    events: tuple[RiskEvent, ...],
    vary_input: str,
) -> np.ndarray | None:
    """Return the correlation matrix restricted to the events that remain after `vary_input`."""
    if correlation is None:
        return None
    keep = [index for index, event in enumerate(events) if event.input_name != vary_input]
    return np.asarray(correlation, dtype=float)[np.ix_(keep, keep)]


def quantile_profile(
    model: Model,
    events: tuple[RiskEvent, ...],
    vary_input: str,
    output: str,
    points: int = 9,
    draws: int = 4000,
    seed: int = 0,
    quantiles: tuple[float, ...] = (0.1, 0.5, 0.9),
    correlation: np.ndarray | None = None,
) -> dict[str, list[float]]:
    """Trace output quantiles as one input is fixed at each of `points` values.

    A risk event on `vary_input` is ignored, because the profile sets that input itself.
    """
    spec = model.inputs[model.input_names.index(vary_input)]
    values = np.linspace(spec.low, spec.high, points)
    # The correlation must be sliced against the full event list, before the varied
    # input's event is removed, so that indices still refer to the caller's matrix.
    sub_correlation = _drop_event_correlation(correlation, events, vary_input)
    # The profile sets this input directly, so any event driving it is removed.
    events = tuple(event for event in events if event.input_name != vary_input)
    profile: dict[str, list[float]] = {"value": [float(v) for v in values]}
    for q in quantiles:
        profile[f"p{round(q * 100)}"] = []

    for value in values:
        result = monte_carlo(
            model,
            events,
            draws=draws,
            seed=seed,
            fixed={vary_input: float(value)},
            correlation=sub_correlation,
        )
        for q in quantiles:
            profile[f"p{round(q * 100)}"].append(result.quantiles(output, (q,))[q])
    return profile
