"""Multi-dimensional spread, CTS, carry, Z-score & regime percentile engine."""

from __future__ import annotations

from typing import Any, Sequence

import numpy as np
import pandas as pd

from src.config import curve_key_to_rating, rating_to_curve_key

METRIC_COLUMNS = [
    "metric_type",
    "benchmark",
    "rating",
    "tenor",
    "spread_name",
    "date",
    "value_bp",
    "yield_pct",
    "bench_yield_pct",
    "delta_5d_bp",
    "delta_20d_bp",
    "delta_ytd_bp",
    "delta_20d_zscore",
    "accel_20d_bp",
    "accel_pos_streak",
    "pct_1y",
    "pct_3y",
    "pct_5y",
    "pct_since_2015",
    "pct_post_2023h2",
    "sample_days_3y",
    "sample_days_5y",
]


def empty_metrics_frame() -> pd.DataFrame:
    """Return an empty spread_metrics DataFrame with canonical schema."""
    return pd.DataFrame({col: pd.Series(dtype="object") for col in METRIC_COLUMNS})


def compute_rolling_percentiles(
    dates: pd.Series,
    values: pd.Series,
    years_list: Sequence[int] = (1, 3, 5),
    min_coverage_ratio: float = 0.6,
) -> dict[int, pd.Series]:
    """Compute empirical CDF percentile over exact [t - N years, t] calendar windows."""
    n_rows = len(values)
    dt_idx = pd.DatetimeIndex(pd.to_datetime(dates))
    ts_ns = dt_idx.asi8
    arr = pd.to_numeric(values, errors="coerce").to_numpy(dtype="float64")
    results: dict[int, np.ndarray] = {y: np.full(n_rows, np.nan, dtype="float64") for y in years_list}

    for years in years_list:
        min_samples = max(20, int(round(250 * years * min_coverage_ratio)))
        cutoff_ns = (dt_idx - pd.DateOffset(years=years)).asi8
        left_bounds = np.searchsorted(ts_ns, cutoff_ns, side="left")
        out = results[years]
        for right in range(n_rows):
            cur_val = arr[right]
            if np.isnan(cur_val):
                continue
            window = arr[int(left_bounds[right]) : right + 1]
            valid = window[~np.isnan(window)]
            total = len(valid)
            if total >= min_samples:
                out[right] = float(np.sum(valid <= cur_val)) / float(total) * 100.0

    return {y: pd.Series(arr_out, index=values.index) for y, arr_out in results.items()}


def _compute_regime_expanding_percentile(
    date_strs: Sequence[str],
    arr: np.ndarray,
    regime_start: str,
    min_samples: int,
) -> np.ndarray:
    """Compute cumulative empirical percentile since a structural regime start date."""
    n_rows = len(arr)
    out = np.full(n_rows, np.nan, dtype="float64")
    date_arr = np.asarray(date_strs, dtype="object")
    start_idx = int(np.searchsorted(date_arr, regime_start, side="left"))
    if start_idx >= n_rows:
        return out

    for right in range(start_idx, n_rows):
        cur_val = arr[right]
        if np.isnan(cur_val):
            continue
        window = arr[start_idx : right + 1]
        valid = window[~np.isnan(window)]
        total = len(valid)
        if total >= min_samples:
            out[right] = float(np.sum(valid <= cur_val)) / float(total) * 100.0
    return out


def _compute_rolling_zscore(
    dt_idx: pd.DatetimeIndex,
    series: pd.Series,
    years: int = 3,
    min_samples: int = 120,
) -> np.ndarray:
    """Compute rolling Z-score of a series over a trailing calendar window."""
    n_rows = len(series)
    out = np.full(n_rows, np.nan, dtype="float64")
    arr = pd.to_numeric(series, errors="coerce").to_numpy(dtype="float64")
    ts_ns = dt_idx.asi8
    cutoff_ns = (dt_idx - pd.DateOffset(years=years)).asi8
    left_bounds = np.searchsorted(ts_ns, cutoff_ns, side="left")

    for right in range(n_rows):
        cur_val = arr[right]
        if np.isnan(cur_val):
            continue
        window = arr[int(left_bounds[right]) : right + 1]
        valid = window[~np.isnan(window)]
        if len(valid) >= min_samples:
            std = float(np.std(valid, ddof=1))
            if std > 1e-9:
                out[right] = (cur_val - float(np.mean(valid))) / std
    return out


