"""V1.5 5-page Streamlit research workbench for China LGFV credit spread pricing."""

from __future__ import annotations

from pathlib import Path
import sys
from typing import Any

import pandas as pd
import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.calculator.alerts import AlertItem, evaluate_alerts
from src.calculator.events import build_event_trajectories, compute_event_study_summary
from src.calculator.scenario import (
    DEFAULT_MOD_DURATION_BY_TENOR,
    ScenarioInput,
    build_scenario_matrix,
    evaluate_return_scenario,
)
from src.calculator.spreads import (
    build_thermometer_table,
    pick_primary_rating_spread,
    resolve_pct_column,
)
from src.config import load_config, resolve_paths
from src.fetcher.manager import YieldDataManager
from src.visualizer.charts import (
    TIMEFRAME_OFFSETS,
    plot_adjacent_rating_spreads,
    plot_credit_spread_history,
    plot_cts_decomposition,
    plot_event_trajectories,
    plot_funding_and_carry,
    plot_rating_spread_monitor,
    plot_scenario_heatmap,
    plot_term_spread_history,
)
from src.visualizer.report import build_report_html

st.set_page_config(
    page_title="中国城投债信用利差定价研究系统 (V1.5)",
    page_icon="📊",
    layout="wide",
)

CATEGORY_BADGE = {
    "valuation": "估值",
    "liquidity": "流动性",
    "credit": "信用",
    "data": "数据",
}


