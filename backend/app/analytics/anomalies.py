"""Finds unusual periods in a time series.

Every period is compared with a value estimated from the *other* periods: a robust trend, the usual level of
its neighbours and, with at least three years of months for example, its usual season. The most unusual period
is set aside and everything is estimated again, so that one extreme value neither hides nor fakes others.

The limit was chosen by simulation (see tests/test_accuracy.py): ordinary random series lead to a false alarm
in roughly one of ten cases, while a jump of eight standard deviations is found in about nine of ten.
"""

import warnings

import numpy as np
from numpy.typing import NDArray

from app.analytics.mathx import Array

LIMIT = 4.0
_NEIGHBOURS = 3


def _slope(y: Array) -> float:
    """Theil-Sen: the median slope between pairs of points."""
    known = np.flatnonzero(~np.isnan(y))
    if len(known) > 300:
        known = known[np.linspace(0, len(known) - 1, 300).astype(int)]
    distance = known[None, :] - known[:, None]
    later = distance > 0
    return float(np.median((y[known][None, :] - y[known][:, None])[later] / distance[later]))


def _level(y: Array, include_self: bool) -> Array:
    """Median of the three periods before and the three after."""
    padded = np.pad(y, _NEIGHBOURS, constant_values=np.nan)
    windows = np.lib.stride_tricks.sliding_window_view(padded, 2 * _NEIGHBOURS + 1).copy()
    if not include_self:
        windows[:, _NEIGHBOURS] = np.nan
    return np.nan_to_num(np.nanmedian(windows, axis=1))


def _season(y: Array, season: int, include_self: bool) -> Array:
    """Median of the same month (weekday, quarter) in the other years (weeks)."""
    cycles = -(-len(y) // season)
    flat = np.full(cycles * season, np.nan)
    flat[: len(y)] = y
    grid = flat.reshape(cycles, season)
    if include_self:
        usual = np.broadcast_to(np.nanmedian(grid, axis=0), (cycles, season))
    else:
        others = np.repeat(grid[None], cycles, axis=0)
        others[np.arange(cycles), np.arange(cycles)] = np.nan
        usual = np.nanmedian(others, axis=1)
    return np.nan_to_num(usual.reshape(-1)[: len(y)])


def _usual(y: Array, skipped: NDArray[np.bool_], season: int) -> Array:
    known = np.where(skipped, np.nan, y)
    base = _slope(known) * np.arange(len(y))
    base = base + np.nanmedian(known - base)
    rest = known - base
    if season == 1:
        return np.asarray(base + _level(rest, include_self=False))
    level = _level(rest - _season(rest, season, include_self=True), include_self=True)
    own = _season(rest - level, season, include_self=True)
    others = _season(rest - level, season, include_self=False)
    return np.asarray(base + others + _level(rest - own, include_self=False))


def find(y: Array, season: int) -> tuple[Array, Array, NDArray[np.intp]]:
    """Usual values, scores (robust standard deviations) and the positions of unusual periods, worst first."""
    n = len(y)
    skipped = np.zeros(n, dtype=bool)
    most = max(1, n // 6)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # medians of windows without any value
        while True:
            usual = _usual(y, skipped, season)
            rest = y - usual
            good = rest[~skipped]
            scale = 1.4826 * float(np.median(np.abs(good - np.median(good))))
            if scale <= 0:
                scale = float(np.abs(good).mean()) * 1.2533  # the middle half is identical
            if scale <= np.abs(y).max() * 1e-12:
                scale = float(np.abs(rest).mean()) * 1.2533
            scores = np.abs(rest) / scale if scale > 0 else np.zeros(n)
            worst = int(np.argmax(np.where(skipped, 0, scores)))
            if scores[worst] <= LIMIT or skipped[worst] or skipped.sum() >= most:
                break
            skipped[worst] = True
    found = np.flatnonzero(skipped & (scores > LIMIT))
    return usual, scores, found[np.argsort(-scores[found])]
