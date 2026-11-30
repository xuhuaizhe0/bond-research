"""Interactive Plotly charts for the V1.5 LGFV pricing & spread research workbench."""

from __future__ import annotations

from typing import Any, Sequence

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

TIMEFRAME_OFFSETS: dict[str, pd.DateOffset | str | None] = {
    "近6个月": pd.DateOffset(months=6),
    "近1年": pd.DateOffset(years=1),
    "近3年": pd.DateOffset(years=3),
    "近5年": pd.DateOffset(years=5),
    "2023H2化债后": "2023-07-01",
    "2015年至今": "2015-01-01",
    "全部": None,
}

RATING_COLORS: dict[str, str] = {
    "AAA": "#1d4ed8",
    "AA+": "#0284c7",
    "AA": "#0d9488",
    "AA(2)": "#d97706",
    "AA-": "#dc2626",
    "CDB": "#475569",
    "CGB": "#64748b",
}

ADJ_COLORS: dict[str, str] = {
    "AA+-AAA": "#0284c7",
    "AA-AA+": "#0d9488",
    "AA(2)-AA": "#d97706",
    "AA--AA(2)": "#dc2626",
}


def filter_by_timeframe(df: pd.DataFrame, timeframe: str) -> pd.DataFrame:
    """Filter a DataFrame by relative offset or fixed regime start date."""
    if df is None or df.empty:
        return df
    spec = TIMEFRAME_OFFSETS.get(timeframe)
    if spec is None:
        return df.copy()
    if isinstance(spec, str):
        return df[df["date"] >= spec].copy()
    dt = pd.to_datetime(df["date"])
    cutoff = (dt.max() - spec).strftime("%Y-%m-%d")
    return df[df["date"] >= cutoff].copy()


def _empty_figure(title: str, message: str = "暂无匹配数据") -> go.Figure:
    fig = go.Figure()
    fig.add_annotation(
        text=message,
        xref="paper",
        yref="paper",
        x=0.5,
        y=0.5,
        showarrow=False,
        font=dict(size=14, color="#64748b"),
    )
    fig.update_layout(title=title, template="plotly_white", height=400)
    return fig


def _add_percentile_hlines(fig: go.Figure, series: pd.Series, label_prefix: str, *, row: int | None = None) -> None:
    clean = pd.to_numeric(series, errors="coerce").dropna()
    if clean.empty:
        return
    q10, q50, q90 = np.percentile(clean.to_numpy(dtype="float64"), [10, 50, 90])
    specs = [
        (q10, f"{label_prefix} 10%分位: {q10:.1f} BP", "#2563eb", "dot"),
        (q50, f"{label_prefix} 中位数: {q50:.1f} BP", "#475569", "dash"),
        (q90, f"{label_prefix} 90%分位: {q90:.1f} BP", "#ea580c", "dot"),
    ]
    for y_val, text, color, dash in specs:
        kwargs: dict[str, Any] = dict(
            y=float(y_val),
            line=dict(color=color, width=1.2, dash=dash),
            annotation_text=text,
            annotation_position="top right",
            annotation_font=dict(size=10, color=color),
            annotation=dict(bgcolor="rgba(255,255,255,0.86)", borderpad=2),
        )
        if row is not None:
            kwargs["row"] = row
            kwargs["col"] = 1
        fig.add_hline(**kwargs)


def _overlay_events(fig: go.Figure, min_date: str, max_date: str, events: Sequence[dict[str, Any]] | None) -> None:
    if not events:
        return
    for idx, ev in enumerate(events):
        ev_dt = str(ev.get("date", ""))
        if not ev_dt or ev_dt < min_date or ev_dt > max_date:
            continue
        fig.add_vline(
            x=ev_dt,
            line=dict(color="#64748b", width=1.1, dash="dashdot"),
        )
        fig.add_annotation(
            x=ev_dt,
            y=0.98 - (idx % 3) * 0.08,
            xref="x",
            yref="paper",
            text=str(ev.get("name", ev_dt)),
            showarrow=False,
            xanchor="left",
            font=dict(size=10, color="#334155"),
            bgcolor="rgba(255,255,255,0.8)",
        )