def _compute_ytd_delta(dt_series: pd.Series, values: pd.Series) -> pd.Series:
    """Compute YTD BP change relative to the last trading day of the prior calendar year."""
    years = dt_series.dt.year
    year_last = values.groupby(years).last()
    prev_year_close = years.map(lambda y: year_last.get(y - 1, np.nan))
    return values - pd.to_numeric(prev_year_close, errors="coerce")


def _count_valid_in_window(dt_idx: pd.DatetimeIndex, arr: np.ndarray, years: int) -> np.ndarray:
    n_rows = len(arr)
    counts = np.zeros(n_rows, dtype="int64")
    ts_ns = dt_idx.asi8
    cutoff_ns = (dt_idx - pd.DateOffset(years=years)).asi8
    left_bounds = np.searchsorted(ts_ns, cutoff_ns, side="left")
    valid_prefix = np.concatenate(([0], np.cumsum(~np.isnan(arr), dtype="int64")))
    for right in range(n_rows):
        counts[right] = valid_prefix[right + 1] - valid_prefix[int(left_bounds[right])]
    return counts


def _finalize_series_metrics(
    df: pd.DataFrame,
    *,
    metric_type: str,
    benchmark: str,
    rating: str,
    tenor: str,
    spread_name: str,
    min_coverage_ratio: float,
    full_cycle_start: str,
    post_debt_swap_start: str,
    regime_min_samples: int,
) -> pd.DataFrame:
    if df.empty:
        return empty_metrics_frame()

    work = df.sort_values("date").drop_duplicates(subset=["date"], keep="last").reset_index(drop=True)
    dt_series = pd.to_datetime(work["date"])
    dt_idx = pd.DatetimeIndex(dt_series)
    date_strs = dt_series.dt.strftime("%Y-%m-%d").tolist()
    vals = pd.to_numeric(work["value_bp"], errors="coerce")
    arr = vals.to_numpy(dtype="float64")

    pcts = compute_rolling_percentiles(
        dt_series,
        vals,
        years_list=(1, 3, 5),
        min_coverage_ratio=min_coverage_ratio,
    )
    pct_2015 = _compute_regime_expanding_percentile(
        date_strs,
        arr,
        full_cycle_start,
        max(150, int(round(250 * min_coverage_ratio))),
    )
    pct_2023h2 = _compute_regime_expanding_percentile(
        date_strs,
        arr,
        post_debt_swap_start,
        regime_min_samples,
    )

    delta_20 = vals - vals.shift(20)
    accel_20 = delta_20 - delta_20.shift(20)
    accel_streak = np.zeros(len(vals), dtype="int64")
    cur_streak = 0
    for idx_a, a_val in enumerate(accel_20.to_numpy(dtype="float64")):
        if not np.isnan(a_val):
            cur_streak = (cur_streak + 1) if a_val > 0.0 else 0
        accel_streak[idx_a] = cur_streak

    zscore_20 = _compute_rolling_zscore(dt_idx, delta_20, years=3, min_samples=max(60, int(round(120 * min_coverage_ratio))))
    sample_3y = _count_valid_in_window(dt_idx, arr, years=3)
    sample_5y = _count_valid_in_window(dt_idx, arr, years=5)

    out = pd.DataFrame({
        "metric_type": metric_type,
        "benchmark": benchmark,
        "rating": rating,
        "tenor": tenor,
        "spread_name": spread_name,
        "date": date_strs,
        "value_bp": vals,
        "yield_pct": pd.to_numeric(work["yield_pct"], errors="coerce"),
        "bench_yield_pct": pd.to_numeric(work["bench_yield_pct"], errors="coerce"),
        "delta_5d_bp": vals - vals.shift(5),
        "delta_20d_bp": delta_20,
        "delta_ytd_bp": _compute_ytd_delta(dt_series, vals),
        "delta_20d_zscore": zscore_20,
        "accel_20d_bp": accel_20,
        "accel_pos_streak": accel_streak,
        "pct_1y": pcts[1],
        "pct_3y": pcts[3],
        "pct_5y": pcts[5],
        "pct_since_2015": pct_2015,
        "pct_post_2023h2": pct_2023h2,
        "sample_days_3y": sample_3y,
        "sample_days_5y": sample_5y,
    })
    return out[METRIC_COLUMNS]


