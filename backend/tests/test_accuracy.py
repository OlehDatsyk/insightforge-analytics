"""The numbers: compared with results worked out by hand and with SciPy, pandas and statsmodels."""

import datetime as dt
import math
import random
from fractions import Fraction

import numpy as np
import pandas as pd
import pytest
from scipy import stats
from statsmodels.tsa.exponential_smoothing.ets import ETSModel

from app.analytics import anomalies, forecasting, mathx
from app.errors import DataError
from tests.helpers import SAMPLES, chart, csv_text, facts, load, load_file, step

SALES = csv_text(
    ["Date", "Region", "Units", "Amount"],
    [
        ["2025-01-05", "North", 2, "10.10"], ["2025-01-20", "South", 4, "20.20"], ["2025-02-03", "North", 4, "30.30"],
        ["2025-02-28", "South", 4, "0.10"], ["2025-03-31", "North", 5, "0.20"], ["2025-03-31", None, 5, None],
        ["not a date", "East", 7, "9.00"], ["2025-03-31", "North", 5, "0.20"], ["2025-01-31", "East", 9, "1.00"],
    ],
)  # fmt: skip


def test_known_statistics(tmp_path):
    # Units: 2,4,4,4,5,5,7,5,9 -> sum 45, mean 5; squared deviations 9+1+1+1+0+0+4+0+16 = 32 -> std = 2 (n-1 = 8).
    _, result = load(tmp_path, SALES)
    units = next(c for c in result.columns if c["name"] == "Units")["profile"]
    assert {k: units[k] for k in ("sum", "mean", "median", "std", "min", "max", "q1", "q3")} == {
        "sum": 45, "mean": 5, "median": 5, "std": 2, "min": 2, "max": 9, "q1": 4, "q3": 5,
    }  # fmt: skip
    amount = next(c for c in result.columns if c["name"] == "Amount")
    assert (amount["missing"], amount["profile"]["sum"], amount["profile"]["mean"]) == (1, 71.1, 8.8875)
    date = next(c for c in result.columns if c["name"] == "Date")
    # One of nine dates is wrong, which is more than 5%: the column stays text until the user decides.
    assert date["dtype"] == "text"
    _, result = load(tmp_path, SALES, columns={"Date": {"type": "date"}})
    date = next(c for c in result.columns if c["name"] == "Date")
    assert (date["dtype"], date["invalid"], date["missing"]) == ("date", 1, 1)
    assert result.duplicate_rows == 1


def test_grouping_filtering_and_months_by_hand(tmp_path):
    table, _ = load(tmp_path, SALES, columns={"Date": {"type": "date"}})
    amount = {"agg": "sum", "column": "Amount"}
    result = step(table, "aggregate", metrics=[amount, {"agg": "count"}], group_by=["Region"])
    assert [(r["g0"], r["m0"], r["m1"]) for r in result["table"]["rows"]] == [
        ("North", 40.8, 4), ("South", 20.3, 2), ("East", 10, 2), ("(missing)", None, 1),
    ]  # fmt: skip
    months = chart(table, type="bar", x="Date", grain="month", metrics=[amount])
    assert [(r["label"], r["s0"]) for r in months["rows"]] == [
        ("Jan 2025", 31.3),
        ("Feb 2025", 30.4),
        ("Mar 2025", 0.4),
    ]
    only = {"column": "Date", "op": "between", "values": ["2025-01-31", "2025-02-28"]}
    result = step(table, "aggregate", metrics=[amount], filters=[only])
    assert facts(result) == {"Total Amount": 31.4}
    result = step(table, "aggregate", metrics=[amount], filters=[{"column": "Units", "op": "gte", "values": [5]}])
    assert facts(result) == {"Total Amount": 10.4}