def plot_credit_spread_history(
    metrics_df: pd.DataFrame,
    *,
    benchmark: str = "CDB",
    tenor: str = "3Y",
    highlight_rating: str = "AA(2)",
    timeframe: str = "近3年",
    ratings_order: Sequence[str] = ("AAA", "AA+", "AA", "AA(2)", "AA-"),
    events: Sequence[dict[str, Any]] | None = None,
) -> go.Figure:
    """Plot multi-rating credit spread history with quantile lines and optional event markers."""
    bench_name = "国开债" if benchmark == "CDB" else "国债"
    title = f"分评级城投债信用利差走势（{tenor}，基准：{bench_name}）"

    sub = metrics_df[
        (metrics_df["metric_type"] == "credit_spread")
        & (metrics_df["benchmark"] == benchmark)
        & (metrics_df["tenor"] == tenor)
    ]
    sub = filter_by_timeframe(sub, timeframe)
    if sub.empty:
        return _empty_figure(title)

    fig = go.Figure()
    available = set(sub["rating"].unique())
    ordered = [r for r in ratings_order if r in available] + [r for r in sorted(available) if r not in ratings_order]

    for rating in ordered:
        r_df = sub[sub["rating"] == rating].sort_values("date")
        is_hl = rating == highlight_rating
        fig.add_trace(
            go.Scatter(
                x=r_df["date"],
                y=r_df["value_bp"],
                mode="lines",
                name=rating,
                line=dict(color=RATING_COLORS.get(rating), width=2.6 if is_hl else 1.8),
                hovertemplate="%{x}<br>" + rating + ": %{y:.2f} BP<extra></extra>",
            )
        )

    ref_rating = highlight_rating if highlight_rating in available else ordered[0]
    _add_percentile_hlines(fig, sub[sub["rating"] == ref_rating]["value_bp"], ref_rating)
    _overlay_events(fig, str(sub["date"].min()), str(sub["date"].max()), events)

    fig.update_layout(
        title=dict(text=title, font=dict(size=14)),
        template="plotly_white",
        height=470,
        hovermode="x unified",
        yaxis_title="信用利差 (BP)",
        xaxis_title="",
        legend=dict(orientation="h", yanchor="top", y=-0.12, xanchor="center", x=0.5),
        margin=dict(l=55, r=25, t=54, b=72),
    )
    return fig


def plot_rating_spread_monitor(
    metrics_df: pd.DataFrame,
    *,
    pair: str = "AA(2)-AAA",
    tenor: str = "3Y",
    timeframe: str = "近3年",
    repricing_threshold: float = 15.0,
) -> go.Figure:
    """Plot rating spread level (top) and 20D change impulse vs alert threshold (bottom)."""
    title = f"等级利差与20日脉冲：{pair}（{tenor}）"
    sub = metrics_df[
        (metrics_df["metric_type"] == "rating_spread")
        & (metrics_df["rating"] == pair)
        & (metrics_df["tenor"] == tenor)
    ].sort_values("date")
    sub = filter_by_timeframe(sub, timeframe)
    if sub.empty:
        return _empty_figure(title)

    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.08,
        row_heights=[0.62, 0.38],
        subplot_titles=(f"{pair} 利差水平 (BP)", "近20个交易日变动速率 (BP)"),
    )

    fig.add_trace(
        go.Scatter(
            x=sub["date"],
            y=sub["value_bp"],
            mode="lines",
            name=f"{pair} ({tenor})",
            line=dict(color="#b45309", width=2.2),
            hovertemplate="%{x}<br>利差: %{y:.2f} BP<extra></extra>",
        ),
        row=1,
        col=1,
    )
    _add_percentile_hlines(fig, sub["value_bp"], pair, row=1)

    delta_vals = pd.to_numeric(sub["delta_20d_bp"], errors="coerce").fillna(0.0)
    bar_colors = ["#dc2626" if v >= 0 else "#16a34a" for v in delta_vals]
    fig.add_trace(
        go.Bar(
            x=sub["date"],
            y=delta_vals,
            name="20日变动(BP)",
            marker_color=bar_colors,
            opacity=0.82,
            hovertemplate="%{x}<br>20日变动: %{y:+.2f} BP<extra></extra>",
        ),
        row=2,
        col=1,
    )
    fig.add_hline(
        y=float(repricing_threshold),
        row=2,
        col=1,
        line=dict(color="#dc2626", width=1.5, dash="dash"),
        annotation_text=f"重定价警戒线 +{repricing_threshold:.0f} BP",
        annotation_position="top left",
        annotation_font=dict(size=11, color="#dc2626"),
    )
    fig.add_hline(y=0.0, row=2, col=1, line=dict(color="#94a3b8", width=1.0))

    fig.update_layout(
        title=dict(text=title, font=dict(size=14)),
        template="plotly_white",
        height=500,
        hovermode="x unified",
        showlegend=False,
        margin=dict(l=55, r=25, t=72, b=40),
    )
    fig.update_yaxes(title_text="利差 (BP)", row=1, col=1)
    fig.update_yaxes(title_text="20日变动 (BP)", row=2, col=1)
    return fig