@st.cache_data(ttl=300, show_spinner=False)
def load_dashboard_data() -> tuple[dict[str, Any], pd.DataFrame, pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    config = load_config()
    manager = YieldDataManager(config)
    metrics_df = manager.load_spread_metrics()
    funding_df = manager.load_funding_rates()
    rev_df = manager.load_revision_log()
    status = manager.load_status()
    return config, metrics_df, funding_df, rev_df, status


def _style_delta(val: object) -> str:
    if pd.isna(val):
        return "color: #94a3b8;"
    num = float(val)
    if num > 0:
        return "color: #dc2626; font-weight: 600;"
    if num < 0:
        return "color: #16a34a; font-weight: 600;"
    return "color: #334155;"


def _style_percentile(val: object) -> str:
    if pd.isna(val):
        return "color: #94a3b8;"
    num = float(val)
    if num < 10.0:
        return "background-color: #1e3a8a; color: #ffffff; font-weight: 700;"
    if num > 80.0:
        return "background-color: #ea580c; color: #ffffff; font-weight: 700;"
    if num < 25.0:
        return "background-color: #dbeafe; color: #1e3a8a;"
    if num > 65.0:
        return "background-color: #ffedd5; color: #9a3412;"
    return ""


def _render_alert_banners(alerts: list[AlertItem]) -> None:
    if not alerts:
        st.success("当前未触发估值、流动性、信用或数据质量预警。", icon="✅")
        return
    for alert in alerts:
        tag = CATEGORY_BADGE.get(alert.category, alert.category)
        msg = f"**[{tag}] {alert.title}**：{alert.detail}"
        if alert.level == "error":
            st.error(msg, icon="🚨")
        else:
            st.warning(msg, icon="⚠️")


def render_page_overview(
    config: dict[str, Any],
    metrics_df: pd.DataFrame,
    funding_df: pd.DataFrame,
    status: dict[str, Any],
    *,
    benchmark: str,
    tenor: str,
    tenor_options: list[str],
    timeframe: str,
    pct_window: int | str,
) -> None:
    ratings_order = list(config.get("target_ratings", ["AAA", "AA+", "AA", "AA(2)", "AA-"]))
    latest_dt = status.get("latest_trade_date") or str(metrics_df["date"].max())
    active_sources = ", ".join(status.get("active_sources", [])) or "-"
    xc = status.get("ifind_cross_check", {})
    xc_label = (
        f"通过 (最大偏差 {xc.get('max_diff_bp', '-')} BP)"
        if xc.get("status") == "ok"
        else str(xc.get("status", "未运行"))
    )

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("最新交易日", str(latest_dt))
    c2.metric("生效数据源", active_sources)
    c3.metric("iFinD 交叉核验", xc_label)
    c4.metric("已入库指标记录", f"{len(metrics_df):,}")

    alerts = evaluate_alerts(metrics_df, config, funding_df=funding_df, status=status)
    _render_alert_banners(alerts)

    st.divider()
    bench_name = "国开债" if benchmark == "CDB" else "国债"
    st.subheader(f"城投债估值温度计（多周期分位对照｜基准：{bench_name}）")
    therm_df = build_thermometer_table(
        metrics_df,
        benchmark=benchmark,
        tenors=tenor_options,
        ratings=ratings_order,
        pct_window=pct_window,
    )
    _, pct_label = resolve_pct_column(pct_window)
    pct_cols = [c for c in (pct_label, "2015至今分位(%)", "化债后分位(%)") if c in therm_df.columns]

    if not therm_df.empty:
        delta_cols = [c for c in ("近1周变动(BP)", "近1月变动(BP)", "YTD变动(BP)") if c in therm_df.columns]
        fmt_map = {
            "到期收益率(%)": "{:.4f}",
            "信用利差(BP)": "{:.2f}",
            **{c: "{:+.2f}" for c in delta_cols},
            **{c: "{:.1f}%" for c in pct_cols},
        }
        styled = (
            therm_df.style
            .format(fmt_map, na_rep="-")
            .map(_style_delta, subset=delta_cols)
            .map(_style_percentile, subset=pct_cols)
        )
        st.dataframe(styled, use_container_width=True, hide_index=True)
    else:
        st.warning("当前筛选条件下暂无估值温度计数据。")

    st.divider()
    st.subheader("分评级信用利差历史走势")
    c3_l, c3_r = st.columns([1.6, 2.0])
    available_ratings = [
        r for r in ratings_order
        if r in set(metrics_df[metrics_df["metric_type"] == "credit_spread"]["rating"].unique())
    ]
    default_hl = available_ratings.index("AA(2)") if "AA(2)" in available_ratings else 0
    with c3_l:
        highlight_rating = st.selectbox(
            "叠加 10% / 中位数 / 90% 分位线评级",
            options=available_ratings or ratings_order,
            index=default_hl,
        )
    with c3_r:
        show_events = st.checkbox("在图上叠加六大历史事件标记", value=True)

    fig_credit = plot_credit_spread_history(
        metrics_df,
        benchmark=benchmark,
        tenor=tenor,
        highlight_rating=highlight_rating,
        timeframe=timeframe,
        ratings_order=ratings_order,
        events=config.get("historical_events") if show_events else None,
    )
    st.plotly_chart(fig_credit, use_container_width=True)


def render_page_structure_and_funding(
    config: dict[str, Any],
    metrics_df: pd.DataFrame,
    funding_df: pd.DataFrame,
    *,
    benchmark: str,
    tenor: str,
    timeframe: str,
) -> None:
    ratings_order = list(config.get("target_ratings", ["AAA", "AA+", "AA", "AA(2)", "AA-"]))
    repricing_thr = float(config.get("alerts", {}).get("repricing_20d_bp_threshold", 15.0))

    st.subheader("1. 纯信用期限利差拆解（CTS = 城投期限利差 − 基准期限利差）")
    s1, s2 = st.columns([1.5, 1.5])
    with s1:
        cts_rating = st.selectbox(
            "选择城投评级",
            options=ratings_order,
            index=ratings_order.index("AA(2)") if "AA(2)" in ratings_order else 0,
            key="cts_rating",
        )
    with s2:
        cts_pair = st.selectbox("期限利差结构", options=["5Y-1Y", "3Y-1Y"], index=0, key="cts_pair")

    cts_sub = metrics_df[
        (metrics_df["metric_type"] == "credit_term_spread")
        & (metrics_df["benchmark"] == benchmark)
        & (metrics_df["rating"] == cts_rating)
        & (metrics_df["tenor"] == cts_pair)
    ].sort_values("date")
    if not cts_sub.empty:
        latest_cts = cts_sub.iloc[-1]
        m1, m2, m3, m4 = st.columns(4)
        m1.metric(f"城投名义期限利差 ({cts_pair})", f"{float(latest_cts['yield_pct']):.1f} BP")
        m2.metric(f"无风险基准期限利差 ({benchmark})", f"{float(latest_cts['bench_yield_pct']):.1f} BP")
        m3.metric("纯信用期限利差 (CTS)", f"{float(latest_cts['value_bp']):.1f} BP", f"{float(latest_cts['delta_20d_bp']):+.1f} BP (20D)")
        p3 = latest_cts.get("pct_3y")
        m4.metric("CTS 近3年分位", f"{float(p3):.1f}%" if pd.notna(p3) else "-")

    fig_cts = plot_cts_decomposition(
        metrics_df,
        benchmark=benchmark,
        rating=cts_rating,
        term_pair=cts_pair,
        timeframe=timeframe,
    )
    st.plotly_chart(fig_cts, use_container_width=True)

    fig_term = plot_term_spread_history(
        metrics_df,
        term_pair=cts_pair,
        timeframe=timeframe,
        ratings_order=ratings_order,
        include_benchmarks=True,
    )
    st.plotly_chart(fig_term, use_container_width=True)

    st.divider()
    st.subheader("2. 等级利差剪刀差与相邻评级阶梯拆分")
    col_l, col_r = st.columns(2)
    with col_l:
        rs_sub = metrics_df[metrics_df["metric_type"] == "rating_spread"]
        rs_pairs = [p for p in ("AA(2)-AAA", "AA-AAA", "AA--AAA", "AA+-AAA") if p in set(rs_sub["rating"].unique())]
        default_pair = pick_primary_rating_spread(metrics_df, tenor="3Y") or (rs_pairs[0] if rs_pairs else "AA(2)-AAA")
        selected_pair = st.selectbox(
            "下沉等级利差组合",
            options=rs_pairs or ["AA(2)-AAA"],
            index=rs_pairs.index(default_pair) if default_pair in rs_pairs else 0,
        )
        pair_latest = rs_sub[(rs_sub["rating"] == selected_pair) & (rs_sub["tenor"] == tenor)].sort_values("date")
        if not pair_latest.empty:
            r_last = pair_latest.iloc[-1]
            z_txt = f"{float(r_last['delta_20d_zscore']):+.2f}" if pd.notna(r_last.get("delta_20d_zscore")) else "-"
            st.caption(f"最新 {selected_pair} ({tenor})：**{float(r_last['value_bp']):.2f} BP** ｜ 20日变动：**{float(r_last['delta_20d_bp']):+.2f} BP** ｜ 3Y变动 Z-score：**{z_txt}**")
        fig_rs = plot_rating_spread_monitor(
            metrics_df,
            pair=selected_pair,
            tenor=tenor,
            timeframe=timeframe,
            repricing_threshold=repricing_thr,
        )
        st.plotly_chart(fig_rs, use_container_width=True)

    with col_r:
        fig_adj = plot_adjacent_rating_spreads(metrics_df, tenor=tenor, timeframe=timeframe)
        st.plotly_chart(fig_adj, use_container_width=True)

    st.divider()
    st.subheader("3. 银行间资金面（DR007/R007）与杠杆息差")
    fig_fund = plot_funding_and_carry(
        funding_df,
        metrics_df,
        tenor=tenor,
        timeframe=timeframe,
        ratings_order=ratings_order,
    )
    st.plotly_chart(fig_fund, use_container_width=True)


def render_page_scenario(
    config: dict[str, Any],
    metrics_df: pd.DataFrame,
    funding_df: pd.DataFrame,
    *,
    benchmark: str,
) -> None:
    st.subheader("城投债持有期收益与盈亏平衡利差测算器")
    st.caption("支持一键载入最新曲线到期收益率与参考久期，实时拆解票息、无风险利率与信用利差久期损益。")

    ratings_order = list(config.get("target_ratings", ["AAA", "AA+", "AA", "AA(2)", "AA-"]))
    latest_credit = (
        metrics_df[
            (metrics_df["metric_type"] == "credit_spread")
            & (metrics_df["benchmark"] == benchmark)
            & (metrics_df["tenor"].isin(["1Y", "2Y", "3Y", "5Y", "7Y", "10Y"]))
        ]
        .sort_values("date")
        .groupby(["rating", "tenor"], as_index=False)
        .last()
    )

    latest_r007 = 1.50
    if funding_df is not None and not funding_df.empty:
        r7 = funding_df[funding_df["rate_key"] == "R007"].sort_values("date")
        if not r7.empty:
            latest_r007 = float(r7["rate_pct"].iloc[-1])

    p1, p2, p3 = st.columns([1.2, 1.2, 1.6])
    with p1:
        tpl_rating = st.selectbox("快速载入评级", options=ratings_order, index=ratings_order.index("AA(2)") if "AA(2)" in ratings_order else 0)
    with p2:
        tpl_tenor = st.selectbox("快速载入期限", options=["1Y", "2Y", "3Y", "5Y", "7Y", "10Y"], index=2)
    matched = latest_credit[(latest_credit["rating"] == tpl_rating) & (latest_credit["tenor"] == tpl_tenor)]
    default_ytm = float(matched["yield_pct"].iloc[0]) if not matched.empty else 2.20
    default_dur = DEFAULT_MOD_DURATION_BY_TENOR.get(tpl_tenor, 2.75)
    with p3:
        st.info(f"当前曲线参考：{tpl_rating} ({tpl_tenor}) YTM = **{default_ytm:.4f}%** ｜ 参考久期 ≈ **{default_dur:.2f} 年** ｜ 最新 R007 = **{latest_r007:.4f}%**")

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        ytm_pct = st.number_input("组合到期收益率 (%)", min_value=0.0, max_value=15.0, value=round(default_ytm, 4), step=0.05, format="%.4f")
        mod_duration = st.number_input("修正久期 (年)", min_value=0.1, max_value=20.0, value=float(default_dur), step=0.1, format="%.2f")
    with c2:
        horizon_label = st.selectbox("持有时间", options=["1个月", "3个月", "6个月", "1年"], index=3)
        horizon_months = {"1个月": 1.0, "3个月": 3.0, "6个月": 6.0, "1年": 12.0}[horizon_label]
        bench_shift_bp = st.slider("基准利率变化 (BP)", min_value=-100, max_value=100, value=0, step=5)
    with c3:
        spread_shift_bp = st.slider("信用利差变化 (BP)", min_value=-100, max_value=150, value=30, step=5)
        leverage_ratio = st.slider("杠杆倍数 (1.0=无杠杆)", min_value=1.0, max_value=2.0, value=1.0, step=0.1)
    with c4:
        funding_rate_pct = st.number_input("回购融资成本 R007 (%)", min_value=0.0, max_value=10.0, value=round(latest_r007, 4), step=0.05, format="%.4f")
        show_levered_matrix = st.checkbox("热力图按杠杆后收益展示", value=(leverage_ratio > 1.0))

    inp = ScenarioInput(
        ytm_pct=ytm_pct,
        mod_duration=mod_duration,
        horizon_months=horizon_months,
        bench_shift_bp=float(bench_shift_bp),
        spread_shift_bp=float(spread_shift_bp),
        leverage_ratio=leverage_ratio,
        funding_rate_pct=funding_rate_pct,
    )
    res = evaluate_return_scenario(inp)

    k1, k2, k3, k4, k5 = st.columns(5)
    k1.metric("预计总收益(无杠杆)", f"{res.unlevered_total_return_pct:+.2f}%")
    k2.metric("静态持有收益", f"{res.static_carry_pct:+.2f}%")
    k3.metric("基准利率变动贡献", f"{res.bench_rate_pnl_pct:+.2f}%")
    k4.metric("信用利差变动贡献", f"{res.spread_pnl_pct:+.2f}%")
    k5.metric("盈亏平衡利差走阔", f"{res.breakeven_spread_bp:+.1f} BP")

    if leverage_ratio > 1.0:
        st.info(
            f"**{leverage_ratio:.1f} 倍杠杆测算**：融资成本扣减 **{res.funding_cost_pct:.2f}%**，杠杆后预计持有期总收益为 **{res.levered_total_return_pct:+.2f}%**。"
        )

    matrix = build_scenario_matrix(inp, use_levered=show_levered_matrix)
    fig_hm = plot_scenario_heatmap(matrix, use_levered=show_levered_matrix)
    st.plotly_chart(fig_hm, use_container_width=True)
    st.caption("口径说明：采用收益率乘持有期及修正久期一阶线性近似，未计入凸性、骑乘效应、交易费用与违约信用损失，不代表实际产品净值回报。")


def render_page_events(
    config: dict[str, Any],
    metrics_df: pd.DataFrame,
    *,
    benchmark: str,
    tenor: str,
) -> None:
    st.subheader("六大历史信用与政策事件复盘（T-20 至 T+120 交易日）")
    events = config.get("historical_events", [])
    ratings_order = list(config.get("target_ratings", ["AAA", "AA+", "AA", "AA(2)", "AA-"]))

    e1, e2, e3 = st.columns(3)
    with e1:
        ev_metric = st.selectbox(
            "复盘指标类型",
            options=["credit_spread", "rating_spread", "credit_term_spread"],
            format_func=lambda m: {
                "credit_spread": "信用利差 (LGFV - 基准)",
                "rating_spread": "等级利差 (下沉 - AAA)",
                "credit_term_spread": "纯信用期限利差 (CTS)",
            }[m],
            index=0,
        )
    with e2:
        if ev_metric == "rating_spread":
            ev_rating = st.selectbox("评级组合", options=["AA(2)-AAA", "AA-AAA", "AA--AAA", "AA+-AAA"], index=0)
            ev_bench = "AAA"
        else:
            ev_rating = st.selectbox("城投评级", options=ratings_order, index=ratings_order.index("AA(2)") if "AA(2)" in ratings_order else 0)
            ev_bench = benchmark
    with e3:
        if ev_metric == "credit_term_spread":
            ev_tenor = st.selectbox("期限结构", options=["5Y-1Y", "3Y-1Y"], index=0)
        else:
            ev_tenor = st.selectbox("期限节点", options=["1Y", "3Y", "5Y"], index=1)

    summary_df = compute_event_study_summary(
        metrics_df,
        events,
        metric_type=ev_metric,
        benchmark=ev_bench,
        rating=ev_rating,
        tenor=ev_tenor,
    )
    if not summary_df.empty:
        delta_cols = [c for c in summary_df.columns if "变动" in c or "最大走阔" in c]
        fmt_map = {"T0利差(BP)": "{:.2f}", **{c: "{:+.2f}" for c in delta_cols}}
        styled = summary_df.style.format(fmt_map, na_rep="-").map(_style_delta, subset=delta_cols)
        st.dataframe(styled, use_container_width=True, hide_index=True)

        traj_df = build_event_trajectories(
            metrics_df,
            events,
            metric_type=ev_metric,
            benchmark=ev_bench,
            rating=ev_rating,
            tenor=ev_tenor,
        )
        fig_traj = plot_event_trajectories(traj_df, metric_label=f"{ev_rating} {ev_tenor}")
        st.plotly_chart(fig_traj, use_container_width=True)
    else:
        st.warning("当前选择的指标在历史事件窗口内暂无足够数据。")


def render_page_quality(
    status: dict[str, Any],
    rev_df: pd.DataFrame,
) -> None:
    st.subheader("数据源覆盖与质量台账")
    q_report = status.get("curve_quality_report", [])
    if q_report:
        q_df = pd.DataFrame(q_report)
        display_df = pd.DataFrame({
            "序列代码": q_df["series_key"],
            "序列名称": q_df["series_name"],
            "类别": q_df["category"],
            "编制机构": q_df["provider"],
            "生效来源": q_df["sources"].map(lambda x: ", ".join(x) if isinstance(x, list) else str(x)),
            "最早日期": q_df["earliest_date"],
            "最新日期": q_df["latest_date"],
            "交易日数": q_df["trading_days"],
            "缺口天数": q_df["missing_dates_count"],
            "缺失率(%)": q_df["missing_rate_pct"],
            "质量状态": q_df["quality_status"],
            "最近更新": q_df["updated_at"],
        })
        st.dataframe(display_df, use_container_width=True, hide_index=True)
    else:
        st.info("暂无分曲线质量报告，请运行一次数据更新以生成。")

    xc = status.get("ifind_cross_check", {})
    with st.expander("iFinD 交叉核验与本次更新窗口详情", expanded=True):
        st.json({
            "latest_trade_date": status.get("latest_trade_date"),
            "earliest_trade_date": status.get("earliest_trade_date"),
            "total_yield_rows": status.get("total_yield_rows"),
            "total_funding_rows": status.get("total_funding_rows"),
            "total_metric_rows": status.get("total_metric_rows"),
            "revisions_recorded": status.get("revisions_recorded"),
            "ifind_cross_check": xc,
            "adapter_errors": status.get("adapter_errors"),
        })

    st.subheader("历史估值修订记录（Revision Log）")
    if rev_df is not None and not rev_df.empty:
        st.dataframe(rev_df.sort_values("revised_at", ascending=False).head(200), use_container_width=True, hide_index=True)
    else:
        st.info("当前尚无触发历史数值修订的记录（回溯窗口内数值无变动时保持为空）。")


def main() -> None:
    config, metrics_df, funding_df, rev_df, status = load_dashboard_data()
    paths = resolve_paths(config)

    st.sidebar.title("城投债定价研究台 V1.5")
    page = st.sidebar.radio(
        "研究模块",
        options=[
            "01 市场总览",
            "02 信用结构与资金面",
            "03 收益情景测算",
            "04 历史事件复盘",
            "05 数据覆盖与质量台账",
        ],
        index=0,
    )

    st.sidebar.divider()
    timeframe = st.sidebar.selectbox("时间范围", options=list(TIMEFRAME_OFFSETS.keys()), index=2)
    bench_choice = st.sidebar.selectbox(
        "无风险基准",
        options=["CDB", "CGB"],
        format_func=lambda x: "中债国开债 (首选)" if x == "CDB" else "中债国债 (辅助)",
        index=0,
    )
    show_extra_tenors = st.sidebar.checkbox("扩展期限 (2Y/7Y/10Y)", value=False)
    tenor_options = (
        ["1Y", "2Y", "3Y", "5Y", "7Y", "10Y"]
        if show_extra_tenors
        else list(config.get("display_tenors", ["1Y", "3Y", "5Y"]))
    )
    tenor = st.sidebar.selectbox("核心期限", options=tenor_options, index=tenor_options.index("3Y") if "3Y" in tenor_options else 0)
    pct_window = st.sidebar.selectbox(
        "主分位数窗口",
        options=[1, 3, 5, "since_2015", "post_2023h2"],
        format_func=lambda w: {
            1: "近 1 年",
            3: "近 3 年",
            5: "近 5 年",
            "since_2015": "2015年至今 (完整周期)",
            "post_2023h2": "2023H2至今 (化债后)",
        }[w],
        index=1,
    )

    st.sidebar.divider()
    if st.sidebar.button("立即增量更新数据", type="primary", use_container_width=True):
        with st.spinner("正在执行分曲线增量拉取与指标重算..."):
            try:
                manager = YieldDataManager(config, paths)
                new_status = manager.update(mode="incremental", source="auto")
                st.cache_data.clear()
                st.sidebar.success(f"更新完成：{new_status.get('latest_trade_date')}")
                st.rerun()
            except Exception as exc:
                st.sidebar.error(f"更新失败：{exc}")

    if not metrics_df.empty:
        latest_dt = status.get("latest_trade_date", "latest")
        report_html = build_report_html(
            metrics_df,
            status,
            config,
            funding_df=funding_df,
            benchmark=bench_choice,
            tenor=tenor,
            timeframe=timeframe,
            pct_window=pct_window,
        )
        st.sidebar.download_button(
            "导出监控简报 (HTML)",
            data=report_html.encode("utf-8"),
            file_name=f"lgfv_spread_report_{latest_dt}.html",
            mime="text/html",
            use_container_width=True,
        )
        st.sidebar.download_button(
            "导出全量指标 (CSV)",
            data=metrics_df.to_csv(index=False).encode("utf-8-sig"),
            file_name=f"lgfv_spread_metrics_{latest_dt}.csv",
            mime="text/csv",
            use_container_width=True,
        )

    st.title(f"中国城投债定价与信用利差研究系统 · {page}")

    if metrics_df.empty and page != "05 数据覆盖与质量台账":
        st.info("本地暂无数据，请点击左侧 **“立即增量更新数据”** 或在终端运行 `run_update.py --full`。")
        return

    if page == "01 市场总览":
        render_page_overview(
            config,
            metrics_df,
            funding_df,
            status,
            benchmark=bench_choice,
            tenor=tenor,
            tenor_options=tenor_options,
            timeframe=timeframe,
            pct_window=pct_window,
        )
    elif page == "02 信用结构与资金面":
        render_page_structure_and_funding(
            config,
            metrics_df,
            funding_df,
            benchmark=bench_choice,
            tenor=tenor,
            timeframe=timeframe,
        )
    elif page == "03 收益情景测算":
        render_page_scenario(config, metrics_df, funding_df, benchmark=bench_choice)
    elif page == "04 历史事件复盘":
        render_page_events(config, metrics_df, benchmark=bench_choice, tenor=tenor)
    else:
        render_page_quality(status, rev_df)


if __name__ == "__main__":
    main()
