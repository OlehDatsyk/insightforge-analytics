"""Small statistical functions, so that the server does not need SciPy (about 100 MB of memory).

Their results are compared with SciPy and statsmodels in tests/test_accuracy.py.
"""

import math
from statistics import NormalDist

import numpy as np
from numpy.typing import NDArray

Array = NDArray[np.float64]
_NORMAL = NormalDist()


def normal_quantile(p: float) -> float:
    return _NORMAL.inv_cdf(p)


def two_sided_p(z: float) -> float:
    return math.erfc(abs(z) / math.sqrt(2))


def t_quantile(p: float, df: int) -> float:
    """Student's t quantile by bisection on the exact distribution function."""
    low, high = 0.0, 1000.0
    for _ in range(100):
        middle = (low + high) / 2
        if t_cdf(middle, df) < p:
            low = middle
        else:
            high = middle
    return (low + high) / 2


def t_cdf(t: float, df: int) -> float:
    tail = 0.5 * _beta(df / 2, 0.5, df / (df + t * t))
    return 1 - tail if t >= 0 else tail


def _beta(a: float, b: float, x: float) -> float:
    """Regularised incomplete beta function (continued fraction, Lentz's method)."""
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    if x > (a + 1) / (a + b + 2):
        return 1 - _beta(b, a, 1 - x)
    front = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log1p(-x))
    tiny = 1e-300
    c, d = 1.0, 1 - (a + b) * x / (a + 1)
    d = 1 / (d if abs(d) > tiny else tiny)
    result = d
    for m in range(1, 500):
        for numerator in (
            m * (b - m) * x / ((a + 2 * m - 1) * (a + 2 * m)),
            -(a + m) * (a + b + m) * x / ((a + 2 * m) * (a + 2 * m + 1)),
        ):
            d = 1 + numerator * d
            d = 1 / (d if abs(d) > tiny else tiny)
            c = 1 + numerator / c
            c = c if abs(c) > tiny else tiny
            result *= d * c
        if abs(d * c - 1) < 1e-15:
            break
    return front * result / a


def correlation(x: Array, y: Array) -> float | None:
    """Pearson correlation, or None if one of the variables does not vary."""
    dx, dy = x - x.mean(), y - y.mean()
    # Scaling first keeps very large values from overflowing when squared.
    sx, sy = np.abs(dx).max(initial=0), np.abs(dy).max(initial=0)
    if sx <= abs(x.mean()) * 1e-14 or sy <= abs(y.mean()) * 1e-14 or not sx or not sy:
        return None
    dx, dy = dx / sx, dy / sy
    return float(np.clip((dx @ dy) / math.sqrt((dx @ dx) * (dy @ dy)), -1, 1))


def correlation_p(r: float, n: int) -> float | None:
    if n < 4:
        return None
    if abs(r) >= 1:
        return 0.0
    t = abs(r) * math.sqrt((n - 2) / (1 - r * r))
    return 2 * (1 - t_cdf(t, n - 2))


def linear_fit(y: Array) -> tuple[float, float, float | None]:
    """Least squares over 0, 1, 2, ...: intercept, slope and R²."""
    x = np.arange(len(y), dtype=float)
    dx = x - x.mean()
    slope = float(dx @ (y - y.mean()) / (dx @ dx))
    intercept = float(y.mean() - slope * x.mean())
    total = float(((y - y.mean()) ** 2).sum())
    rest = float(((y - intercept - slope * x) ** 2).sum())
    return intercept, slope, (1 - rest / total if total > 0 else None)


def mann_kendall(y: Array) -> float:
    """p-value of the Mann-Kendall test for a steady rise or fall (with ties and continuity corrected)."""
    n = len(y)
    s = float(sum(np.sign(y[i + 1 :] - y[i]).sum() for i in range(n - 1)))
    _, ties = np.unique(y, return_counts=True)
    variance = (n * (n - 1) * (2 * n + 5) - float((ties * (ties - 1) * (2 * ties + 5)).sum())) / 18
    if variance <= 0 or s == 0:
        return 1.0
    return two_sided_p((s - math.copysign(1, s)) / math.sqrt(variance))