def plot_term_spread_history(
    metrics_df: pd.DataFrame,
    *,
    term_pair: str = "5Y-1Y",
    timeframe: str = "近3年",
    ratings_order: Sequence[str] = ("AAA", "AA+", "AA", "AA(2)", "AA-"),
    include_benchmarks: bool = True,
) -> go.Figure:
    """Plot nominal term spread (e.g. 5Y-1Y) across LGFV ratings and optional benchmarks."""
    title = f"城投债分评级名义期限利差走势（{term_pair}）"
    sub = metrics_df[(metrics_df["metric_type"] == "term_spread") & (metrics_df["tenor"] == term_pair)]
    sub = filter_by_timeframe(sub, timeframe)
    if sub.empty:
        return _empty_figure(title)

    fig = go.Figure()
    available = set(sub["rating"].unique())
    ordered = [r for r in ratings_order if r in available]
    if include_benchmarks:
        for b in ("CDB", "CGB"):
            if b in available:
                ordered.append(b)

    for label in ordered:
        r_df = sub[sub["rating"] == label].sort_values("date")
        is_bench = label in ("CDB", "CGB")
        fig.add_trace(
            go.Scatter(
                x=r_df["date"],
                y=r_df["value_bp"],
                mode="lines",
                name="国开债(参考)" if label == "CDB" else ("国债(参考)" if label == "CGB" else label),
                line=dict(
                    color=RATING_COLORS.get(label),
                    width=1.5 if is_bench else 2.0,
                    dash="dash" if is_bench else "solid",
                ),
                hovertemplate="%{x}<br>" + label + f" ({term_pair}): " + "%{y:.2f} BP<extra></extra>",
            )
        )

    fig.add_hline(y=0.0, line=dict(color="#94a3b8", width=1.0, dash="dot"))
    fig.update_layout(
        title=dict(text=title, font=dict(size=14)),
        template="plotly_white",
        height=440,
        hovermode="x unified",
        yaxis_title="期限利差 (BP)",
        xaxis_title="",
        legend=dict(orientation="h", yanchor="top", y=-0.14, xanchor="center", x=0.5),
        margin=dict(l=55, r=25, t=54, b=74),
    )
    return fig


def plot_cts_decomposition(
    metrics_df: pd.DataFrame,
    *,
    benchmark: str = "CDB",
    rating: str = "AA(2)",
    term_pair: str = "5Y-1Y",
    timeframe: str = "近3年",
) -> go.Figure:
    """Plot decomposition: Nominal Term Spread = Benchmark Term Spread + Pure Credit Term Spread (CTS)."""
    bench_name = "国开债" if benchmark == "CDB" else "国债"
    title = f"纯信用期限利差（CTS）拆解：{rating}（{term_pair}，基准：{bench_name}）"

    sub = metrics_df[
        (metrics_df["metric_type"] == "credit_term_spread")
        & (metrics_df["benchmark"] == benchmark)
        & (metrics_df["rating"] == rating)
        & (metrics_df["tenor"] == term_pair)
    ].sort_values("date")
    sub = filter_by_timeframe(sub, timeframe)
    if sub.empty:
        return _empty_figure(title)

    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=sub["date"],
            y=sub["yield_pct"],
            mode="lines",
            name=f"城投名义期限利差 ({rating} {term_pair})",
            line=dict(color="#1d4ed8", width=2.0),
            hovertemplate="%{x}<br>城投名义期限利差: %{y:.2f} BP<extra></extra>",
        )
    )
    fig.add_trace(
        go.Scatter(
            x=sub["date"],
            y=sub["bench_yield_pct"],
            mode="lines",
            name=f"基准利率期限利差 ({bench_name} {term_pair})",
            line=dict(color="#64748b", width=1.8, dash="dash"),
            hovertemplate="%{x}<br>基准期限利差: %{y:.2f} BP<extra></extra>",
        )
    )
    fig.add_trace(
        go.Scatter(
            x=sub["date"],
            y=sub["value_bp"],
            mode="lines",
            name="纯信用期限利差 (CTS)",
            fill="tozeroy",
            fillcolor="rgba(217, 119, 6, 0.16)",
            line=dict(color="#d97706", width=2.4),
            hovertemplate="%{x}<br>纯信用期限利差 CTS: %{y:.2f} BP<extra></extra>",
        )
    )
    fig.add_hline(y=0.0, line=dict(color="#94a3b8", width=1.0))
    fig.update_layout(
        title=dict(text=title, font=dict(size=14)),
        template="plotly_white",
        height=440,
        hovermode="x unified",
        yaxis_title="利差 (BP)",
        legend=dict(orientation="h", yanchor="top", y=-0.13, xanchor="center", x=0.5),
        margin=dict(l=55, r=25, t=54, b=72),
    )
    return fig