def compute_all_spreads(
    yield_df: pd.DataFrame,
    config: dict[str, Any],
    *,
    funding_df: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Compute credit, rating, adjacent rating, nominal term, CTS, and carry spreads."""
    if yield_df is None or yield_df.empty:
        return empty_metrics_frame()

    df = yield_df.copy()
    df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
    df["yield_pct"] = pd.to_numeric(df["yield_pct"], errors="coerce")
    df = df.dropna(subset=["date", "curve_key", "tenor", "yield_pct"])

    alerts_cfg = config.get("alerts", {})
    min_cov = float(alerts_cfg.get("percentile_min_coverage_ratio", 0.6))
    regime_cfg = config.get("percentile_regimes", {})
    full_cycle_start = str(regime_cfg.get("full_cycle_start", "2015-01-01"))
    post_debt_swap_start = str(regime_cfg.get("post_debt_swap_start", "2023-07-01"))
    regime_min_samples = int(regime_cfg.get("regime_min_samples", 60))

    finalize_kw = dict(
        min_coverage_ratio=min_cov,
        full_cycle_start=full_cycle_start,
        post_debt_swap_start=post_debt_swap_start,
        regime_min_samples=regime_min_samples,
    )

    ratings: list[str] = list(config.get("target_ratings", ["AAA", "AA+", "AA", "AA(2)", "AA-"]))
    bench_cfg = config.get("benchmarks", {})
    benchmarks = [
        b for b in dict.fromkeys([bench_cfg.get("primary", "CDB"), bench_cfg.get("secondary", "CGB")]) if b
    ]
    available_curves = set(df["curve_key"].unique())

    tenors = list(
        dict.fromkeys(list(config.get("display_tenors", ["1Y", "3Y", "5Y"])) + ["2Y", "7Y", "10Y"])
    )
    available_tenors = set(df["tenor"].unique())
    tenors = [t for t in tenors if t in available_tenors]

    parts: list[pd.DataFrame] = []

    # 1. Credit Spread: (LGFV_r - Benchmark) * 100
    credit_cache: dict[tuple[str, str, str], pd.DataFrame] = {}
    for bench_key in benchmarks:
        if bench_key not in available_curves:
            continue
        bench_all = df[df["curve_key"] == bench_key]
        for rating in ratings:
            lgfv_key = rating_to_curve_key(rating)
            if lgfv_key not in available_curves:
                continue
            lgfv_all = df[df["curve_key"] == lgfv_key]
            for tenor in tenors:
                left = lgfv_all[lgfv_all["tenor"] == tenor][["date", "yield_pct"]]
                right = bench_all[bench_all["tenor"] == tenor][["date", "yield_pct"]]
                if left.empty or right.empty:
                    continue
                joined = pd.merge(left, right, on="date", how="inner", suffixes=("_lgfv", "_bench"))
                if joined.empty:
                    continue
                joined["value_bp"] = (joined["yield_pct_lgfv"] - joined["yield_pct_bench"]) * 100.0
                joined = joined.rename(columns={"yield_pct_lgfv": "yield_pct", "yield_pct_bench": "bench_yield_pct"})
                credit_cache[(bench_key, rating, tenor)] = joined[["date", "value_bp", "yield_pct", "bench_yield_pct"]]
                parts.append(
                    _finalize_series_metrics(
                        joined,
                        metric_type="credit_spread",
                        benchmark=bench_key,
                        rating=rating,
                        tenor=tenor,
                        spread_name=f"{rating} vs {bench_key} ({tenor})",
                        **finalize_kw,
                    )
                )

    # 2. Rating Spread vs AAA: (LGFV_low - LGFV_AAA) * 100
    rating_tenors = [t for t in config.get("display_tenors", ["1Y", "3Y", "5Y"]) if t in available_tenors]
    if "LGFV_AAA" in available_curves:
        aaa_all = df[df["curve_key"] == "LGFV_AAA"]
        low_ratings = [r for r in ["AA(2)", "AA", "AA-", "AA+"] if r in ratings and rating_to_curve_key(r) in available_curves]
        for low_r in low_ratings:
            low_all = df[df["curve_key"] == rating_to_curve_key(low_r)]
            pair_label = f"{low_r}-AAA"
            for tenor in rating_tenors:
                left = low_all[low_all["tenor"] == tenor][["date", "yield_pct"]]
                right = aaa_all[aaa_all["tenor"] == tenor][["date", "yield_pct"]]
                if left.empty or right.empty:
                    continue
                joined = pd.merge(left, right, on="date", how="inner", suffixes=("_low", "_aaa"))
                if joined.empty:
                    continue
                joined["value_bp"] = (joined["yield_pct_low"] - joined["yield_pct_aaa"]) * 100.0
                joined = joined.rename(columns={"yield_pct_low": "yield_pct", "yield_pct_aaa": "bench_yield_pct"})
                parts.append(
                    _finalize_series_metrics(
                        joined,
                        metric_type="rating_spread",
                        benchmark="AAA",
                        rating=pair_label,
                        tenor=tenor,
                        spread_name=f"{pair_label} ({tenor})",
                        **finalize_kw,
                    )
                )

    # 3. Adjacent Rating Spreads: AA+-AAA, AA-AA+, AA(2)-AA, AA--AA(2)
    adjacent_pairs = [("AA+", "AAA"), ("AA", "AA+"), ("AA(2)", "AA"), ("AA-", "AA(2)")]
    for high_r, base_r in adjacent_pairs:
        high_ck, base_ck = rating_to_curve_key(high_r), rating_to_curve_key(base_r)
        if high_ck not in available_curves or base_ck not in available_curves:
            continue
        high_all = df[df["curve_key"] == high_ck]
        base_all = df[df["curve_key"] == base_ck]
        pair_label = f"{high_r}-{base_r}"
        for tenor in rating_tenors:
            left = high_all[high_all["tenor"] == tenor][["date", "yield_pct"]]
            right = base_all[base_all["tenor"] == tenor][["date", "yield_pct"]]
            if left.empty or right.empty:
                continue
            joined = pd.merge(left, right, on="date", how="inner", suffixes=("_high", "_base"))
            if joined.empty:
                continue
            joined["value_bp"] = (joined["yield_pct_high"] - joined["yield_pct_base"]) * 100.0
            joined = joined.rename(columns={"yield_pct_high": "yield_pct", "yield_pct_base": "bench_yield_pct"})
            parts.append(
                _finalize_series_metrics(
                    joined,
                    metric_type="adjacent_rating_spread",
                    benchmark=base_r,
                    rating=pair_label,
                    tenor=tenor,
                    spread_name=f"{pair_label} ({tenor})",
                    **finalize_kw,
                )
            )

    # 4. Nominal Term Spread: (Yield_long - Yield_1Y) * 100
    term_pairs = [("5Y", "1Y"), ("3Y", "1Y")]
    term_cache: dict[tuple[str, str], pd.DataFrame] = {}
    term_curves = [rating_to_curve_key(r) for r in ratings if rating_to_curve_key(r) in available_curves] + [
        b for b in benchmarks if b in available_curves
    ]
    for ckey in dict.fromkeys(term_curves):
        curve_df = df[df["curve_key"] == ckey]
        label = curve_key_to_rating(ckey) if ckey.startswith("LGFV_") else ckey
        for long_t, short_t in term_pairs:
            if long_t not in available_tenors or short_t not in available_tenors:
                continue
            left = curve_df[curve_df["tenor"] == long_t][["date", "yield_pct"]]
            right = curve_df[curve_df["tenor"] == short_t][["date", "yield_pct"]]
            if left.empty or right.empty:
                continue
            joined = pd.merge(left, right, on="date", how="inner", suffixes=("_long", "_short"))
            if joined.empty:
                continue
            joined["value_bp"] = (joined["yield_pct_long"] - joined["yield_pct_short"]) * 100.0
            joined = joined.rename(columns={"yield_pct_long": "yield_pct", "yield_pct_short": "bench_yield_pct"})
            pair_tag = f"{long_t}-{short_t}"
            term_cache[(label, pair_tag)] = joined[["date", "value_bp"]].rename(columns={"value_bp": "term_bp"})
            parts.append(
                _finalize_series_metrics(
                    joined,
                    metric_type="term_spread",
                    benchmark=short_t,
                    rating=label,
                    tenor=pair_tag,
                    spread_name=f"{label} ({pair_tag})",
                    **finalize_kw,
                )
            )

    # 5. Pure Credit Term Spread (CTS = CreditSpread_long - CreditSpread_1Y)
    # Also store yield_pct = LGFV nominal term spread (BP) and bench_yield_pct = Benchmark term spread (BP)
    for bench_key in benchmarks:
        for long_t, short_t in term_pairs:
            pair_tag = f"{long_t}-{short_t}"
            bench_term = term_cache.get((bench_key, pair_tag))
            if bench_term is None:
                continue
            for rating in ratings:
                cs_long = credit_cache.get((bench_key, rating, long_t))
                cs_short = credit_cache.get((bench_key, rating, short_t))
                lgfv_term = term_cache.get((rating, pair_tag))
                if cs_long is None or cs_short is None or lgfv_term is None:
                    continue
                cts_df = pd.merge(
                    cs_long[["date", "value_bp"]],
                    cs_short[["date", "value_bp"]],
                    on="date",
                    how="inner",
                    suffixes=("_long", "_short"),
                )
                cts_df = pd.merge(cts_df, lgfv_term, on="date", how="inner")
                cts_df = pd.merge(
                    cts_df,
                    bench_term.rename(columns={"term_bp": "bench_term_bp"}),
                    on="date",
                    how="inner",
                )
                if cts_df.empty:
                    continue
                cts_df["value_bp"] = cts_df["value_bp_long"] - cts_df["value_bp_short"]
                cts_df["yield_pct"] = cts_df["term_bp"]
                cts_df["bench_yield_pct"] = cts_df["bench_term_bp"]
                parts.append(
                    _finalize_series_metrics(
                        cts_df,
                        metric_type="credit_term_spread",
                        benchmark=bench_key,
                        rating=rating,
                        tenor=pair_tag,
                        spread_name=f"{rating} CTS vs {bench_key} ({pair_tag})",
                        **finalize_kw,
                    )
                )

    # 6. Funding spread (R007 - DR007) & Leverage carry (LGFV_YTM - R007 / DR007)
    if funding_df is not None and not funding_df.empty:
        fdf = funding_df.copy()
        fdf["date"] = pd.to_datetime(fdf["date"]).dt.strftime("%Y-%m-%d")
        fdf["rate_pct"] = pd.to_numeric(fdf["rate_pct"], errors="coerce")
        fdf = fdf.dropna(subset=["date", "rate_key", "rate_pct"])

        dr = fdf[fdf["rate_key"] == "DR007"][["date", "rate_pct"]]
        r7 = fdf[fdf["rate_key"] == "R007"][["date", "rate_pct"]]
        if not dr.empty and not r7.empty:
            fs = pd.merge(r7, dr, on="date", how="inner", suffixes=("_r007", "_dr007"))
            if not fs.empty:
                fs["value_bp"] = (fs["rate_pct_r007"] - fs["rate_pct_dr007"]) * 100.0
                fs = fs.rename(columns={"rate_pct_r007": "yield_pct", "rate_pct_dr007": "bench_yield_pct"})
                parts.append(
                    _finalize_series_metrics(
                        fs,
                        metric_type="funding_spread",
                        benchmark="DR007",
                        rating="R007-DR007",
                        tenor="7D",
                        spread_name="非银分层利差 R007-DR007",
                        **finalize_kw,
                    )
                )

        for fund_key in ("R007", "DR007"):
            fund_sub = fdf[fdf["rate_key"] == fund_key][["date", "rate_pct"]]
            if fund_sub.empty:
                continue
            for rating in ratings:
                lgfv_key = rating_to_curve_key(rating)
                if lgfv_key not in available_curves:
                    continue
                lgfv_all = df[df["curve_key"] == lgfv_key]
                for tenor in rating_tenors:
                    sub = lgfv_all[lgfv_all["tenor"] == tenor][["date", "yield_pct"]]
                    if sub.empty:
                        continue
                    joined = pd.merge(sub, fund_sub, on="date", how="inner")
                    if joined.empty:
                        continue
                    joined["value_bp"] = (joined["yield_pct"] - joined["rate_pct"]) * 100.0
                    joined["bench_yield_pct"] = joined["rate_pct"]
                    parts.append(
                        _finalize_series_metrics(
                            joined,
                            metric_type="leverage_carry",
                            benchmark=fund_key,
                            rating=rating,
                            tenor=tenor,
                            spread_name=f"{rating}({tenor}) - {fund_key}",
                            **finalize_kw,
                        )
                    )

    if not parts:
        return empty_metrics_frame()
    res = pd.concat(parts, ignore_index=True)
    res = res.sort_values(["metric_type", "benchmark", "rating", "tenor", "date"]).reset_index(drop=True)
    return res[METRIC_COLUMNS]


def resolve_pct_column(pct_window: int | str) -> tuple[str, str]:
    """Map a percentile window selector to (column_name, chinese_header)."""
    mapping = {
        1: ("pct_1y", "近1年分位数(%)"),
        3: ("pct_3y", "近3年分位数(%)"),
        5: ("pct_5y", "近5年分位数(%)"),
        "1": ("pct_1y", "近1年分位数(%)"),
        "3": ("pct_3y", "近3年分位数(%)"),
        "5": ("pct_5y", "近5年分位数(%)"),
        "since_2015": ("pct_since_2015", "2015至今分位数(%)"),
        "post_2023h2": ("pct_post_2023h2", "化债后分位数(%)"),
    }
    return mapping.get(pct_window, ("pct_3y", "近3年分位数(%)"))


def build_thermometer_table(
    metrics_df: pd.DataFrame,
    *,
    benchmark: str = "CDB",
    tenors: Sequence[str] = ("1Y", "3Y", "5Y"),
    ratings: Sequence[str] = ("AAA", "AA+", "AA", "AA(2)", "AA-"),
    pct_window: int | str = 3,
) -> pd.DataFrame:
    """Build the latest snapshot matrix table (rating x tenor) with multi-regime percentiles."""
    pct_col, pct_label = resolve_pct_column(pct_window)
    sub = metrics_df[
        (metrics_df["metric_type"] == "credit_spread")
        & (metrics_df["benchmark"] == benchmark)
        & (metrics_df["tenor"].isin(list(tenors)))
    ].copy()
    if sub.empty:
        return pd.DataFrame()

    latest = sub.sort_values("date").groupby(["rating", "tenor"], as_index=False).last()
    rating_order = {r: i for i, r in enumerate(ratings)}
    tenor_order = {t: i for i, t in enumerate(tenors)}
    latest["_r_ord"] = latest["rating"].map(lambda x: rating_order.get(x, 999))
    latest["_t_ord"] = latest["tenor"].map(lambda x: tenor_order.get(x, 999))
    latest = latest.sort_values(["_r_ord", "_t_ord"]).reset_index(drop=True)

    out = pd.DataFrame({
        "评级": latest["rating"],
        "期限": latest["tenor"],
        "最新日期": latest["date"],
        "到期收益率(%)": latest["yield_pct"].round(4),
        "信用利差(BP)": latest["value_bp"].round(2),
        "近1周变动(BP)": latest["delta_5d_bp"].round(2),
        "近1月变动(BP)": latest["delta_20d_bp"].round(2),
        "YTD变动(BP)": latest["delta_ytd_bp"].round(2),
        pct_label: latest[pct_col].round(1),
    })
    if pct_col != "pct_since_2015":
        out["2015至今分位(%)"] = latest["pct_since_2015"].round(1)
    if pct_col != "pct_post_2023h2":
        out["化债后分位(%)"] = latest["pct_post_2023h2"].round(1)
    return out


def pick_primary_rating_spread(metrics_df: pd.DataFrame, tenor: str = "3Y") -> str | None:
    """Select AA(2)-AAA if available, otherwise fall back to AA-AAA or AA--AAA."""
    sub = metrics_df[(metrics_df["metric_type"] == "rating_spread") & (metrics_df["tenor"] == tenor)]
    available = set(sub["rating"].unique())
    for candidate in ("AA(2)-AAA", "AA-AAA", "AA--AAA", "AA+-AAA"):
        if candidate in available:
            return candidate
    return None


def compute_funding_percentiles(
    funding_df: pd.DataFrame | None,
    *,
    full_cycle_start: str = "2015-01-01",
    min_coverage_ratio: float = 0.6,
) -> dict[str, Any]:
    """Compute latest values, 5D/20D changes (BP), and historical percentiles for DR007, R007, and R007-DR007."""
    if funding_df is None or funding_df.empty:
        return {}

    work = funding_df.copy()
    work["date"] = pd.to_datetime(work["date"]).dt.strftime("%Y-%m-%d")
    work["rate_pct"] = pd.to_numeric(work["rate_pct"], errors="coerce")
    work = work.dropna(subset=["date", "rate_key", "rate_pct"])
    if work.empty:
        return {}

    series_specs: list[tuple[str, str, pd.DataFrame, float]] = []
    for rk in ("DR007", "R007"):
        sub = (
            work[work["rate_key"] == rk][["date", "rate_pct"]]
            .drop_duplicates(subset=["date"], keep="last")
            .sort_values("date")
            .rename(columns={"rate_pct": "val"})
        )
        if not sub.empty:
            series_specs.append((rk, "%", sub, 100.0))

    dr = work[work["rate_key"] == "DR007"][["date", "rate_pct"]].drop_duplicates(subset=["date"], keep="last")
    r7 = work[work["rate_key"] == "R007"][["date", "rate_pct"]].drop_duplicates(subset=["date"], keep="last")
    if not dr.empty and not r7.empty:
        sp = pd.merge(r7, dr, on="date", how="inner", suffixes=("_r7", "_dr")).sort_values("date")
        sp["val"] = (sp["rate_pct_r7"] - sp["rate_pct_dr"]) * 100.0
        series_specs.append(("R007-DR007", "BP", sp[["date", "val"]], 1.0))

    out: dict[str, Any] = {}
    for key, unit, df_s, bp_mult in series_specs:
        dt_ser = pd.to_datetime(df_s["date"])
        vals = df_s["val"].astype(float)
        arr = vals.to_numpy(dtype="float64")
        pcts = compute_rolling_percentiles(dt_ser, vals, years_list=(1, 3), min_coverage_ratio=min_coverage_ratio)
        pct_2015 = _compute_regime_expanding_percentile(
            df_s["date"].tolist(),
            arr,
            full_cycle_start,
            max(120, int(round(250 * min_coverage_ratio))),
        )
        last_v = float(vals.iloc[-1])
        d5 = (last_v - float(vals.iloc[-6])) * bp_mult if len(vals) >= 6 else None
        d20 = (last_v - float(vals.iloc[-21])) * bp_mult if len(vals) >= 21 else None
        p1 = pcts[1].iloc[-1]
        p3 = pcts[3].iloc[-1]
        p_all = pct_2015[-1]
        out[key] = {
            "key": key,
            "unit": unit,
            "latest_date": str(df_s["date"].iloc[-1]),
            "latest_value": round(last_v, 4 if unit == "%" else 2),
            "delta_5d_bp": round(float(d5), 2) if d5 is not None else None,
            "delta_20d_bp": round(float(d20), 2) if d20 is not None else None,
            "pct_1y": round(float(p1), 1) if pd.notna(p1) else None,
            "pct_3y": round(float(p3), 1) if pd.notna(p3) else None,
            "pct_since_2015": round(float(p_all), 1) if pd.notna(p_all) else None,
        }
    return out


def detect_yield_anomalies(
    yield_df: pd.DataFrame | None,
    *,
    daily_jump_bp: float = 50.0,
    inversion_bp: float = 10.0,
    lookback_days: int = 120,
) -> dict[str, Any]:
    """Audit raw yield curves for non-positive values, daily jumps, and cross-rating inversions."""
    if yield_df is None or yield_df.empty:
        return {"total_count": 0, "recent_count": 0, "has_severe": False, "recent_items": []}

    work = yield_df.copy()
    work["date"] = pd.to_datetime(work["date"], errors="coerce").dt.strftime("%Y-%m-%d")
    work["yield_pct"] = pd.to_numeric(work["yield_pct"], errors="coerce")
    work = work.dropna(subset=["date", "curve_key", "tenor", "yield_pct"]).sort_values(["curve_key", "tenor", "date"])
    if work.empty:
        return {"total_count": 0, "recent_count": 0, "has_severe": False, "recent_items": []}

    max_dt = pd.to_datetime(work["date"].max())
    cutoff_str = (max_dt - pd.Timedelta(days=int(lookback_days))).strftime("%Y-%m-%d")
    items: list[dict[str, Any]] = []

    # 1. Non-positive yields
    bad_nonpos = work[work["yield_pct"] <= 0.0]
    for _, row in bad_nonpos.iterrows():
        items.append({
            "date": str(row["date"]),
            "anomaly_type": "非正收益率",
            "severity": "warning",
            "curve_or_pair": str(row["curve_key"]),
            "tenor": str(row["tenor"]),
            "detail": f"收益率异常={float(row['yield_pct']):.4f}%",
        })

    # 2. Single-day jump >= daily_jump_bp
    work["_prev_y"] = work.groupby(["curve_key", "tenor"])["yield_pct"].shift(1)
    work["_jump_bp"] = (work["yield_pct"] - work["_prev_y"]).abs() * 100.0
    jumps = work[work["_jump_bp"] >= float(daily_jump_bp)]
    for _, row in jumps.iterrows():
        diff_bp = (float(row["yield_pct"]) - float(row["_prev_y"])) * 100.0
        items.append({
            "date": str(row["date"]),
            "anomaly_type": "单日大幅跳变",
            "severity": "warning",
            "curve_or_pair": str(row["curve_key"]),
            "tenor": str(row["tenor"]),
            "detail": f"日变动 {diff_bp:+.1f} BP (前值 {float(row['_prev_y']):.4f}% → {float(row['yield_pct']):.4f}%)",
        })

    # 3. Cross-rating inversion among LGFV curves on same date & tenor
    lgfv_sub = work[work["curve_key"].str.startswith("LGFV_")]
    if not lgfv_sub.empty:
        piv = lgfv_sub.pivot_table(index=["date", "tenor"], columns="curve_key", values="yield_pct", aggfunc="last")
        pairs = [
            ("LGFV_AAA", "LGFV_AA+", "AAA>AA+"),
            ("LGFV_AA+", "LGFV_AA", "AA+>AA"),
            ("LGFV_AA", "LGFV_AA(2)", "AA>AA(2)"),
            ("LGFV_AA(2)", "LGFV_AA-", "AA(2)>AA-"),
        ]
        for hi_col, lo_col, pair_lbl in pairs:
            if hi_col not in piv.columns or lo_col not in piv.columns:
                continue
            inv_bp = (piv[hi_col] - piv[lo_col]) * 100.0
            bad_idx = inv_bp[inv_bp >= float(inversion_bp)].index
            for dt_s, ten_s in bad_idx:
                val_bp = float(inv_bp.loc[(dt_s, ten_s)])
                items.append({
                    "date": str(dt_s),
                    "anomaly_type": "评级收益率倒挂",
                    "severity": "info",
                    "curve_or_pair": pair_lbl,
                    "tenor": str(ten_s),
                    "detail": f"{hi_col} 高于 {lo_col} {val_bp:.1f} BP",
                })

    items.sort(key=lambda x: (x["date"], x["anomaly_type"], x["curve_or_pair"]), reverse=True)
    recent_items = [it for it in items if it["date"] >= cutoff_str]
    has_severe = any(it["severity"] == "warning" for it in recent_items)
    return {
        "total_count": int(len(items)),
        "recent_count": int(len(recent_items)),
        "lookback_days": int(lookback_days),
        "has_severe": has_severe,
        "recent_items": recent_items[:50],
    }