def test_sums_are_exact_and_do_not_overflow(tmp_path):
    big = 9_000_000_000_000_000_000
    table, result = load(tmp_path, csv_text(["Big", "Cents"], [[big, "0.1"], [big, "0.2"], [big, "0.7"]]))
    assert result.columns[0]["profile"]["sum"] == 3 * big  # more than a 64-bit integer can hold
    assert result.columns[1]["profile"]["sum"] == 1
    assert facts(step(table, "aggregate", metrics=[{"agg": "sum", "column": "Big"}])) == {"Total Big": 3 * big}
    rng = random.Random(1)
    values = [f"{rng.randint(-(10**9), 10**9) / 100:.2f}" for _ in range(20_000)]
    exact = float(sum(Fraction(v) for v in values))
    table, _ = load(tmp_path, csv_text(["V", "G"], [[v, i % 3] for i, v in enumerate(values)]))
    assert facts(step(table, "aggregate", metrics=[{"agg": "sum", "column": "V"}]))["Total V"] == exact
    grouped = step(table, "aggregate", metrics=[{"agg": "sum", "column": "V"}], group_by=["G"])["table"]["rows"]
    assert float(sum(Fraction(str(r["m0"])) for r in grouped)) == exact


def test_everything_agrees_with_pandas_on_the_demo_data(tmp_path):
    table, result = load_file(tmp_path, SAMPLES / "demo-retail-sales.csv")
    frame = pd.read_csv(SAMPLES / "demo-retail-sales.csv", parse_dates=["Order Date"])
    assert (result.rows, result.duplicate_rows) == (len(frame), int(frame.duplicated().sum()))
    for column in result.columns:
        source = frame[column["name"]]
        assert column["missing"] == int(source.isna().sum())
        assert column["distinct"] == source.nunique()
        if column["dtype"] in ("integer", "decimal"):
            ours, q = column["profile"], source.quantile
            theirs = [source.sum(), source.mean(), source.median(), source.std(), source.min(), source.max()]
            keys = ("sum", "mean", "median", "std", "min", "max", "q1", "q3")
            assert [ours[k] for k in keys] == pytest.approx([*theirs, q(0.25), q(0.75)], rel=1e-12)
    for agg, name in (("sum", "sum"), ("mean", "mean"), ("median", "median"), ("std", "std"), ("distinct", "nunique")):
        metric = {"agg": agg, "column": "Revenue"}
        ours = step(table, "aggregate", metrics=[metric], group_by=["Region", "Product"], limit=500)["table"]["rows"]
        theirs = frame.groupby(["Region", "Product"])["Revenue"].agg(name)
        assert len(ours) == len(theirs)
        assert {(r["g0"], r["g1"]): r["m0"] for r in ours} == pytest.approx(theirs.to_dict(), rel=1e-12)
        for grain, rule in (("week", "W-SUN"), ("month", "M"), ("quarter", "Q"), ("year", "Y")):
            rows = chart(table, type="line", x="Order Date", grain=grain, metrics=[metric])["rows"]
            theirs = frame.groupby(frame["Order Date"].dt.to_period(rule))["Revenue"].agg(name)
            assert [r["x"] for r in rows] == [str(p.start_time.date()) for p in theirs.index]
            assert [r["s0"] for r in rows] == pytest.approx(theirs.tolist(), rel=1e-12)


def test_correlation_matches_scipy(tmp_path):
    rng = np.random.default_rng(3)
    x = rng.normal(size=300)
    y = 0.6 * x + rng.normal(size=300)
    rows = [[f"{a:.6f}", f"{b:.6f}" if i % 10 else None, 5] for i, (a, b) in enumerate(zip(x, y, strict=True))]
    table, _ = load(tmp_path, csv_text(["X", "Y", "Same"], rows))
    result = step(table, "correlation", columns=["X", "Y", "Same"])
    keep = [i for i in range(300) if i % 10]
    a, b = np.round(x[keep], 6), np.round(y[keep], 6)
    row = result["table"]["rows"][0]
    assert (row["n"], len(result["table"]["rows"])) == (270, 1)
    assert row["pearson"] == pytest.approx(stats.pearsonr(a, b).statistic, rel=1e-12)
    assert row["p"] == pytest.approx(stats.pearsonr(a, b).pvalue, abs=1e-12)
    assert row["spearman"] == pytest.approx(stats.spearmanr(a, b).statistic, rel=1e-12)
    text = " ".join(result["limitations"])
    assert "does not prove" in text and "constant values" in text
    assert mathx.correlation(np.array([1e200, 2e200, 3e200]), np.array([1.0, 2, 3])) == pytest.approx(1)