def plot_adjacent_rating_spreads(
    metrics_df: pd.DataFrame,
    *,
    tenor: str = "3Y",
    timeframe: str = "近3年",
) -> go.Figure:
    """Plot adjacent rating step spreads (AA+-AAA, AA-AA+, AA(2)-AA, AA--AA(2))."""
    title = f"相邻评级阶梯利差走势（{tenor}）"
    sub = metrics_df[
        (metrics_df["metric_type"] == "adjacent_rating_spread")
        & (metrics_df["tenor"] == tenor)
    ]
    sub = filter_by_timeframe(sub, timeframe)
    if sub.empty:
        return _empty_figure(title)

    fig = go.Figure()
    order = ["AA+-AAA", "AA-AA+", "AA(2)-AA", "AA--AA(2)"]
    available = set(sub["rating"].unique())
    for pair in [p for p in order if p in available]:
        r_df = sub[sub["rating"] == pair].sort_values("date")
        fig.add_trace(
            go.Scatter(
                x=r_df["date"],
                y=r_df["value_bp"],
                mode="lines",
                name=pair,
                line=dict(color=ADJ_COLORS.get(pair), width=2.0),
                hovertemplate="%{x}<br>" + pair + ": %{y:.2f} BP<extra></extra>",
            )
        )

    fig.update_layout(
        title=dict(text=title, font=dict(size=14)),
        template="plotly_white",
        height=440,
        hovermode="x unified",
        yaxis_title="阶梯利差 (BP)",
        legend=dict(orientation="h", yanchor="top", y=-0.14, xanchor="center", x=0.5),
        margin=dict(l=55, r=25, t=54, b=74),
    )
    return fig


def plot_funding_and_carry(
    funding_df: pd.DataFrame,
    metrics_df: pd.DataFrame,
    *,
    tenor: str = "3Y",
    timeframe: str = "近3年",
    ratings_order: Sequence[str] = ("AAA", "AA+", "AA", "AA(2)", "AA-"),
) -> go.Figure:
    """Plot DR007/R007 & stratification (top) and LGFV leverage carry vs R007 (bottom)."""
    title = f"银行间资金面（DR007/R007）与城投 {tenor} 杠杆息差监控"
    if funding_df is None or funding_df.empty:
        return _empty_figure(title, "未检测到资金面数据（需通过 iFinD 同步 DR007 / R007）")

    f_sub = filter_by_timeframe(funding_df, timeframe)
    c_sub = filter_by_timeframe(
        metrics_df[
            (metrics_df["metric_type"] == "leverage_carry")
            & (metrics_df["benchmark"] == "R007")
            & (metrics_df["tenor"] == tenor)
        ],
        timeframe,
    )
    fs_sub = filter_by_timeframe(
        metrics_df[metrics_df["metric_type"] == "funding_spread"],
        timeframe,
    )
    if f_sub.empty:
        return _empty_figure(title)

    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.1,
        row_heights=[0.48, 0.52],
        specs=[[{"secondary_y": True}], [{"secondary_y": False}]],
        subplot_titles=("资金利率 DR007 / R007 (%) 与非银分层利差 (BP)", f"城投债杠杆息差（{tenor} 到期收益率 - R007，BP）"),
    )

    for rk, color, dash in (("DR007", "#0284c7", "solid"), ("R007", "#7c3aed", "solid")):
        s = f_sub[f_sub["rate_key"] == rk].sort_values("date")
        if not s.empty:
            fig.add_trace(
                go.Scatter(x=s["date"], y=s["rate_pct"], name=rk, mode="lines", line=dict(color=color, width=1.8, dash=dash)),
                row=1,
                col=1,
                secondary_y=False,
            )

    if not fs_sub.empty:
        fs_sorted = fs_sub.sort_values("date")
        fig.add_trace(
            go.Bar(
                x=fs_sorted["date"],
                y=fs_sorted["value_bp"],
                name="R007-DR007 (BP)",
                marker_color="rgba(220, 38, 38, 0.25)",
            ),
            row=1,
            col=1,
            secondary_y=True,
        )

    available = set(c_sub["rating"].unique()) if not c_sub.empty else set()
    for rating in [r for r in ratings_order if r in available]:
        r_df = c_sub[c_sub["rating"] == rating].sort_values("date")
        fig.add_trace(
            go.Scatter(
                x=r_df["date"],
                y=r_df["value_bp"],
                name=f"{rating} 息差",
                mode="lines",
                line=dict(color=RATING_COLORS.get(rating), width=1.9),
            ),
            row=2,
            col=1,
        )

    fig.add_hline(y=0.0, row=2, col=1, line=dict(color="#dc2626", width=1.2, dash="dash"))
    fig.update_layout(
        title=dict(text=title, font=dict(size=14)),
        template="plotly_white",
        height=580,
        hovermode="x unified",
        legend=dict(orientation="h", yanchor="top", y=-0.10, xanchor="center", x=0.5),
        margin=dict(l=55, r=45, t=72, b=78),
    )
    fig.update_yaxes(title_text="利率 (%)", row=1, col=1, secondary_y=False)
    fig.update_yaxes(title_text="R007-DR007 (BP)", row=1, col=1, secondary_y=True)
    fig.update_yaxes(title_text="杠杆息差 (BP)", row=2, col=1)
    return fig


