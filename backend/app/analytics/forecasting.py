"""Forecasts with simple, well-understood statistical models.

Each candidate is tested on the most recent part of the history that it has not seen. The one with the
smallest error is fitted to all complete periods. Unsuitable data is refused with a reason.
"""

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np

from app.analytics import mathx
from app.analytics.mathx import Array
from app.analytics.series import load_series
from app.analytics.specs import Forecast
from app.analytics.table import ADDITIVE, Table, next_period, period_label
from app.datasets.profile import clean
from app.errors import DataError

SEASON = {"day": 7, "week": 52, "month": 12, "quarter": 4, "year": 1}
MIN_PERIODS = 8
_GRID = (0.05, 0.1, 0.2, 0.3, 0.5, 0.7, 0.9)


@dataclass
class Fitted:
    forecast: Array
    spread: Array  # standard error for each step ahead
    df: int | None = None  # degrees of freedom, if the interval follows Student's t


Model = Callable[[Array, int, int], Fitted]


def _naive(y: Array, h: int, m: int) -> Fitted:
    errors = np.diff(y)
    return Fitted(np.full(h, y[-1]), _rmse(errors, 0) * np.sqrt(np.arange(1, h + 1)))


def _seasonal_naive(y: Array, h: int, m: int) -> Fitted:
    errors = y[m:] - y[:-m]
    steps = np.arange(h)
    return Fitted(y[-m + steps % m], _rmse(errors, 0) * np.sqrt(steps // m + 1))


def _linear(y: Array, h: int, m: int) -> Fitted:
    n = len(y)
    intercept, slope, _ = mathx.linear_fit(y)
    x, new = np.arange(n), np.arange(n, n + h)
    sigma = _rmse(y - intercept - slope * x, 2)
    spread = sigma * np.sqrt(1 + 1 / n + (new - x.mean()) ** 2 / ((x - x.mean()) ** 2).sum())
    return Fitted(intercept + slope * new, spread, df=n - 2)


@dataclass(frozen=True)
class Weights:
    level: float
    trend: float
    season: float
    damping: float = 0.95


@dataclass(frozen=True)
class State:
    level: float
    trend: float
    season: Array  # one value per position in the season; a single zero if there is none


def smooth(y: Array, weights: Weights, start: State) -> tuple[State, float]:
    """Runs additive exponential smoothing over the history. Returns the last state and the squared error."""
    level, trend, season = start.level, start.trend, start.season.copy()
    m, total = len(season), 0.0
    for i, value in enumerate(y):
        base = level + weights.damping * trend
        error = value - base - season[i % m]
        total += error * error
        level = base + weights.level * error
        trend = weights.damping * trend + weights.trend * error
        season[i % m] += weights.season * error
    return State(level, trend, season), total


def project(state: State, weights: Weights, n: int, h: int) -> tuple[Array, Array]:
    """The forecast for h steps and its error variance in units of the one-step variance.

    The variance formula is that of the additive-error state space model (Hyndman et al., class 1).
    """
    m = len(state.season)
    steps = np.arange(1, h + 1)
    damping = np.cumsum(weights.damping**steps)
    forecast = state.level + state.trend * damping + state.season[(n + steps - 1) % m]
    seasonal = weights.season * (steps % m == 0) if m > 1 else 0.0
    reach = weights.level + weights.trend * damping + seasonal
    return forecast, 1 + np.concatenate([[0.0], np.cumsum(reach[:-1] ** 2)])


def _smoothing(y: Array, h: int, m: int, seasonal: bool) -> Fitted:
    """Tries a grid of weights and keeps the one that follows the history best."""
    n = len(y)
    if seasonal:
        first = float(y[:m].mean())
        slope = (float(y[m : 2 * m].mean()) - first) / m
        level = first - slope * (m + 1) / 2
        start = State(level, slope, y[:m] - (level + slope * np.arange(1, m + 1)))
        season_weights: tuple[float, ...] = (0.05, 0.1, 0.3, 0.5)
    else:
        early = min(4, n)
        start = State(float(y[0]), float(y[early - 1] - y[0]) / (early - 1), np.zeros(1))
        season_weights = (0.0,)
    options = [
        Weights(alpha, beta, gamma)
        for alpha in _GRID
        for beta in (0.0, 0.05, 0.1, 0.3)
        for gamma in season_weights
        if beta <= alpha and gamma <= 1 - alpha
    ]
    runs = [(*smooth(y, weights, start), weights) for weights in options]
    state, total, weights = min(runs, key=lambda run: run[1])
    parameters = 3 + (1 + m if seasonal else 0)
    sigma = math.sqrt(total / max(n - parameters, n // 2, 1))
    forecast, variance = project(state, weights, n, h)
    return Fitted(forecast, sigma * np.sqrt(variance))


def _rmse(errors: Array, parameters: int) -> float:
    return math.sqrt(float((errors**2).sum()) / max(len(errors) - parameters, 1))


NAMES = {
    "naive": "Last value carried forward",
    "seasonal_naive": "Same period of the last season",
    "linear": "Straight-line trend",
    "smoothing": "Exponential smoothing with a damped trend",
    "holt_winters": "Holt-Winters (trend and season)",
}
MODELS: dict[str, Model] = {
    "naive": _naive,
    "seasonal_naive": _seasonal_naive,
    "linear": _linear,
    "smoothing": lambda y, h, m: _smoothing(y, h, m, False),
    "holt_winters": lambda y, h, m: _smoothing(y, h, m, True),
}


def _candidates(n: int, m: int) -> list[str]:
    names = ["naive", "linear", "smoothing"]
    if m > 1 and n >= 2 * m:
        names.append("seasonal_naive")
    if m > 1 and n >= 2 * m + 2 and m <= 12:
        names.append("holt_winters")
    return names


def backtest(y: Array, h: int, m: int) -> tuple[list[dict[str, Any]], int, list[int]]:
    """Up to four rounds: train on the start, compare with the following periods, move forward."""
    n = len(y)
    size = max(1, min(h, n // 4))
    shortest = max(MIN_PERIODS - 2, n // 2)
    if 1 < m <= 12 and n - size >= 2 * m + 2:
        shortest = max(shortest, 2 * m + 2)  # otherwise the seasonal methods could not take part
    first = min(max(shortest, n - 4 * size), n - size)
    rounds = sorted({int(cut) for cut in np.linspace(first, n - size, 4).round()})
    results = []
    for name in _candidates(rounds[0], m):
        errors, actual, naive_errors = [], [], []
        for cut in rounds:
            real = y[cut : cut + size]
            errors.append(real - MODELS[name](y[:cut], size, m).forecast)
            naive_errors.append(real - y[cut - 1])
            actual.append(real)
        e, a = np.concatenate(errors), np.concatenate(actual)
        mae, naive_mae = float(np.abs(e).mean()), float(np.abs(np.concatenate(naive_errors)).mean())
        results.append(
            {
                "key": name,
                "model": NAMES[name],
                "mae": clean(mae),
                "rmse": clean(float(np.sqrt((e**2).mean()))),
                "mape": clean(float(np.abs(e / a).mean() * 100)) if np.all(np.abs(a) > 0) else None,
                "skill": clean((1 - mae / naive_mae) * 100) if naive_mae > 0 else None,
            }
        )
    results.sort(key=lambda r: r["mae"])
    return results, size, rounds


def run_forecast(table: Table, step: Forecast) -> dict[str, Any]:
    metric_label = table.metric_label(step.metric)
    series = load_series(table, table.filtered(step.filters), step.date_column, step.metric, step.grain)
    periods, notes = series.complete()
    n = len(periods)
    unit = step.grain
    if n < MIN_PERIODS:
        raise DataError(
            f"A forecast needs at least {MIN_PERIODS} complete periods. The data has {n} "
            f"({unit}). Choose a shorter period or add more history."
        )
    with_rows = sum(1 for p in periods if p.rows)
    if with_rows < n * 0.8:
        raise DataError(
            f"Only {with_rows} of {n} periods have rows, so the series has too many gaps for a forecast. "
            "Choose a longer period."
        )
    values = [p.value for p in periods]
    if any(v is None for v in values):
        known = [i for i, v in enumerate(values) if v is not None]
        filled = np.interp(range(n), known, [float(values[i] or 0) for i in known])
        notes.append(f"{n - len(known)} periods without a value were filled in between their neighbours.")
        y: Array = np.asarray(filled, dtype=float)
    else:
        y = np.asarray([float(v or 0) for v in values], dtype=float)
    if float(np.ptp(y)) <= abs(float(y.mean())) * 1e-12:
        raise DataError("The value is the same in every period, so there is nothing to forecast.")
    if step.horizon > n // 2:
        raise DataError(
            f"{step.horizon} periods ahead is too far for {n} periods of history. "
            f"The longest reasonable forecast is {n // 2}."
        )

    m = SEASON[unit]
    tests, size, rounds = backtest(y, step.horizon, m)
    best = tests[0]
    fitted = MODELS[best["key"]](y, step.horizon, m)
    tail = 0.5 + step.confidence / 200
    factor = mathx.t_quantile(tail, fitted.df) if fitted.df else mathx.normal_quantile(tail)
    low, high = fitted.forecast - factor * fitted.spread, fitted.forecast + factor * fitted.spread
    limitations = []
    forecast = fitted.forecast
    counts_only = step.metric.agg in ("count", "distinct") or (step.metric.agg in ADDITIVE and float(y.min()) >= 0)
    if counts_only and float(low.min()) < 0:
        low, forecast, high = np.maximum(low, 0), np.maximum(forecast, 0), np.maximum(high, 0)
        limitations.append("The history has no negative values, so the forecast and its range stop at zero.")

    day = periods[-1].start
    future = []
    for i in range(step.horizon):
        day = next_period(day, unit)
        future.append(
            {
                "x": day.isoformat(), "label": period_label(day, unit), "forecast": clean(float(forecast[i])),
                "low": clean(float(low[i])), "high": clean(float(high[i])),
            }
        )  # fmt: skip
    history = [
        {"x": p.start.isoformat(), "label": period_label(p.start, unit), "actual": clean(float(y[i]))}
        for i, p in enumerate(periods)
    ]
    total = clean(float(forecast.sum()))
    facts: list[dict[str, Any]] = [
        {"label": f"Forecast for {future[0]['label']}", "value": future[0]["forecast"], "kind": "number"},
        {"label": f"Forecast for {future[-1]['label']}", "value": future[-1]["forecast"], "kind": "number"},
        {"label": "Average error in the test", "value": best["mae"], "kind": "number"},
    ]
    if step.metric.agg in ADDITIVE:
        facts.insert(2, {"label": f"Sum of the next {step.horizon} periods", "value": total, "kind": "number"})
    if best["mape"] is not None:
        facts.append({"label": "Average error in percent", "value": best["mape"], "kind": "percent"})
    observations = [
        f"Of {len(tests)} methods, “{best['model']}” had the smallest error when tested on the "
        f"last {n - rounds[0]} periods, which it had not seen."
    ]
    if best["key"] == "naive" or (best["skill"] is not None and best["skill"] < 5):
        limitations.append(
            "No method was clearly better than repeating the last value. The history has little that can be "
            "predicted, so treat this forecast as a rough orientation."
        )
    if m > 1 and n < 2 * m:
        limitations.append(
            f"The history covers fewer than two full seasons ({2 * m} periods), so seasonal ups and downs "
            "cannot be recognised."
        )
    limitations += [
        "The forecast assumes that past patterns continue. It does not know about prices, campaigns, "
        "competitors or other events, and it is not a guarantee.",
        f"The {step.confidence}% range is calculated from the model's past errors. Real results can fall "
        "outside it more often, above all far ahead.",
    ]
    return {
        "title": f"Forecast: {metric_label} per {unit}",
        "facts": facts,
        "table": {
            "columns": [
                {"key": "label", "label": "Period", "kind": "text"},
                {"key": "forecast", "label": "Forecast", "kind": "number"},
                {"key": "low", "label": f"Low ({step.confidence}%)", "kind": "number"},
                {"key": "high", "label": f"High ({step.confidence}%)", "kind": "number"},
            ],
            "rows": future,
        },
        "extra_table": {
            "title": "How the methods did on past data",
            "columns": [
                {"key": "model", "label": "Method", "kind": "text"},
                {"key": "mae", "label": "Average error", "kind": "number"},
                {"key": "rmse", "label": "Root mean square error", "kind": "number"},
                {"key": "mape", "label": "Average error in percent", "kind": "percent"},
                {"key": "skill", "label": "Better than last value by", "kind": "percent"},
            ],
            "rows": [{k: v for k, v in t.items() if k != "key"} for t in tests],
        },
        "chart_data": {
            "type": "forecast",
            "x": {"label": step.date_column, "kind": "date", "grain": unit},
            "value_label": metric_label,
            "series": [
                {"key": "actual", "label": "History", "kind": "number"},
                {"key": "forecast", "label": "Forecast", "kind": "number"},
            ],
            "rows": history + future,
            "band_label": f"{step.confidence}% range",
        },
        "observations": observations,
        "limitations": notes + limitations,
        "method": f"{best['model']}, fitted to {n} complete periods. Methods were compared in "
        f"{len(rounds)} test round(s) of {size} period(s) each.",
    }