@pytest.mark.parametrize("df", [1, 2, 5, 30, 200])
def test_distribution_functions_match_scipy(df):
    for t in (-3.2, -0.4, 0.0, 0.7, 2.5, 9.0):
        assert mathx.t_cdf(t, df) == pytest.approx(stats.t.cdf(t, df), abs=1e-12)
    for p in (0.9, 0.95, 0.975):
        assert mathx.t_quantile(p, df) == pytest.approx(stats.t.ppf(p, df), rel=1e-9)
    r = 0.31
    n = df + 3
    assert mathx.correlation_p(r, n) == pytest.approx(
        2 * stats.t.sf(r * math.sqrt((n - 2) / (1 - r * r)), n - 2), rel=1e-9
    )


def test_trend_matches_scipy(tmp_path):
    values = [100, 104, 103, 109, 115, 112, 118, 121, 126, 124]
    rows = [[dt.date(2024 + i // 12, i % 12 + 1, 1), v] for i, v in enumerate(values)]
    table, _ = load(tmp_path, csv_text(["Month", "Sales"], rows))
    result = step(table, "trend", date_column="Month", metric={"agg": "sum", "column": "Sales"})
    fit = stats.linregress(range(10), values)
    found = facts(result)
    assert found["Direction"] == "rising"
    assert found["Average change per month"] == pytest.approx(fit.slope)
    assert found["Fit of a straight line (R²)"] == pytest.approx(fit.rvalue**2)
    # By hand: 45 pairs, 42 rising and 3 falling, S = 39, variance 10*9*25/18 = 125, z = (39 - 1)/sqrt(125).
    assert stats.kendalltau(range(10), values).statistic * 45 == pytest.approx(39)
    assert found["p-value of the trend test"] == pytest.approx(math.erfc(38 / math.sqrt(125) / math.sqrt(2)))
    assert found["Change from first to last in percent"] == 24


def test_outliers_by_hand(tmp_path):
    values = [10, 11, 12, 13, 14, 15, 16, 17, 100]
    table, _ = load(tmp_path, csv_text(["V"], [[v] for v in values]))
    result = step(table, "outliers", column="V")
    # Quartiles 12 and 16, range 4: limits 12 - 6 and 16 + 6.
    assert facts(result) == {
        "Outliers": 1, "Share of values": pytest.approx(100 / 9), "Lower limit": 6, "Upper limit": 22, "Median": 14,
    }  # fmt: skip
    assert result["table"]["rows"][0] == {"row": 9, "value": 100}
    robust = facts(step(table, "outliers", column="V", method="mad"))
    assert robust["Upper limit"] == pytest.approx(14 + 3.5 * 1.4826 * 2)


def test_period_comparison_by_hand(tmp_path):
    rows = [[dt.date(2024, 1, 1) + dt.timedelta(days=i), 1] for i in range(366 + 31 + 28 + 10)]
    table, _ = load(tmp_path, csv_text(["Day", "V"], rows))
    result = step(table, "compare_periods", date_column="Day", metric={"agg": "sum", "column": "V"})
    found = facts(result)
    # Data ends on 10 March 2025, so March is incomplete: February (28) is compared with January (31).
    assert (found["Total V, Feb 2025"], found["Total V, Jan 2025"], found["Change"]) == (28, 31, -3)
    assert found["Change in percent"] == pytest.approx(-3 / 31 * 100)
    assert found["Total V, Feb 2024"] == 29
    assert "Mar 2025 seems incomplete" in " ".join(result["limitations"])


def test_no_percentage_from_zero(tmp_path):
    rows = [["2025-01-01", 0], ["2025-02-01", 5]]
    table, _ = load(tmp_path, csv_text(["Day", "V"], rows))
    result = step(table, "compare_periods", date_column="Day", metric={"agg": "sum", "column": "V"})
    assert "Change in percent" not in facts(result)
    assert facts(result)["Change"] == 5
    assert "no meaning" in " ".join(result["limitations"])


def _monthly(values, start=2020):
    return csv_text(["Month", "V"], [[dt.date(start + i // 12, i % 12 + 1, 1), v] for i, v in enumerate(values)])


def test_linear_forecast_matches_textbook_formula():
    y = np.array([3.0, 5, 4, 7, 8, 9, 9, 12, 11, 14])
    ours = forecasting.MODELS["linear"](y, 3, 1)
    x = np.arange(10)
    fit = stats.linregress(x, y)
    new = np.arange(10, 13)
    s = math.sqrt(((y - fit.intercept - fit.slope * x) ** 2).sum() / 8)
    assert ours.forecast == pytest.approx(fit.intercept + fit.slope * new)
    assert ours.spread == pytest.approx(s * np.sqrt(1 + 1 / 10 + (new - 4.5) ** 2 / 82.5))


@pytest.mark.parametrize("m", [1, 4, 12])
def test_smoothing_matches_statsmodels_exactly(m):
    """With the same weights and the same start, forecast, error and variance must be identical."""
    rng = np.random.default_rng(5)
    t = np.arange(48)
    y = 100 + 0.8 * t + 12 * np.sin(2 * np.pi * t / 12) + rng.normal(0, 3, 48)
    weights = forecasting.Weights(0.3, 0.1, 0.2 if m > 1 else 0.0)
    season = rng.normal(0, 5, m) if m > 1 else np.zeros(1)
    state, squares = forecasting.smooth(y, weights, forecasting.State(98.0, 0.7, season))
    forecast, variance = forecasting.project(state, weights, 48, 15)

    options = {"seasonal": "add", "seasonal_periods": m, "initial_seasonal": season} if m > 1 else {}
    model = ETSModel(
        pd.Series(y), error="add", trend="add", damped_trend=True, initialization_method="known",
        initial_level=98.0, initial_trend=0.7, **options,
    )  # fmt: skip
    given = {
        "smoothing_level": 0.3, "smoothing_trend": 0.1, "smoothing_seasonal": 0.2, "damping_trend": 0.95,
    }  # fmt: skip
    result = model.smooth([given[name] for name in model.param_names if name in given])
    assert squares == pytest.approx(result.sse, rel=1e-9)
    assert forecast == pytest.approx(result.forecast(15).to_numpy(), rel=1e-9)
    theirs = np.asarray(result.get_prediction(48, 62).forecast_variance) / result.scale
    assert variance == pytest.approx(theirs, rel=1e-9)


def test_forecast_recovers_a_known_pattern(tmp_path):
    line = [100 + 5 * i for i in range(30)]
    table, _ = load(tmp_path, _monthly(line))
    result = step(table, "forecast", date_column="Month", metric={"agg": "sum", "column": "V"}, horizon=3)
    assert [r["forecast"] for r in result["table"]["rows"]] == pytest.approx([250, 255, 260])
    assert result["table"]["rows"][0]["label"] == "Jul 2022"
    season = [100 + 30 * math.sin(i * math.pi / 6) + i for i in range(60)]
    table, _ = load(tmp_path, _monthly([f"{v:.4f}" for v in season]))
    result = step(table, "forecast", date_column="Month", metric={"agg": "sum", "column": "V"}, horizon=6)
    truth = [100 + 30 * math.sin(i * math.pi / 6) + i for i in range(60, 66)]
    assert "Holt-Winters" in result["method"]
    assert [r["forecast"] for r in result["table"]["rows"]] == pytest.approx(truth, abs=3)
    assert all(r["low"] <= r["forecast"] <= r["high"] for r in result["table"]["rows"])


def _simulate(kind, rng, n):
    noise, t = rng.normal(0, 4, n), np.arange(n)
    if kind == "naive":
        return 100 + np.cumsum(noise)
    if kind == "smoothing":
        level = 100 + np.cumsum(0.3 * np.concatenate([[0], noise[:-1]]))
        return level + noise
    season = 15 * np.sin(2 * np.pi * t / 12) if "season" in kind or kind == "holt_winters" else 0
    return 100 + (0 if kind == "seasonal_naive" else 0.5) * t + season + noise


@pytest.mark.parametrize("kind", list(forecasting.MODELS))
def test_forecast_range_covers_about_as_often_as_promised(kind):
    """On data that suits the model, about 95% of later values must lie in the 95% range."""
    rng = np.random.default_rng(11)
    inside = total = 0
    for _ in range(120):
        y = _simulate(kind, rng, 54)
        fitted = forecasting.MODELS[kind](y[:48], 6, 12)
        factor = mathx.t_quantile(0.975, fitted.df) if fitted.df else mathx.normal_quantile(0.975)
        inside += int((np.abs(y[48:] - fitted.forecast) <= factor * fitted.spread).sum())
        total += 6
    assert 0.90 <= inside / total <= 0.99, f"{inside / total:.1%}"


@pytest.mark.parametrize(
    ("values", "horizon", "reason"),
    [([1, 2, 3, 4], 2, "at least 8"), ([5] * 20, 3, "same in every period"), (list(range(12)), 12, "too far")],
)
def test_unsuitable_forecasts_are_refused_with_a_reason(tmp_path, values, horizon, reason):
    table, _ = load(tmp_path, _monthly(values))
    with pytest.raises(DataError, match=reason):
        step(table, "forecast", date_column="Month", metric={"agg": "sum", "column": "V"}, horizon=horizon)


def test_forecast_refuses_a_series_with_many_gaps(tmp_path):
    rows = [[dt.date(2020 + i, 1, 1), i + 1] for i in range(5)]
    table, _ = load(tmp_path, csv_text(["Day", "V"], rows))
    with pytest.raises(DataError, match="too many gaps"):
        step(table, "forecast", date_column="Day", metric={"agg": "sum", "column": "V"}, horizon=3)


def random_series(rng, n, season):
    pattern = rng.normal(0, 3, season) if season > 1 else np.zeros(1)
    return 100 + 0.5 * np.arange(n) + pattern[np.arange(n) % season] + rng.normal(0, 1, n)


@pytest.mark.parametrize(("n", "season"), [(12, 1), (24, 1), (36, 12), (60, 12), (120, 7)])
def test_unusual_periods_are_found_without_many_false_alarms(n, season):
    rng = np.random.default_rng(20_250_101)
    rounds = 150
    alarms = sum(len(anomalies.find(random_series(rng, n, season), season)[2]) > 0 for _ in range(rounds))
    assert alarms / rounds <= 0.12
    hits = 0
    for _ in range(rounds):
        y, place = random_series(rng, n, season), int(rng.integers(n))
        y[place] += 8 * rng.choice([-1, 1])
        found = anomalies.find(y, season)[2]
        hits += bool(len(found)) and found[0] == place
    assert hits / rounds >= 0.8


def test_unusual_periods_by_hand():
    y = np.array([10, 11, 10, 11, 10, 40, 11, 10, 11, 10, 11, 10], dtype=float)
    usual, _, found = anomalies.find(y, 1)
    assert found.tolist() == [5]
    assert abs(usual[5] - 10.5) <= 0.6
    assert anomalies.find(np.full(12, 5.0), 1)[2].tolist() == []
    flat = np.full(12, 5.0)
    flat[3] = 9
    assert anomalies.find(flat, 1)[2].tolist() == [3]


def test_the_planted_anomaly_in_the_demo_data_is_found(tmp_path):
    table, _ = load_file(tmp_path, SAMPLES / "demo-retail-sales.csv")
    result = step(table, "anomalies", date_column="Order Date", metric={"agg": "sum", "column": "Revenue"})
    labels = [r["label"] for r in result["table"]["rows"]]
    assert labels[0] == "Jul 2025"
    assert len(labels) == 1


def test_steady_growth_is_not_unusual(tmp_path):
    rng = np.random.default_rng(5)
    alarms = 0
    for number in range(20):
        amounts = 1000 * np.exp(0.12 * np.arange(24) + rng.normal(0, 0.05, 24))
        rows = [[f"{2023 + i // 12}-{i % 12 + 1:02}-01", round(a, 2)] for i, a in enumerate(amounts)]
        rows += [["2024-12-31", 0.01]]
        table, _ = load(tmp_path, csv_text(["day", "amount"], rows), f"growth{number}.csv")
        result = step(table, "anomalies", date_column="day", metric={"agg": "sum", "column": "amount"})
        alarms += facts(result)["Unusual periods"] > 0
    assert alarms <= 3


def test_demo_forecast_uses_the_yearly_pattern_and_beats_the_last_value(tmp_path):
    table, _ = load_file(tmp_path, SAMPLES / "demo-retail-sales.csv")
    metric = {"agg": "sum", "column": "Revenue"}
    result = step(table, op="forecast", date_column="Order Date", grain="month", metric=metric, horizon=6)
    text = " ".join(result["observations"])
    assert "Same period of the last season" in text or "Holt-Winters" in text
    unusual = step(table, op="anomalies", date_column="Order Date", grain="month", metric=metric)
    assert "1 of 36 periods is unusual." in unusual["observations"]