def plot_scenario_heatmap(matrix_df: pd.DataFrame, *, use_levered: bool = False) -> go.Figure:
    """Plot 2D scenario return heatmap (credit spread shift vs benchmark shift)."""
    title = f"持有期总收益情景矩阵（{'含杠杆' if use_levered else '无杠杆'}，单位：%）"
    if matrix_df.empty:
        return _empty_figure(title)

    z = matrix_df.to_numpy(dtype="float64")
    text = [[f"{val:+.2f}%" for val in row] for row in z]
    fig = go.Figure(
        data=go.Heatmap(
            z=z,
            x=list(matrix_df.columns),
            y=list(matrix_df.index),
            text=text,
            texttemplate="%{text}",
            colorscale="RdYlGn",
            zmid=0.0,
            colorbar=dict(title="总收益(%)"),
            hovertemplate="基准利率变动: %{x}<br>信用利差变动: %{y}<br>预计收益: %{z:+.2f}%<extra></extra>",
        )
    )
    fig.update_layout(
        title=title,
        template="plotly_white",
        height=430,
        xaxis_title="基准利率变动 (BP)",
        yaxis_title="信用利差变动 (BP)",
        margin=dict(l=70, r=30, t=60, b=55),
    )
    return fig


def plot_event_trajectories(
    traj_df: pd.DataFrame,
    *,
    metric_label: str = "AA(2) 3Y 信用利差",
) -> go.Figure:
    """Plot aligned event-window spread trajectories (T-20 to T+120 trading days)."""
    title = f"六大历史事件窗口利差变化轨迹对比（{metric_label}）"
    if traj_df is None or traj_df.empty:
        return _empty_figure(title)

    fig = go.Figure()
    palette = ["#1d4ed8", "#0d9488", "#d97706", "#dc2626", "#7c3aed", "#0284c7"]
    for idx, (ev_name, g) in enumerate(traj_df.groupby("event_name", sort=False)):
        g_sorted = g.sort_values("day_offset")
        ev_dt = str(g_sorted["event_date"].iloc[0])
        fig.add_trace(
            go.Scatter(
                x=g_sorted["day_offset"],
                y=g_sorted["delta_from_t0_bp"],
                mode="lines",
                name=f"{ev_name} ({ev_dt})",
                line=dict(color=palette[idx % len(palette)], width=2.2),
                hovertemplate="T%{x:+d}日<br>较T0变化: %{y:+.2f} BP<extra>" + ev_name + "</extra>",
            )
        )

    fig.add_vline(x=0, line=dict(color="#334155", width=1.4, dash="dash"))
    fig.add_hline(y=0.0, line=dict(color="#94a3b8", width=1.0, dash="dot"))
    fig.update_layout(
        title=dict(text=title, font=dict(size=14)),
        template="plotly_white",
        height=490,
        hovermode="x unified",
        xaxis_title="相对事件基准日 T0 交易日数",
        yaxis_title="较 T0 利差变化 (BP)",
        legend=dict(orientation="h", yanchor="top", y=-0.18, xanchor="center", x=0.5),
        margin=dict(l=55, r=25, t=54, b=94),
    )
    return fig
