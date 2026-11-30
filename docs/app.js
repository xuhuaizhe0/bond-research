/* Pure-static client-side engine for GitHub Pages (zero backend required) */

const STATE = {
  page: "overview",
  benchmark: "CDB",
  tenor: "3Y",
  timeframe: "近3年",
  pctWindow: "3",
  extraTenors: false,
  highlightRating: "AA(2)",
  showEvents: true,
  ctsRating: "AA(2)",
  ctsPair: "5Y-1Y",
  rsPair: "AA(2)-AAA",
  scHorizon: 12,
  evMetricType: "credit_spread",
  evRating: "AA(2)",
  evTenor: "3Y",
  btPair: "ALL",
  btRating: "AA(2)",
  btHorizon: "6M",
  mcIndicator: "TSF_STOCK_YOY",
  mcRating: "AA(2)",
  rgRating: "AA+",
  rgTenor: "3Y",
  boot: null,
  series: null,
  v2: null,
  v2Promise: null,
};

const RATING_COLORS = {
  AAA: "#1d4ed8",
  "AA+": "#0284c7",
  AA: "#0d9488",
  "AA(2)": "#d97706",
  "AA-": "#dc2626",
  CDB: "#475569",
  CGB: "#64748b",
};

const ADJ_COLORS = {
  "AA+-AAA": "#0284c7",
  "AA-AA+": "#0d9488",
  "AA(2)-AA": "#d97706",
  "AA--AA(2)": "#dc2626",
};

const CAT_LABELS = {
  valuation: "估值",
  liquidity: "流动性",
  credit: "信用",
  data: "数据",
};

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function fmtNum(val, digits = 2, signed = false, suffix = "") {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return "-";
  const num = Number(val);
  const sign = signed && num > 0 ? "+" : "";
  return `${sign}${num.toFixed(digits)}${suffix}`;
}

function showToast(msg, kind = "info", autoHideMs = 4500) {
  const el = document.getElementById("toastBanner");
  el.textContent = msg;
  el.className = `toast ${kind}`;
  if (autoHideMs > 0) {
    setTimeout(() => el.classList.add("hidden"), autoHideMs);
  }
}

function lastNonNull(arr) {
  if (!arr) return { idx: -1, val: null };
  for (let i = arr.length - 1; i >= 0; i--) {
    if (arr[i] !== null && arr[i] !== undefined) return { idx: i, val: arr[i] };
  }
  return { idx: -1, val: null };
}

function getTimeframeStartIdx(dates, timeframe) {
  if (!dates || dates.length === 0) return 0;
  if (timeframe === "全部") return 0;
  if (timeframe === "2015年至今") return dates.findIndex((d) => d >= "2015-01-01");
  if (timeframe === "2023H2化债后") return Math.max(0, dates.findIndex((d) => d >= "2023-07-01"));

  const maxDate = new Date(dates[dates.length - 1] + "T00:00:00");
  const d = new Date(maxDate.getTime());
  if (timeframe === "近6个月") d.setMonth(d.getMonth() - 6);
  else if (timeframe === "近1年") d.setFullYear(d.getFullYear() - 1);
  else if (timeframe === "近3年") d.setFullYear(d.getFullYear() - 3);
  else if (timeframe === "近5年") d.setFullYear(d.getFullYear() - 5);
  const cutoff = d.toISOString().slice(0, 10);
  const idx = dates.findIndex((dt) => dt >= cutoff);
  return idx < 0 ? 0 : idx;
}

function calcQuantiles(arr, probs = [10, 50, 90]) {
  const valid = (arr || []).filter((v) => v !== null && v !== undefined && !Number.isNaN(Number(v))).map(Number);
  if (valid.length === 0) return null;
  valid.sort((a, b) => a - b);
  return probs.map((p) => {
    const pos = (p / 100) * (valid.length - 1);
    const lo = Math.floor(pos);
    const hi = Math.ceil(pos);
    if (lo === hi) return valid[lo];
    return valid[lo] + (pos - lo) * (valid[hi] - valid[lo]);
  });
}

function quantileLinesAndAnnotations(arr, labelPrefix, yref = "y") {
  const qs = calcQuantiles(arr, [10, 50, 90]);
  if (!qs) return { shapes: [], annotations: [] };
  const [q10, q50, q90] = qs;
  const specs = [
    [q10, `${labelPrefix} 10%分位: ${q10.toFixed(1)} BP`, "#2563eb", "dot"],
    [q50, `${labelPrefix} 中位数: ${q50.toFixed(1)} BP`, "#475569", "dash"],
    [q90, `${labelPrefix} 90%分位: ${q90.toFixed(1)} BP`, "#ea580c", "dot"],
  ];
  const shapes = specs.map(([yVal, , color, dash]) => ({
    type: "line",
    xref: "paper",
    x0: 0,
    x1: 1,
    yref,
    y0: yVal,
    y1: yVal,
    line: { color, width: 1.2, dash },
  }));
  const annotations = specs.map(([yVal, text, color]) => ({
    xref: "paper",
    x: 0.995,
    xanchor: "right",
    yref,
    y: yVal,
    yanchor: "bottom",
    text,
    showarrow: false,
    font: { size: 10, color },
    bgcolor: "rgba(255,255,255,0.86)",
    borderpad: 2,
  }));
  return { shapes, annotations };
}

function renderPlot(containerId, traces, layout) {
  const el = document.getElementById(containerId);
  if (!el) return;
  const fullLayout = Object.assign(
    {
      template: "plotly_white",
      paper_bgcolor: "#ffffff",
      plot_bgcolor: "#ffffff",
      font: { family: "Inter, 'PingFang SC', 'Microsoft YaHei', sans-serif", color: "#0f172a" },
      hovermode: "x unified",
      autosize: true,
    },
    layout
  );
  Plotly.react(el, traces, fullLayout, {
    responsive: true,
    displaylogo: false,
    modeBarButtonsToRemove: ["lasso2d", "select2d"],
  });
}

function resizeVisiblePlots() {
  const activePanel = document.querySelector(".page-panel.active");
  if (!activePanel) return;
  activePanel.querySelectorAll(".chart-box").forEach((box) => {
    if (box.data) Plotly.Plots.resize(box);
  });
}

function renderAlerts(alerts, containerId) {
  const wrap = document.getElementById(containerId);
  if (!alerts || alerts.length === 0) {
    wrap.innerHTML = `<div class="alert-banner ok"><span class="alert-cat">正常</span><div><strong>运行平稳</strong>：当前未触发估值、流动性、信用或数据质量预警。</div></div>`;
    return;
  }
  wrap.innerHTML = alerts
    .map((a) => {
      const cls = a.level === "error" ? "error" : "warning";
      const cat = CAT_LABELS[a.category] || a.category || "提示";
      return `<div class="alert-banner ${cls}">
        <span class="alert-cat">${esc(cat)}</span>
        <div><strong>${esc(a.title)}</strong>：${esc(a.detail)}</div>
      </div>`;
    })
    .join("");
}

function pctClass(val) {
  const n = Number(val);
  if (n < 10) return "pct-crowded";
  if (n > 80) return "pct-cheap";
  if (n < 25) return "pct-low";
  if (n > 65) return "pct-high";
  return "";
}

function getFilteredThermometerRows() {
  const rows = STATE.boot?.thermometer_rows?.[STATE.benchmark] || [];
  const allowedTenors = new Set(
    STATE.extraTenors ? ["1Y", "2Y", "3Y", "5Y", "7Y", "10Y"] : (STATE.boot?.display_tenors || ["1Y", "3Y", "5Y"])
  );
  return rows.filter((r) => allowedTenors.has(r.tenor));
}

function pctWindowMeta(win) {
  const map = {
    "1": ["pct_1y", "近1年分位数(%)"],
    "3": ["pct_3y", "近3年分位数(%)"],
    "5": ["pct_5y", "近5年分位数(%)"],
    since_2015: ["pct_since_2015", "2015至今分位数(%)"],
    post_2023h2: ["pct_post_2023h2", "化债后分位数(%)"],
  };
  return map[win] || ["pct_3y", "近3年分位数(%)"];
}

function renderThermometerTable() {
  const wrap = document.getElementById("thermometerTableWrap");
  const rows = getFilteredThermometerRows();
  if (rows.length === 0) {
    wrap.innerHTML = `<p class="card-sub">当前筛选条件下暂无估值温度计数据。</p>`;
    return;
  }

  const [pctKey, pctLabel] = pctWindowMeta(STATE.pctWindow);
  const cols = [
    { key: "rating", label: "评级", type: "text" },
    { key: "tenor", label: "期限", type: "text" },
    { key: "date", label: "最新日期", type: "text" },
    { key: "yield_pct", label: "到期收益率(%)", type: "yield" },
    { key: "value_bp", label: "信用利差(BP)", type: "bp" },
    { key: "delta_5d_bp", label: "近1周变动(BP)", type: "delta" },
    { key: "delta_20d_bp", label: "近1月变动(BP)", type: "delta" },
    { key: "delta_ytd_bp", label: "YTD变动(BP)", type: "delta" },
    { key: pctKey, label: pctLabel, type: "pct" },
  ];
  if (pctKey !== "pct_since_2015") cols.push({ key: "pct_since_2015", label: "2015至今分位(%)", type: "pct" });
  if (pctKey !== "pct_post_2023h2") cols.push({ key: "pct_post_2023h2", label: "化债后分位(%)", type: "pct" });

  const thead = `<thead><tr>${cols
    .map((c) => `<th class="${c.type === "text" ? "" : "num-col"}">${esc(c.label)}</th>`)
    .join("")}</tr></thead>`;

  const tbody = `<tbody>${rows
    .map((r) => {
      const tds = cols
        .map((c) => {
          const val = r[c.key];
          if (c.type === "delta") {
            if (val === null || val === undefined) return `<td class="num-col muted-cell">-</td>`;
            const n = Number(val);
            const cls = n > 0 ? "delta-pos" : n < 0 ? "delta-neg" : "";
            return `<td class="num-col ${cls}">${fmtNum(n, 2, true)}</td>`;
          }
          if (c.type === "pct") {
            if (val === null || val === undefined) return `<td class="num-col muted-cell">-</td>`;
            return `<td class="num-col"><span class="pct-pill ${pctClass(val)}">${Number(val).toFixed(1)}%</span></td>`;
          }
          if (c.type === "yield") return `<td class="num-col">${fmtNum(val, 4)}</td>`;
          if (c.type === "bp") return `<td class="num-col"><strong>${fmtNum(val, 2)}</strong></td>`;
          return `<td>${esc(val)}</td>`;
        })
        .join("");
      return `<tr>${tds}</tr>`;
    })
    .join("")}</tbody>`;

  wrap.innerHTML = `<table class="fin-table">${thead}${tbody}</table>`;
}

function renderOverview() {
  const b = STATE.boot;
  const s = STATE.series;
  const benchTxt = STATE.benchmark === "CDB" ? "中债国开债" : "中债国债";
  document.getElementById("thermBenchTag").textContent = `基准：${benchTxt}`;

  const rows = b.thermometer_rows?.[STATE.benchmark] || [];
  const hlRow = rows.find((r) => r.rating === STATE.highlightRating && r.tenor === STATE.tenor);
  const rsObj = s.rating_spread?.[STATE.tenor]?.["AA(2)-AAA"] || s.rating_spread?.[STATE.tenor]?.["AA-AAA"];
  const rsLatest = rsObj ? lastNonNull(rsObj.v) : { idx: -1, val: null };
  const rsD20 = rsObj && rsLatest.idx >= 0 ? rsObj.d20[rsLatest.idx] : null;

  const d20Color = hlRow && hlRow.delta_20d_bp > 0 ? "delta-pos" : hlRow && hlRow.delta_20d_bp < 0 ? "delta-neg" : "";
  const rsColor = rsD20 > 0 ? "delta-pos" : rsD20 < 0 ? "delta-neg" : "";

  document.getElementById("overviewKpis").innerHTML = `
    <div class="kpi-card highlight">
      <div class="kpi-label">${esc(STATE.highlightRating)} ${esc(STATE.tenor)} 信用利差</div>
      <div class="kpi-value num">${fmtNum(hlRow?.value_bp, 2, false, " BP")}</div>
      <div class="kpi-sub">20D: <span class="${d20Color}">${fmtNum(hlRow?.delta_20d_bp, 2, true, " BP")}</span></div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">分位数对照 (3Y / 化债后)</div>
      <div class="kpi-value num">${fmtNum(hlRow?.pct_3y, 1, false, "%")} <span style="font-size:14px;color:#64748b">/ ${fmtNum(hlRow?.pct_post_2023h2, 1, false, "%")}</span></div>
      <div class="kpi-sub">近3年窗口 vs 2023H2 化债后中枢</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">等级利差 AA(2)-AAA (${esc(STATE.tenor)})</div>
      <div class="kpi-value num">${fmtNum(rsLatest.val, 2, false, " BP")}</div>
      <div class="kpi-sub">20D: <span class="${rsColor}">${fmtNum(rsD20, 2, true, " BP")}</span> · Z=${fmtNum(rsObj?.latest_z20, 2, true)}</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">银行间资金面 (DR007 / R007)</div>
      <div class="kpi-value num">${fmtNum(b.latest_dr007, 2, false, "%")} / ${fmtNum(b.latest_r007, 2, false, "%")}</div>
      <div class="kpi-sub">非银分层：${b.latest_r007 !== null && b.latest_dr007 !== null ? ((b.latest_r007 - b.latest_dr007) * 100).toFixed(1) + " BP" : "-"}</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">最新交易日 / 预警数</div>
      <div class="kpi-value num">${esc(b.latest_trade_date || "-")}</div>
      <div class="kpi-sub">当前触发预警：<strong>${(b.alerts || []).length}</strong> 项</div>
    </div>
  `;

  renderAlerts(b.alerts, "overviewAlerts");
  renderThermometerTable();

  // Credit spread chart
  const dates = s.dates;
  const startIdx = getTimeframeStartIdx(dates, STATE.timeframe);
  const subDates = dates.slice(startIdx);
  const tenorMap = s.credit_spread?.[STATE.benchmark]?.[STATE.tenor] || {};
  const ratings = b.target_ratings || ["AAA", "AA+", "AA", "AA(2)", "AA-"];

  const traces = [];
  ratings.forEach((rating) => {
    const arr = tenorMap[rating];
    if (!arr) return;
    traces.push({
      type: "scatter",
      mode: "lines",
      name: rating,
      x: subDates,
      y: arr.slice(startIdx),
      line: { color: RATING_COLORS[rating], width: rating === STATE.highlightRating ? 2.6 : 1.8 },
      hovertemplate: `%{x}<br>${rating}: %{y:.2f} BP<extra></extra>`,
    });
  });

  const hlSlice = (tenorMap[STATE.highlightRating] || []).slice(startIdx);
  const qLines = quantileLinesAndAnnotations(hlSlice, STATE.highlightRating, "y");
  const shapes = [...qLines.shapes];
  const annotations = [...qLines.annotations];

  if (STATE.showEvents && subDates.length > 0) {
    const minD = subDates[0];
    const maxD = subDates[subDates.length - 1];
    (b.historical_events || []).forEach((ev, idx) => {
      if (ev.date < minD || ev.date > maxD) return;
      shapes.push({
        type: "line",
        xref: "x",
        x0: ev.date,
        x1: ev.date,
        yref: "paper",
        y0: 0,
        y1: 1,
        line: { color: "#64748b", width: 1.1, dash: "dashdot" },
      });
      annotations.push({
        xref: "x",
        x: ev.date,
        xanchor: "left",
        yref: "paper",
        y: 0.98 - (idx % 3) * 0.08,
        text: ev.name,
        showarrow: false,
        font: { size: 10, color: "#334155" },
        bgcolor: "rgba(255,255,255,0.82)",
      });
    });
  }

  renderPlot("chartOverviewCredit", traces, {
    title: { text: `分评级城投债信用利差走势（${STATE.tenor}，基准：${benchTxt}）`, font: { size: 14 } },
    height: 470,
    yaxis: { title: "信用利差 (BP)" },
    legend: { orientation: "h", yanchor: "top", y: -0.12, xanchor: "center", x: 0.5 },
    margin: { l: 55, r: 25, t: 54, b: 72 },
    shapes,
    annotations,
  });
}

function renderStructure() {
  const b = STATE.boot;
  const s = STATE.series;
  const dates = s.dates;
  const startIdx = getTimeframeStartIdx(dates, STATE.timeframe);
  const subDates = dates.slice(startIdx);
  const benchTxt = STATE.benchmark === "CDB" ? "国开债" : "国债";

  // 1. CTS
  const ctsObj = s.credit_term_spread?.[STATE.benchmark]?.[STATE.ctsPair]?.[STATE.ctsRating];
  const lgfvTerm = s.term_spread?.[STATE.ctsPair]?.[STATE.ctsRating] || [];
  const benchTerm = s.term_spread?.[STATE.ctsPair]?.[STATE.benchmark] || [];
  const ctsArr = ctsObj?.cts || [];

  const lastLgfv = lastNonNull(lgfvTerm).val;
  const lastBench = lastNonNull(benchTerm).val;
  const lastCts = lastNonNull(ctsArr).val;

  document.getElementById("ctsKpis").innerHTML = `
    <div class="kpi-card">
      <div class="kpi-label">城投名义期限利差 (${esc(STATE.ctsRating)} ${esc(STATE.ctsPair)})</div>
      <div class="kpi-value num">${fmtNum(lastLgfv, 2, false, " BP")}</div>
      <div class="kpi-sub">含无风险与信用两重期限溢价</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">基准利率期限利差 (${esc(STATE.benchmark)} ${esc(STATE.ctsPair)})</div>
      <div class="kpi-value num">${fmtNum(lastBench, 2, false, " BP")}</div>
      <div class="kpi-sub">纯无风险利率曲线斜率</div>
    </div>
    <div class="kpi-card highlight">
      <div class="kpi-label">纯信用期限利差 (CTS)</div>
      <div class="kpi-value num">${fmtNum(lastCts, 2, false, " BP")}</div>
      <div class="kpi-sub">20D 变动：${fmtNum(ctsObj?.d20, 2, true, " BP")}</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">CTS 近3年分位数</div>
      <div class="kpi-value num">${fmtNum(ctsObj?.pct3, 1, false, "%")}</div>
      <div class="kpi-sub">评估长端纯信用久期补偿水平</div>
    </div>
  `;

  renderPlot(
    "chartCts",
    [
      {
        type: "scatter",
        mode: "lines",
        name: `城投名义期限利差 (${STATE.ctsRating} ${STATE.ctsPair})`,
        x: subDates,
        y: lgfvTerm.slice(startIdx),
        line: { color: "#1d4ed8", width: 2.0 },
      },
      {
        type: "scatter",
        mode: "lines",
        name: `基准期限利差 (${benchTxt} ${STATE.ctsPair})`,
        x: subDates,
        y: benchTerm.slice(startIdx),
        line: { color: "#64748b", width: 1.8, dash: "dash" },
      },
      {
        type: "scatter",
        mode: "lines",
        name: "纯信用期限利差 (CTS)",
        x: subDates,
        y: ctsArr.slice(startIdx),
        fill: "tozeroy",
        fillcolor: "rgba(217, 119, 6, 0.16)",
        line: { color: "#d97706", width: 2.4 },
      },
    ],
    {
      title: { text: `纯信用期限利差（CTS）拆解：${STATE.ctsRating}（${STATE.ctsPair}，基准：${benchTxt}）`, font: { size: 14 } },
      height: 440,
      yaxis: { title: "利差 (BP)" },
      legend: { orientation: "h", yanchor: "top", y: -0.13, xanchor: "center", x: 0.5 },
      margin: { l: 55, r: 25, t: 54, b: 72 },
      shapes: [{ type: "line", xref: "paper", x0: 0, x1: 1, y0: 0, y1: 0, line: { color: "#94a3b8", width: 1 } }],
    }
  );

  // 2. Nominal term spread
  const termLabels = [...(b.target_ratings || []), "CDB", "CGB"];
  const termTraces = [];
  termLabels.forEach((lbl) => {
    const arr = s.term_spread?.[STATE.ctsPair]?.[lbl];
    if (!arr) return;
    const isBench = lbl === "CDB" || lbl === "CGB";
    termTraces.push({
      type: "scatter",
      mode: "lines",
      name: lbl === "CDB" ? "国开债(参考)" : lbl === "CGB" ? "国债(参考)" : lbl,
      x: subDates,
      y: arr.slice(startIdx),
      line: { color: RATING_COLORS[lbl], width: isBench ? 1.5 : 2.0, dash: isBench ? "dash" : "solid" },
    });
  });
  renderPlot("chartTermNominal", termTraces, {
    title: { text: `城投债分评级名义期限利差走势（${STATE.ctsPair}）`, font: { size: 14 } },
    height: 440,
    yaxis: { title: "期限利差 (BP)" },
    legend: { orientation: "h", yanchor: "top", y: -0.14, xanchor: "center", x: 0.5 },
    margin: { l: 55, r: 25, t: 54, b: 74 },
  });

  // 3. Rating spread monitor (2-row subplot)
  const rsObj = s.rating_spread?.[STATE.tenor]?.[STATE.rsPair];
  if (rsObj) {
    const vSlice = rsObj.v.slice(startIdx);
    const d20Slice = rsObj.d20.slice(startIdx);
    const lastRs = lastNonNull(rsObj.v);
    const lastD20 = lastRs.idx >= 0 ? rsObj.d20[lastRs.idx] : null;
    document.getElementById("rsSubInfo").textContent =
      `最新 ${STATE.rsPair} (${STATE.tenor})：${fmtNum(lastRs.val, 2, false, " BP")} ｜ 20D：${fmtNum(lastD20, 2, true, " BP")} ｜ 3Y Z-score：${fmtNum(rsObj.latest_z20, 2, true)}`;

    const qLines = quantileLinesAndAnnotations(vSlice, STATE.rsPair, "y");
    const thr = b.repricing_threshold_bp ?? 15.0;
    const barColors = d20Slice.map((v) => ((v ?? 0) >= 0 ? "#dc2626" : "#16a34a"));

    renderPlot(
      "chartRatingSpread",
      [
        {
          type: "scatter",
          mode: "lines",
          name: `${STATE.rsPair} (${STATE.tenor})`,
          x: subDates,
          y: vSlice,
          xaxis: "x",
          yaxis: "y",
          line: { color: "#b45309", width: 2.2 },
        },
        {
          type: "bar",
          name: "20日变动(BP)",
          x: subDates,
          y: d20Slice.map((v) => v ?? 0),
          xaxis: "x",
          yaxis: "y2",
          marker: { color: barColors },
          opacity: 0.82,
        },
      ],
      {
        title: { text: `等级利差与20日脉冲：${STATE.rsPair}（${STATE.tenor}）`, font: { size: 14 } },
        height: 500,
        showlegend: false,
        margin: { l: 55, r: 25, t: 68, b: 40 },
        xaxis: { anchor: "y2" },
        yaxis: { domain: [0.42, 1.0], title: "利差 (BP)" },
        yaxis2: { domain: [0.0, 0.34], title: "20日变动 (BP)" },
        shapes: [
          ...qLines.shapes,
          { type: "line", xref: "paper", x0: 0, x1: 1, yref: "y2", y0: thr, y1: thr, line: { color: "#dc2626", width: 1.5, dash: "dash" } },
          { type: "line", xref: "paper", x0: 0, x1: 1, yref: "y2", y0: 0, y1: 0, line: { color: "#94a3b8", width: 1 } },
        ],
        annotations: [
          ...qLines.annotations,
          {
            xref: "paper",
            x: 0.01,
            xanchor: "left",
            yref: "y2",
            y: thr,
            yanchor: "bottom",
            text: `重定价警戒线 +${thr} BP`,
            showarrow: false,
            font: { size: 10, color: "#dc2626" },
            bgcolor: "rgba(255,255,255,0.85)",
          },
        ],
      }
    );
  }

  // 4. Adjacent rating spreads
  const adjOrder = ["AA+-AAA", "AA-AA+", "AA(2)-AA", "AA--AA(2)"];
  const adjTraces = [];
  adjOrder.forEach((pair) => {
    const arr = s.adjacent_rating_spread?.[STATE.tenor]?.[pair];
    if (!arr) return;
    adjTraces.push({
      type: "scatter",
      mode: "lines",
      name: pair,
      x: subDates,
      y: arr.slice(startIdx),
      line: { color: ADJ_COLORS[pair], width: 2.0 },
    });
  });
  renderPlot("chartAdjacentSpread", adjTraces, {
    title: { text: `相邻评级阶梯利差走势（${STATE.tenor}）`, font: { size: 14 } },
    height: 440,
    yaxis: { title: "阶梯利差 (BP)" },
    legend: { orientation: "h", yanchor: "top", y: -0.14, xanchor: "center", x: 0.5 },
    margin: { l: 55, r: 25, t: 54, b: 74 },
  });

  // 5. Funding & carry
  const drSlice = (s.funding?.DR007 || []).slice(startIdx);
  const r7Slice = (s.funding?.R007 || []).slice(startIdx);
  const fsSlice = (s.funding?.spread || []).slice(startIdx);
  const carryMap = s.leverage_carry?.[STATE.tenor] || {};

  const lastFs = lastNonNull(s.funding?.spread).val;
  const lastCarry = lastNonNull(carryMap[STATE.ctsRating]).val;
  document.getElementById("fundSubInfo").textContent =
    `最新非银分层 R007-DR007：${fmtNum(lastFs, 2, false, " BP")} ｜ ${STATE.ctsRating} (${STATE.tenor}) - R007：${fmtNum(lastCarry, 2, false, " BP")}`;

  const fundTraces = [
    { type: "scatter", mode: "lines", name: "DR007", x: subDates, y: drSlice, xaxis: "x", yaxis: "y", line: { color: "#0284c7", width: 1.8 } },
    { type: "scatter", mode: "lines", name: "R007", x: subDates, y: r7Slice, xaxis: "x", yaxis: "y", line: { color: "#7c3aed", width: 1.8 } },
    {
      type: "bar",
      name: "R007-DR007 (BP)",
      x: subDates,
      y: fsSlice,
      xaxis: "x",
      yaxis: "y3",
      marker: { color: "rgba(220,38,38,0.25)" },
    },
  ];
  (b.target_ratings || []).forEach((rating) => {
    const cArr = carryMap[rating];
    if (!cArr) return;
    fundTraces.push({
      type: "scatter",
      mode: "lines",
      name: `${rating} 息差`,
      x: subDates,
      y: cArr.slice(startIdx),
      xaxis: "x",
      yaxis: "y2",
      line: { color: RATING_COLORS[rating], width: 1.9 },
    });
  });

  renderPlot("chartFundingCarry", fundTraces, {
    title: { text: `银行间资金面（DR007/R007）与城投 ${STATE.tenor} 杠杆息差监控`, font: { size: 14 } },
    height: 580,
    legend: { orientation: "h", yanchor: "top", y: -0.10, xanchor: "center", x: 0.5 },
    margin: { l: 55, r: 50, t: 68, b: 78 },
    xaxis: { anchor: "y2" },
    yaxis: { domain: [0.56, 1.0], title: "资金利率 (%)" },
    yaxis3: { domain: [0.56, 1.0], overlaying: "y", side: "right", title: "R007-DR007 (BP)", showgrid: false },
    yaxis2: { domain: [0.0, 0.46], title: "杠杆息差 (BP)" },
    shapes: [{ type: "line", xref: "paper", x0: 0, x1: 1, yref: "y2", y0: 0, y1: 0, line: { color: "#dc2626", width: 1.2, dash: "dash" } }],
  });
}

function evaluateScenarioMath(ytmPct, modDur, horizonMonths, benchBp, spreadBp, levRatio, fundingPct) {
  const years = horizonMonths / 12.0;
  const staticCarry = ytmPct * years;
  const benchPnl = -modDur * (benchBp / 100.0);
  const spreadPnl = -modDur * (spreadBp / 100.0);
  const unleveredTotal = staticCarry + benchPnl + spreadPnl;
  const breakevenBp = ((staticCarry + benchPnl) / modDur) * 100.0;
  const fundingCost = (levRatio - 1.0) * fundingPct * years;
  const leveredTotal = levRatio * unleveredTotal - fundingCost;
  return {
    staticCarry,
    benchPnl,
    spreadPnl,
    unleveredTotal,
    leveredTotal,
    fundingCost,
    breakevenBp,
  };
}

function renderScenario() {
  const ytm = Number(document.getElementById("scYtm").value);
  const dur = Math.max(0.1, Number(document.getElementById("scDuration").value));
  const horizon = Number(STATE.scHorizon);
  const benchBp = Number(document.getElementById("scBenchShift").value);
  const spreadBp = Number(document.getElementById("scSpreadShift").value);
  const lev = Math.max(1.0, Number(document.getElementById("scLeverage").value));
  const fundRate = Number(document.getElementById("scFundingRate").value);
  const useLevMatrix = document.getElementById("scUseLeveredMatrix").checked;

  const r = evaluateScenarioMath(ytm, dur, horizon, benchBp, spreadBp, lev, fundRate);
  const retCls = r.unleveredTotal >= 0 ? "delta-neg" : "delta-pos";

  document.getElementById("scenarioKpis").innerHTML = `
    <div class="kpi-card highlight">
      <div class="kpi-label">预计持有期收益(无杠杆)</div>
      <div class="kpi-value num ${retCls}">${fmtNum(r.unleveredTotal, 2, true, "%")}</div>
      <div class="kpi-sub">持有 ${horizon} 个月</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">静态票息收益</div>
      <div class="kpi-value num">${fmtNum(r.staticCarry, 2, true, "%")}</div>
      <div class="kpi-sub">YTM × T</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">基准利率久期贡献</div>
      <div class="kpi-value num">${fmtNum(r.benchPnl, 2, true, "%")}</div>
      <div class="kpi-sub">-D × Δ基准</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">信用利差久期贡献</div>
      <div class="kpi-value num">${fmtNum(r.spreadPnl, 2, true, "%")}</div>
      <div class="kpi-sub">-D × Δ利差</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">盈亏平衡利差走阔</div>
      <div class="kpi-value num">${fmtNum(r.breakevenBp, 1, true, " BP")}</div>
      <div class="kpi-sub">抗风险缓冲上限</div>
    </div>
  `;

  const levBanner = document.getElementById("scenarioLevBanner");
  if (lev > 1.0) {
    levBanner.classList.remove("hidden");
    levBanner.innerHTML = `<strong>${lev.toFixed(1)} 倍杠杆测算</strong>：扣除融资成本 <strong>${fmtNum(r.fundingCost, 2)}%</strong> 后，杠杆后预计持有期总收益为 <strong>${fmtNum(r.leveredTotal, 2, true, "%")}</strong>。`;
  } else {
    levBanner.classList.add("hidden");
  }

  const benchShifts = [-50, -25, 0, 25, 50];
  const spreadShifts = [-40, -20, 0, 20, 40, 60, 80];
  const xLabels = benchShifts.map((c) => (c === 0 ? "0 BP" : `${c > 0 ? "+" : ""}${c} BP`));
  const yLabels = spreadShifts.map((s) => (s === 0 ? "0 BP" : `${s > 0 ? "+" : ""}${s} BP`));
  const z = spreadShifts.map((sp) =>
    benchShifts.map((bm) => {
      const m = evaluateScenarioMath(ytm, dur, horizon, bm, sp, lev, fundRate);
      return Number((useLevMatrix ? m.leveredTotal : m.unleveredTotal).toFixed(2));
    })
  );
  const text = z.map((row) => row.map((v) => `${v >= 0 ? "+" : ""}${v.toFixed(2)}%`));

  renderPlot(
    "chartScenarioHeatmap",
    [
      {
        type: "heatmap",
        z,
        x: xLabels,
        y: yLabels,
        text,
        texttemplate: "%{text}",
        colorscale: "RdYlGn",
        zmid: 0.0,
        colorbar: { title: "总收益(%)" },
        hovertemplate: "基准利率变动: %{x}<br>信用利差变动: %{y}<br>预计收益: %{z:+.2f}%<extra></extra>",
      },
    ],
    {
      title: { text: `持有期总收益情景矩阵（${useLevMatrix ? "含杠杆" : "无杠杆"}，单位：%）`, font: { size: 14 } },
      height: 430,
      xaxis: { title: "基准利率变动 (BP)" },
      yaxis: { title: "信用利差变动 (BP)" },
      margin: { l: 70, r: 30, t: 54, b: 55 },
    }
  );
}

function getEventTargetSeries() {
  const s = STATE.series;
  if (STATE.evMetricType === "credit_spread") {
    return s.credit_spread?.[STATE.benchmark]?.[STATE.evTenor]?.[STATE.evRating] || [];
  }
  if (STATE.evMetricType === "rating_spread") {
    return s.rating_spread?.[STATE.evTenor]?.[STATE.evRating]?.v || [];
  }
  return s.credit_term_spread?.[STATE.benchmark]?.[STATE.evTenor]?.[STATE.evRating]?.cts || [];
}

function syncEventSelectors() {
  const mType = document.getElementById("evMetricType").value;
  STATE.evMetricType = mType;
  const rSel = document.getElementById("evRating");
  const tSel = document.getElementById("evTenor");

  const ratings =
    mType === "rating_spread"
      ? ["AA(2)-AAA", "AA-AAA", "AA--AAA", "AA+-AAA"]
      : (STATE.boot?.target_ratings || ["AAA", "AA+", "AA", "AA(2)", "AA-"]);
  const tenors = mType === "credit_term_spread" ? ["5Y-1Y", "3Y-1Y"] : ["1Y", "3Y", "5Y"];

  if (!ratings.includes(STATE.evRating)) STATE.evRating = ratings.includes("AA(2)") ? "AA(2)" : ratings[0];
  if (!tenors.includes(STATE.evTenor)) STATE.evTenor = tenors.includes("3Y") ? "3Y" : tenors[0];

  rSel.innerHTML = ratings.map((r) => `<option value="${esc(r)}">${esc(r)}</option>`).join("");
  rSel.value = STATE.evRating;
  tSel.innerHTML = tenors.map((t) => `<option value="${esc(t)}">${esc(t)}</option>`).join("");
  tSel.value = STATE.evTenor;
}

function renderEvents() {
  const dates = STATE.series.dates;
  const rawArr = getEventTargetSeries();
  // Filter to non-null trading days for exact trading-day offsets
  const validDates = [];
  const validVals = [];
  for (let i = 0; i < dates.length; i++) {
    if (rawArr[i] !== null && rawArr[i] !== undefined) {
      validDates.push(dates[i]);
      validVals.push(Number(rawArr[i]));
    }
  }

  const events = STATE.boot?.historical_events || [];
  const summaryRows = [];
  const trajTraces = [];
  const palette = ["#1d4ed8", "#0d9488", "#d97706", "#dc2626", "#7c3aed", "#0284c7"];

  events.forEach((ev, idx) => {
    const idx0 = validDates.findIndex((d) => d >= ev.date);
    if (idx0 < 0) return;
    const t0Val = validVals[idx0];

    const deltaAt = (offset) => {
      const k = idx0 + offset;
      return k >= 0 && k < validVals.length ? validVals[k] - t0Val : null;
    };
    const pre20 = idx0 >= 20 ? t0Val - validVals[idx0 - 20] : null;
    const postEnd = Math.min(validVals.length, idx0 + 121);
    const postSlice = validVals.slice(idx0, postEnd).map((v) => v - t0Val);
    let peakWiden = null;
    let peakRel = 0;
    postSlice.forEach((dv, rIdx) => {
      if (peakWiden === null || dv > peakWiden) {
        peakWiden = dv;
        peakRel = rIdx;
      }
    });

    let recLabel = "-";
    if (postSlice.length > 1 && peakWiden !== null && peakWiden > 5.0) {
      let recIdx = -1;
      for (let j = peakRel + 1; j < postSlice.length; j++) {
        if (postSlice[j] <= 5.0) {
          recIdx = j;
          break;
        }
      }
      recLabel = recIdx > 0 ? `${recIdx} 交易日` : "未修复(>120日)";
    } else if (postSlice.length > 1) {
      recLabel = "未显著走阔";
    }

    summaryRows.push({
      name: ev.name,
      category: ev.category,
      t0Date: validDates[idx0],
      t0Val,
      pre20,
      d5: deltaAt(5),
      d20: deltaAt(20),
      d60: deltaAt(60),
      d120: deltaAt(120),
      peakWiden,
      recLabel,
    });

    const lo = Math.max(0, idx0 - 20);
    const hi = Math.min(validVals.length, idx0 + 121);
    const xOffsets = [];
    const yDeltas = [];
    for (let k = lo; k < hi; k++) {
      xOffsets.push(k - idx0);
      yDeltas.push(Number((validVals[k] - t0Val).toFixed(2)));
    }
    trajTraces.push({
      type: "scatter",
      mode: "lines",
      name: `${ev.name} (${validDates[idx0]})`,
      x: xOffsets,
      y: yDeltas,
      line: { color: palette[idx % palette.length], width: 2.2 },
      hovertemplate: `T%{x:+d}日<br>较T0变化: %{y:+.2f} BP<extra>${ev.name}</extra>`,
    });
  });

  const wrap = document.getElementById("eventSummaryTableWrap");
  if (summaryRows.length === 0) {
    wrap.innerHTML = `<p class="card-sub">当前选择在历史事件窗口内暂无足够数据。</p>`;
  } else {
    const fmtDeltaTd = (v) => {
      if (v === null || v === undefined) return `<td class="num-col muted-cell">-</td>`;
      const cls = v > 0 ? "delta-pos" : v < 0 ? "delta-neg" : "";
      return `<td class="num-col ${cls}">${fmtNum(v, 2, true)}</td>`;
    };
    wrap.innerHTML = `<table class="fin-table">
      <thead><tr>
        <th>事件名称</th><th>类别</th><th>事件日(T0)</th><th class="num-col">T0利差(BP)</th>
        <th class="num-col">前20日变动(BP)</th><th class="num-col">后5日变动(BP)</th><th class="num-col">后20日变动(BP)</th>
        <th class="num-col">后60日变动(BP)</th><th class="num-col">后120日变动(BP)</th><th class="num-col">120日最大走阔(BP)</th><th>修复耗时</th>
      </tr></thead>
      <tbody>${summaryRows
        .map(
          (r) => `<tr>
            <td><strong>${esc(r.name)}</strong></td>
            <td>${esc(r.category)}</td>
            <td class="num-col">${esc(r.t0Date)}</td>
            <td class="num-col"><strong>${fmtNum(r.t0Val, 2)}</strong></td>
            ${fmtDeltaTd(r.pre20)}${fmtDeltaTd(r.d5)}${fmtDeltaTd(r.d20)}${fmtDeltaTd(r.d60)}${fmtDeltaTd(r.d120)}${fmtDeltaTd(r.peakWiden)}
            <td>${esc(r.recLabel)}</td>
          </tr>`
        )
        .join("")}</tbody>
    </table>`;
  }

  renderPlot("chartEventTraj", trajTraces, {
    title: { text: `六大历史事件窗口利差变化轨迹对比（${STATE.evRating} (${STATE.evTenor})）`, font: { size: 14 } },
    height: 490,
    xaxis: { title: "相对事件基准日 T0 交易日数" },
    yaxis: { title: "较 T0 利差变化 (BP)" },
    legend: { orientation: "h", yanchor: "top", y: -0.18, xanchor: "center", x: 0.5 },
    margin: { l: 55, r: 25, t: 54, b: 94 },
    shapes: [
      { type: "line", xref: "x", x0: 0, x1: 0, yref: "paper", y0: 0, y1: 1, line: { color: "#334155", width: 1.4, dash: "dash" } },
      { type: "line", xref: "paper", x0: 0, x1: 1, yref: "y", y0: 0, y1: 0, line: { color: "#94a3b8", width: 1, dash: "dot" } },
    ],
  });
}

function renderQuality() {
  const b = STATE.boot;
  const xc = b.ifind_cross_check || {};
  const xcTxt = xc.status === "ok" ? `通过 (${xc.max_diff_bp} BP)` : (xc.status || "-");

  document.getElementById("qualityKpis").innerHTML = `
    <div class="kpi-card">
      <div class="kpi-label">数据覆盖区间</div>
      <div class="kpi-value num" style="font-size:16px">${esc(b.earliest_trade_date || "-")} ~ ${esc(b.latest_trade_date || "-")}</div>
      <div class="kpi-sub">最近构建：${esc(b.generated_at || "-")}</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">收益率 / 资金面记录</div>
      <div class="kpi-value num">${Number(b.total_yield_rows || 0).toLocaleString()} / ${Number(b.total_funding_rows || 0).toLocaleString()}</div>
      <div class="kpi-sub">衍生指标总计：${Number(b.total_metric_rows || 0).toLocaleString()} 条</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">iFinD 交叉核验</div>
      <div class="kpi-value">${esc(xcTxt)}</div>
      <div class="kpi-sub">匹配点数：${xc.matched_points ?? 0}</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">历史修订记录数</div>
      <div class="kpi-value num">${b.revisions_recorded ?? 0}</div>
      <div class="kpi-sub">近5日回溯变动自动留痕</div>
    </div>
  `;

  const qWrap = document.getElementById("qualityTableWrap");
  const rows = b.curve_quality_report || [];
  qWrap.innerHTML =
    rows.length === 0
      ? `<p class="card-sub">暂无分序列质量报告。</p>`
      : `<table class="fin-table">
          <thead><tr>
            <th>序列代码</th><th>序列名称</th><th>类别</th><th>编制机构</th><th>生效来源</th>
            <th>最早日期</th><th>最新日期</th><th class="num-col">交易日数</th><th class="num-col">缺口天数</th><th class="num-col">缺失率(%)</th><th>状态</th>
          </tr></thead>
          <tbody>${rows
            .map((r) => {
              const stCls = r.quality_status === "正常" ? "status-ok" : r.quality_status === "存在缺口" ? "status-warn" : "status-bad";
              return `<tr>
                <td><strong>${esc(r.series_key)}</strong></td>
                <td>${esc(r.series_name)}</td>
                <td>${esc(r.category)}</td>
                <td>${esc(r.provider)}</td>
                <td>${esc((r.sources || []).join(", "))}</td>
                <td class="num-col">${esc(r.earliest_date || "-")}</td>
                <td class="num-col">${esc(r.latest_date || "-")}</td>
                <td class="num-col">${r.trading_days ?? 0}</td>
                <td class="num-col">${r.missing_dates_count ?? 0}</td>
                <td class="num-col">${fmtNum(r.missing_rate_pct, 3)}</td>
                <td><span class="status-pill ${stCls}">${esc(r.quality_status)}</span></td>
              </tr>`;
            })
            .join("")}</tbody>
        </table>`;

  const rWrap = document.getElementById("revisionTableWrap");
  const revs = b.revisions || [];
  rWrap.innerHTML =
    revs.length === 0
      ? `<p class="card-sub">当前尚无触发历史数值修订的记录（回溯窗口内数值无变动时保持为空）。</p>`
      : `<table class="fin-table">
          <thead><tr><th>修订时间</th><th>交易日</th><th>曲线</th><th>期限</th><th class="num-col">旧值(%)</th><th class="num-col">新值(%)</th><th class="num-col">差异(BP)</th><th>来源变更</th></tr></thead>
          <tbody>${revs
            .map(
              (rv) => `<tr>
                <td class="num-col">${esc(rv.revised_at)}</td>
                <td class="num-col">${esc(rv.date)}</td>
                <td>${esc(rv.curve_key)}</td>
                <td>${esc(rv.tenor)}</td>
                <td class="num-col">${fmtNum(rv.old_yield_pct, 4)}</td>
                <td class="num-col">${fmtNum(rv.new_yield_pct, 4)}</td>
                <td class="num-col">${fmtNum(rv.diff_bp, 2, true)}</td>
                <td>${esc(rv.old_source)} → ${esc(rv.new_source)}</td>
              </tr>`
            )
            .join("")}</tbody>
        </table>`;

  renderV2QualityTable(b.v2_coverage || {});
}

function renderV2QualityTable(cov) {
  const wrap = document.getElementById("v2QualityTableWrap");
  if (!wrap) return;
  const wRows = cov.wealth_indices || [];
  const mRows = cov.macro_indicators || [];
  const reg = cov.regional || {};
  if (wRows.length === 0 && mRows.length === 0) {
    wrap.innerHTML = `<p class="card-sub">暂无 V2.0-A 扩展序列台账，请运行全量或增量更新后重建。</p>`;
    return;
  }
  const combined = [
    ...wRows.map((x) => ({
      kind: "中债财富指数 (iFinD)",
      key: x.key,
      name: `${x.name} (${x.code})`,
      earliest: x.earliest_date || "-",
      latest: x.latest_date || "-",
      rows: x.rows ?? 0,
      status: x.status || "-",
    })),
    ...mRows.map((x) => ({
      kind: `宏观驱动 (${x.category || "-"})`,
      key: x.key,
      name: `${x.name} (${x.unit || "-"})`,
      earliest: x.earliest_month || "-",
      latest: x.latest_month || "-",
      rows: x.rows ?? 0,
      status: x.status || "-",
    })),
    {
      kind: "31省区域利差 (手动导入)",
      key: "REGIONAL_31",
      name: `已覆盖省份 ${reg.provinces_covered ?? 0}/31`,
      earliest: reg.earliest_date || "-",
      latest: reg.latest_date || "-",
      rows: reg.rows ?? 0,
      status: reg.has_data ? "正常" : "待导入",
    },
  ];
  wrap.innerHTML = `<table class="fin-table">
    <thead><tr><th>模块类别</th><th>代码</th><th>名称/口径</th><th>最早日期</th><th>最新日期</th><th class="num-col">样本条数</th><th>状态</th></tr></thead>
    <tbody>${combined
      .map((r) => {
        const cls = r.status === "正常" ? "status-ok" : r.status === "V2.0-B待接" || r.status === "待导入" ? "status-warn" : "status-bad";
        return `<tr>
          <td>${esc(r.kind)}</td>
          <td><strong>${esc(r.key)}</strong></td>
          <td>${esc(r.name)}</td>
          <td class="num-col">${esc(r.earliest)}</td>
          <td class="num-col">${esc(r.latest)}</td>
          <td class="num-col">${Number(r.rows).toLocaleString()}</td>
          <td><span class="status-pill ${cls}">${esc(r.status)}</span></td>
        </tr>`;
      })
      .join("")}</tbody>
  </table>`;
}

async function ensureV2Data() {
  if (STATE.v2) return STATE.v2;
  if (!STATE.v2Promise) {
    STATE.v2Promise = fetch("./data/v2_backtest.json").then((res) => {
      if (!res.ok) throw new Error("无法加载 ./data/v2_backtest.json");
      return res.json();
    });
  }
  STATE.v2 = await STATE.v2Promise;
  return STATE.v2;
}

function downloadRegionalTemplateCsv(csvText) {
  const content = csvText || "date,province,rating,tenor,spread_bp,yield_pct\n2026-10-31,江苏,AA+,3Y,28.5,2.24\n";
  const blob = new Blob(["\ufeff" + content], { type: "text/csv;charset=utf-8;" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "template_regional_spreads.csv";
  a.click();
  URL.revokeObjectURL(a.href);
}

function renderBacktest() {
  const v2 = STATE.v2;
  if (!v2) return;
  const navObj = v2.wealth_nav?.[STATE.btPair];
  const cbObj = v2.conditional_backtest?.[STATE.btPair]?.[STATE.btRating];
  const kpiWrap = document.getElementById("backtestKpis");

  if (!navObj || !navObj.has_data) {
    kpiWrap.innerHTML = `<div class="kpi-card"><div class="kpi-label">状态</div><div class="kpi-value">暂无财富指数数据</div></div>`;
    return;
  }

  const allSeries = navObj.series || [];
  const allDates = allSeries.map((r) => r.date);
  const startIdx = getTimeframeStartIdx(allDates, STATE.timeframe);
  const sliced = allSeries.slice(startIdx);
  const dts = sliced.map((r) => r.date);
  const baseC = sliced[0]?.credit_nav || 1.0;
  const baseB = sliced[0]?.bench_nav || 1.0;
  const navC = sliced.map((r) => Number((r.credit_nav / baseC).toFixed(4)));
  const navB = sliced.map((r) => Number((r.bench_nav / baseB).toFixed(4)));
  const navEx = sliced.map((_, idx) => Number((navC[idx] / navB[idx]).toFixed(4)));

  // Recompute running drawdown inside selected timeframe
  let peakC = -Infinity;
  let peakB = -Infinity;
  const ddC = navC.map((v) => {
    peakC = Math.max(peakC, v);
    return Number(((v / peakC - 1.0) * 100.0).toFixed(2));
  });
  const ddB = navB.map((v) => {
    peakB = Math.max(peakB, v);
    return Number(((v / peakB - 1.0) * 100.0).toFixed(2));
  });

  const nDays = Math.max(1, navC.length - 1);
  const winRetC = (navC[navC.length - 1] - 1.0) * 100.0;
  const winRetB = (navB[navB.length - 1] - 1.0) * 100.0;
  const winAnnC = (Math.pow(navC[navC.length - 1], 252.0 / nDays) - 1.0) * 100.0;
  const winAnnB = (Math.pow(navB[navB.length - 1], 252.0 / nDays) - 1.0) * 100.0;
  const winMddC = Math.min(...ddC);
  const winMddB = Math.min(...ddB);
  const sig = cbObj?.current_signal;

  kpiWrap.innerHTML = `
    <div class="kpi-card highlight">
      <div class="kpi-label">${esc(navObj.credit_key)} 区间累计 / 年化</div>
      <div class="kpi-value num">${fmtNum(winRetC, 2, true, "%")}</div>
      <div class="kpi-sub">年化 ${fmtNum(winAnnC, 2, true, "%")} (${dts[0]} ~ ${dts[dts.length - 1]})</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">同期国开债基准累计 / 年化</div>
      <div class="kpi-value num">${fmtNum(winRetB, 2, true, "%")}</div>
      <div class="kpi-sub">超额收益 ${fmtNum(winRetC - winRetB, 2, true, "%")} (年化 ${fmtNum(winAnnB, 2, true, "%")})</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">区间最大回撤 (信用 vs 国开)</div>
      <div class="kpi-value num">${fmtNum(winMddC, 2, false, "%")}</div>
      <div class="kpi-sub">国开债最大回撤 ${fmtNum(winMddB, 2, false, "%")}</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">当前入场分位映射 (${esc(STATE.btRating)} ${esc(navObj.tenor_ref)})</div>
      <div class="kpi-value num">${sig ? esc(sig.bucket) : "-"}</div>
      <div class="kpi-sub">${sig ? `最新利差 ${fmtNum(sig.spread_bp, 1)} BP · 3Y分位 ${fmtNum(sig.pct_3y, 1, false, "%")}` : "-"}</div>
    </div>
  `;

  plotLineOrDual("chartWealthNav", [
    { x: dts, y: navC, name: "信用债财富净值 (左轴)", type: "scatter", mode: "lines", line: { color: "#1d4ed8", width: 2.2 } },
    { x: dts, y: navB, name: "国开债财富净值 (左轴)", type: "scatter", mode: "lines", line: { color: "#64748b", width: 1.8, dash: "dot" } },
    { x: dts, y: navEx, name: "信用/国开超额净值比率 (右轴)", type: "scatter", mode: "lines", yaxis: "y2", line: { color: "#d97706", width: 1.8 } },
  ], {
    title: `${navObj.label}（区间起点归一化 = 1.0）`,
    height: 390,
    hovermode: "x unified",
    margin: { l: 55, r: 60, t: 48, b: 84 },
    legend: { orientation: "h", x: 0.5, xanchor: "center", y: -0.2, yanchor: "top" },
    yaxis: { title: "归一化净值" },
    yaxis2: { title: "相对净值比率", overlaying: "y", side: "right", showgrid: false },
  });

  plotLineOrDual("chartWealthDd", [
    { x: dts, y: ddC, name: "信用债财富回撤(%)", type: "scatter", mode: "lines", fill: "tozeroy", line: { color: "#dc2626", width: 1.6 } },
    { x: dts, y: ddB, name: "国开债基准回撤(%)", type: "scatter", mode: "lines", line: { color: "#475569", width: 1.4, dash: "dot" } },
  ], {
    title: "历史动态回撤对比（%）",
    height: 280,
    hovermode: "x unified",
    margin: { l: 55, r: 30, t: 46, b: 78 },
    legend: { orientation: "h", x: 0.5, xanchor: "center", y: -0.25, yanchor: "top" },
    yaxis: { title: "回撤幅度 (%)" },
  });

  const sigBanner = document.getElementById("backtestSignalBanner");
  const rows = cbObj?.rows || [];
  const hRows = rows.filter((r) => r.horizon_label === STATE.btHorizon);
  if (sig) {
    const curRow = hRows.find((r) => r.bucket === sig.bucket);
    sigBanner.innerHTML = curRow && curRow.sample_count > 0
      ? `<strong>当前分位信号映射：</strong>截至 ${esc(sig.date)}，${esc(STATE.btRating)} 3Y 利差为 <strong>${fmtNum(sig.spread_bp, 1)} BP</strong>（近3年分位 <strong>${fmtNum(sig.pct_3y, 1, false, "%")}</strong>，落在 <strong>${esc(sig.bucket)}</strong> 区间）。历史上同分位入场持有 <strong>${esc(STATE.btHorizon)}</strong>（共 ${curRow.sample_count} 个历史窗口），均值收益 <strong>${fmtNum(curRow.mean_return_pct, 2, true, "%")}</strong>、相对国开超额均值 <strong>${fmtNum(curRow.mean_excess_pct, 2, true, "%")}</strong>、正收益胜率 <strong>${fmtNum(curRow.win_rate_pct, 1, false, "%")}</strong>。`
      : `当前位于 ${esc(sig.bucket)} 分位区间（3Y分位 ${fmtNum(sig.pct_3y, 1, false, "%")}）。`;
  } else {
    sigBanner.textContent = "暂无分位映射信号。";
  }

  plotLineOrDual("chartBacktestBuckets", [
    {
      x: hRows.map((r) => r.bucket),
      y: hRows.map((r) => r.mean_return_pct),
      name: `绝对收益均值 (${STATE.btHorizon})`,
      type: "bar",
      marker: { color: "#1d4ed8" },
    },
    {
      x: hRows.map((r) => r.bucket),
      y: hRows.map((r) => r.mean_excess_pct),
      name: `相对国开超额均值 (${STATE.btHorizon})`,
      type: "bar",
      marker: { color: "#d97706" },
    },
  ], {
    title: `不同买入分位区间持有 ${STATE.btHorizon} 真实财富指数收益均值 (%)`,
    barmode: "group",
    height: 290,
    margin: { l: 55, r: 30, t: 46, b: 78 },
    legend: { orientation: "h", x: 0.5, xanchor: "center", y: -0.25, yanchor: "top" },
    yaxis: { title: "持有期收益率 (%)" },
  });

  const mWrap = document.getElementById("backtestMatrixWrap");
  mWrap.innerHTML = rows.length === 0
    ? `<p class="card-sub">暂无条件分箱样本。</p>`
    : `<table class="fin-table">
        <thead><tr>
          <th>入场 3Y 分位</th><th>持有期</th><th class="num-col">样本数</th>
          <th class="num-col">正收益胜率(%)</th><th class="num-col">跑赢国开胜率(%)</th>
          <th class="num-col">绝对均值(%)</th><th class="num-col">中位数(%)</th>
          <th class="num-col">超额均值(%)</th><th class="num-col">P25 / P75(%)</th>
          <th class="num-col">窗口中位回撤(%)</th><th class="num-col">窗口极端回撤(%)</th>
        </tr></thead>
        <tbody>${rows
          .map((r) => {
            const hl = sig && r.bucket === sig.bucket ? ' style="background:#eff6ff;font-weight:600"' : "";
            return `<tr${hl}>
              <td><strong>${esc(r.bucket)}</strong></td>
              <td>${esc(r.horizon_label)}</td>
              <td class="num-col">${r.sample_count}</td>
              <td class="num-col">${fmtNum(r.win_rate_pct, 1)}</td>
              <td class="num-col">${fmtNum(r.excess_win_rate_pct, 1)}</td>
              <td class="num-col">${fmtNum(r.mean_return_pct, 2, true)}</td>
              <td class="num-col">${fmtNum(r.median_return_pct, 2, true)}</td>
              <td class="num-col">${fmtNum(r.mean_excess_pct, 2, true)}</td>
              <td class="num-col">${fmtNum(r.p25_return_pct, 2, true)} / ${fmtNum(r.p75_return_pct, 2, true)}</td>
              <td class="num-col">${fmtNum(r.median_mdd_pct, 2)}</td>
              <td class="num-col">${fmtNum(r.worst_mdd_pct, 2)}</td>
            </tr>`;
          })
          .join("")}</tbody>
      </table>`;
}

function renderMacro() {
  const v2 = STATE.v2;
  if (!v2 || !v2.macro) return;
  const macro = v2.macro;
  const ind = macro.indicators || {};
  const months = macro.months || [];

  const cards = ["TSF_STOCK_YOY", "M1_YOY", "FISCAL_REV_YOY", "TSF_CORP_BOND"].map((k) => {
    const item = ind[k] || {};
    const corr = (macro.correlations || []).find((c) => c.key === k);
    return `<div class="kpi-card">
      <div class="kpi-label">${esc(item.name || k)}</div>
      <div class="kpi-value num">${item.latest_value !== null && item.latest_value !== undefined ? fmtNum(item.latest_value, 2, false, ` ${item.unit || ""}`) : "-"}</div>
      <div class="kpi-sub">最新月份 ${esc(item.latest_month || "-")}${corr ? ` · 相关性 r=${fmtNum(corr.corr_level, 2, true)}` : ""}</div>
    </div>`;
  });
  document.getElementById("macroKpis").innerHTML = cards.join("");

  const startIdx = getTimeframeStartIdx(months.map((m) => `${m}-01`), STATE.timeframe);
  const mSlice = months.slice(startIdx);
  const spreadVals = (macro.spread_monthly?.[STATE.mcRating] || []).slice(startIdx);
  const selInd = ind[STATE.mcIndicator] || {};
  const indVals = (selInd.values || []).slice(startIdx);

  plotLineOrDual("chartMacroOverlay", [
    {
      x: mSlice,
      y: spreadVals,
      name: `${STATE.mcRating} 3Y 国开利差月均值 (BP, 左轴)`,
      type: "scatter",
      mode: "lines",
      line: { color: "#1d4ed8", width: 2.2 },
    },
    {
      x: mSlice,
      y: indVals,
      name: `${selInd.name || STATE.mcIndicator} (${selInd.unit || ""}, 右轴)`,
      type: "scatter",
      mode: "lines",
      yaxis: "y2",
      line: { color: "#d97706", width: 2.0 },
    },
  ], {
    title: `城投信用利差 (${STATE.mcRating} 3Y) vs ${selInd.name || STATE.mcIndicator}`,
    height: 390,
    hovermode: "x unified",
    margin: { l: 55, r: 60, t: 48, b: 84 },
    legend: { orientation: "h", x: 0.5, xanchor: "center", y: -0.2, yanchor: "top" },
    yaxis: { title: "月均信用利差 (BP)" },
    yaxis2: { title: `${selInd.unit || "数值"}`, overlaying: "y", side: "right", showgrid: false },
  });

  const corpVals = (ind.TSF_CORP_BOND?.values || []).slice(startIdx);
  const tsfVals = (ind.TSF_MONTHLY?.values || []).slice(startIdx);
  plotLineOrDual("chartMacroSupply", [
    { x: mSlice, y: corpVals, name: "社融-企业债券净融资 (亿元, 左轴)", type: "bar", marker: { color: "#0d9488" } },
    { x: mSlice, y: tsfVals, name: "社融增量当月值 (亿元, 右轴)", type: "scatter", mode: "lines", yaxis: "y2", line: { color: "#475569", width: 1.6 } },
  ], {
    title: "社会融资规模与企业债券月度净融资供给跟踪",
    height: 300,
    hovermode: "x unified",
    margin: { l: 60, r: 65, t: 46, b: 80 },
    legend: { orientation: "h", x: 0.5, xanchor: "center", y: -0.24, yanchor: "top" },
    yaxis: { title: "企业债券净融资 (亿元)" },
    yaxis2: { title: "社融当月增量 (亿元)", overlaying: "y", side: "right", showgrid: false },
  });

  const corrMap = Object.fromEntries((macro.correlations || []).map((c) => [c.key, c]));
  const indList = Object.values(ind);
  document.getElementById("macroCatalogWrap").innerHTML = `<table class="fin-table">
    <thead><tr><th>指标代码</th><th>指标名称</th><th>维度类别</th><th>数据来源</th><th>最新月份</th><th class="num-col">最新值</th><th class="num-col">样本月数</th><th class="num-col">与AA(2)利差相关系数</th><th>状态</th></tr></thead>
    <tbody>${indList
      .map((item) => {
        const c = corrMap[item.key];
        const stLabel = item.count > 0 ? "已接入" : item.is_placeholder ? "V2.0-B待接" : "暂无数据";
        const stCls = item.count > 0 ? "status-ok" : "status-warn";
        return `<tr>
          <td><strong>${esc(item.key)}</strong></td>
          <td>${esc(item.name)}</td>
          <td>${esc(item.category)}</td>
          <td>${esc(item.source_type)}</td>
          <td class="num-col">${esc(item.latest_month || "-")}</td>
          <td class="num-col">${item.latest_value !== null && item.latest_value !== undefined ? fmtNum(item.latest_value, 2, false, ` ${item.unit || ""}`) : "-"}</td>
          <td class="num-col">${item.count ?? 0}</td>
          <td class="num-col">${c ? fmtNum(c.corr_level, 3, true) : "-"}</td>
          <td><span class="status-pill ${stCls}">${esc(stLabel)}</span></td>
        </tr>`;
      })
      .join("")}</tbody>
  </table>`;
}

function renderRegional() {
  const v2 = STATE.v2;
  if (!v2 || !v2.regional) return;
  const reg = v2.regional;
  const wrap = document.getElementById("regionalBody");
  const comboKey = `${STATE.rgRating}_${STATE.rgTenor}`;
  const data = reg.combos?.[comboKey];

  if (!reg.has_data || !data || !data.has_data) {
    const chips = (reg.provinces_31 || []).map((p) => `<span class="prov-chip">${esc(p)}</span>`).join("");
    wrap.innerHTML = `
      <div class="empty-guide">
        <h3>当前尚未检测到已导入的 31 省区域信用利差文件</h3>
        <p class="card-sub">本模块严格禁止使用模拟数据填充空白。请按以下步骤导入真实省级数据后激活全部区域排行榜、区域超额利差（省份 - 全国）及跨省离散度指标：</p>
        <ol>
          <li>点击右上角 <strong>“下载导入模板 CSV”</strong> 获取标准列格式（字段：<code>date, province, rating, tenor, spread_bp, yield_pct</code>）。</li>
          <li>将 Wind / 企业预警通导出的省级城投债利差数据（<code>.csv</code> 或 <code>.xlsx</code>）保存至本地目录 <code>${esc(reg.import_hint || "data/manual_import/regional/")}</code>。</li>
          <li>重新运行更新与构建脚本（<code>run_update.py</code> &amp; <code>build_static_site.py</code>）并刷新页面即可自动展示。</li>
        </ol>
        <div class="kpi-label">已内置标准化的 31 个省级行政区名称：</div>
        <div class="chip-grid" id="regionalProvinceChips">${chips}</div>
      </div>
    `;
    return;
  }

  const s = data.summary || {};
  const rows = data.rows || [];
  const disp = data.dispersion_series || [];

  wrap.innerHTML = `
    <div class="kpi-grid kpi-grid-4">
      <div class="kpi-card highlight">
        <div class="kpi-label">最新日期 / 覆盖省份</div>
        <div class="kpi-value num">${s.provinces_covered ?? 0} / 31 省</div>
        <div class="kpi-sub">数据日期：${esc(data.latest_date || "-")}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">省份中位利差 / 全国基准</div>
        <div class="kpi-value num">${fmtNum(s.median_spread_bp, 1)} BP</div>
        <div class="kpi-sub">全国同期 ${esc(STATE.rgRating)} ${esc(STATE.rgTenor)}：${fmtNum(data.national_spread_bp, 1)} BP</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">横截面标准差 (Std)</div>
        <div class="kpi-value num">${fmtNum(s.std_bp, 2)} BP</div>
        <div class="kpi-sub">反映省际风险溢价分化程度</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">四分位距 (P75 - P25)</div>
        <div class="kpi-value num">${fmtNum(s.iqr_bp, 2)} BP</div>
        <div class="kpi-sub">剔除极端尾部省后的分化带宽</div>
      </div>
    </div>
    <div class="chart-box mt-12" id="chartRegionalBar"></div>
    <div class="chart-box chart-sm" id="chartRegionalDisp"></div>
    <div class="table-wrap mt-12">
      <table class="fin-table">
        <thead><tr><th>省份</th><th class="num-col">信用利差(BP)</th><th class="num-col">区域超额利差(BP)</th><th class="num-col">月变动(BP)</th><th class="num-col">样本内历史分位(%)</th><th class="num-col">收益率(%)</th></tr></thead>
        <tbody>${rows
          .map(
            (r) => `<tr>
              <td><strong>${esc(r.province)}</strong></td>
              <td class="num-col">${fmtNum(r.spread_bp, 2)}</td>
              <td class="num-col">${fmtNum(r.excess_spread_bp, 2, true)}</td>
              <td class="num-col">${fmtNum(r.chg_1m_bp, 2, true)}</td>
              <td class="num-col">${fmtNum(r.hist_pct, 1)}</td>
              <td class="num-col">${fmtNum(r.yield_pct, 4)}</td>
            </tr>`
          )
          .join("")}</tbody>
      </table>
    </div>
  `;

  const ascRows = [...rows].reverse();
  plotLineOrDual("chartRegionalBar", [
    {
      y: ascRows.map((r) => r.province),
      x: ascRows.map((r) => r.spread_bp),
      name: "区域利差(BP)",
      type: "bar",
      orientation: "h",
      marker: { color: "#1d4ed8" },
    },
  ], {
    title: `${data.latest_date} · ${STATE.rgRating} ${STATE.rgTenor} 各省城投信用利差排名 (BP)`,
    height: Math.max(360, ascRows.length * 24 + 120),
    margin: { l: 75, r: 30, t: 48, b: 60 },
    xaxis: { title: "信用利差 (BP)" },
  });

  if (disp.length > 0) {
    plotLineOrDual("chartRegionalDisp", [
      { x: disp.map((d) => d.date), y: disp.map((d) => d.std_bp), name: "跨省标准差 (BP)", type: "scatter", mode: "lines+markers", line: { color: "#dc2626", width: 2 } },
      { x: disp.map((d) => d.date), y: disp.map((d) => d.iqr_bp), name: "四分位距 IQR (BP)", type: "scatter", mode: "lines+markers", line: { color: "#d97706", width: 2 } },
    ], {
      title: "区域利差离散度走势（标准差 vs 四分位距）",
      height: 290,
      margin: { l: 55, r: 30, t: 46, b: 78 },
      legend: { orientation: "h", x: 0.5, xanchor: "center", y: -0.24, yanchor: "top" },
      yaxis: { title: "离散度 (BP)" },
    });
  }
}

function plotLineOrDual(containerId, traces, layoutExtra) {
  const layout = Object.assign(
    {
      paper_bgcolor: "#ffffff",
      plot_bgcolor: "#ffffff",
      font: { family: "Inter, 'PingFang SC', 'Microsoft YaHei', sans-serif", color: "#0f172a" },
      xaxis: { showgrid: true, gridcolor: "#f1f5f9" },
      yaxis: { showgrid: true, gridcolor: "#f1f5f9" },
    },
    layoutExtra || {}
  );
  Plotly.react(document.getElementById(containerId), traces, layout, {
    responsive: true,
    displaylogo: false,
    modeBarButtonsToRemove: ["lasso2d", "select2d"],
  });
}

async function refreshActivePage() {
  if (!STATE.boot || !STATE.series) return;
  if (STATE.page === "overview") renderOverview();
  else if (STATE.page === "structure") renderStructure();
  else if (STATE.page === "scenario") renderScenario();
  else if (STATE.page === "events") renderEvents();
  else if (STATE.page === "quality") renderQuality();
  else if (STATE.page === "backtest" || STATE.page === "macro" || STATE.page === "regional") {
    try {
      await ensureV2Data();
      if (STATE.page === "backtest") renderBacktest();
      else if (STATE.page === "macro") renderMacro();
      else if (STATE.page === "regional") renderRegional();
    } catch (err) {
      showToast(`V2.0 数据加载失败：${err.message}`, "error", 6000);
    }
  }
  setTimeout(resizeVisiblePlots, 50);
}

function switchPage(pageName) {
  STATE.page = pageName;
  document.querySelectorAll(".nav-item").forEach((b) => b.classList.toggle("active", b.dataset.page === pageName));
  document.querySelectorAll(".page-panel").forEach((p) => p.classList.toggle("active", p.id === `page-${pageName}`));
  refreshActivePage();
}

function applyScenarioPreset() {
  const b = STATE.boot;
  if (!b) return;
  const r = document.getElementById("scPresetRating").value;
  const t = document.getElementById("scPresetTenor").value;
  const ytm = b.ytm_presets?.[STATE.benchmark]?.[r]?.[t] ?? b.ytm_presets?.CDB?.[r]?.[t];
  const dur = b.default_durations?.[t];
  if (ytm !== undefined) document.getElementById("scYtm").value = Number(ytm).toFixed(4);
  if (dur !== undefined) document.getElementById("scDuration").value = Number(dur).toFixed(2);
  if (b.latest_r007 !== undefined) document.getElementById("scFundingRate").value = Number(b.latest_r007).toFixed(4);
}

function exportThermometerCsv() {
  const rows = getFilteredThermometerRows();
  if (rows.length === 0) {
    showToast("当前没有可导出的温度计数据。", "error");
    return;
  }
  const headers = ["评级", "期限", "最新日期", "到期收益率(%)", "信用利差(BP)", "近1周变动(BP)", "近1月变动(BP)", "YTD变动(BP)", "近1年分位(%)", "近3年分位(%)", "近5年分位(%)", "2015至今分位(%)", "化债后分位(%)"];
  const keys = ["rating", "tenor", "date", "yield_pct", "value_bp", "delta_5d_bp", "delta_20d_bp", "delta_ytd_bp", "pct_1y", "pct_3y", "pct_5y", "pct_since_2015", "pct_post_2023h2"];
  const lines = [headers.join(",")];
  rows.forEach((r) => {
    lines.push(keys.map((k) => (r[k] === null || r[k] === undefined ? "" : r[k])).join(","));
  });
  const blob = new Blob(["\ufeff" + lines.join("\n")], { type: "text/csv;charset=utf-8;" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `lgfv_thermometer_${STATE.benchmark}_${STATE.boot?.latest_trade_date || "latest"}.csv`;
  a.click();
  URL.revokeObjectURL(a.href);
}

async function bootstrapStaticApp() {
  const [bootRes, seriesRes] = await Promise.all([fetch("./data/bootstrap.json"), fetch("./data/series.json")]);
  if (!bootRes.ok || !seriesRes.ok) {
    throw new Error("无法读取静态数据文件 (./data/bootstrap.json 或 ./data/series.json)");
  }
  STATE.boot = await bootRes.json();
  STATE.series = await seriesRes.json();

  const b = STATE.boot;
  document.getElementById("sideLatestDate").textContent = b.latest_trade_date || "-";
  document.getElementById("sideDateRange").textContent =
    b.earliest_trade_date && b.latest_trade_date ? `${b.earliest_trade_date.slice(0, 7)} ~ ${b.latest_trade_date.slice(0, 7)}` : "-";
  document.getElementById("sideSources").textContent = (b.active_sources || []).join(", ") || "-";
  const xc = b.ifind_cross_check || {};
  document.getElementById("sideCrossCheck").textContent = xc.status === "ok" ? `通过 (${xc.max_diff_bp} BP)` : (xc.status || "-");
  document.getElementById("staticBadge").textContent = `数据截至 ${b.latest_trade_date || "-"} · 静态托管版`;

  const tfSel = document.getElementById("ctrlTimeframe");
  tfSel.innerHTML = (b.timeframes || []).map((t) => `<option value="${esc(t)}">${esc(t)}</option>`).join("");
  tfSel.value = STATE.timeframe;

  const pwSel = document.getElementById("ctrlPctWindow");
  pwSel.innerHTML = (b.pct_windows || []).map((p) => `<option value="${esc(p.value)}">${esc(p.label)}</option>`).join("");
  pwSel.value = STATE.pctWindow;

  const ratings = b.target_ratings || ["AAA", "AA+", "AA", "AA(2)", "AA-"];
  ["ovHighlightRating", "stCtsRating", "scPresetRating", "btRating"].forEach((id) => {
    const sel = document.getElementById(id);
    if (!sel) return;
    sel.innerHTML = ratings.map((r) => `<option value="${esc(r)}">${esc(r)}</option>`).join("");
    sel.value = ratings.includes("AA(2)") ? "AA(2)" : ratings[0];
  });

  applyScenarioPreset();
  syncEventSelectors();

  // Wire listeners
  document.querySelectorAll("#navList .nav-item").forEach((btn) => {
    btn.addEventListener("click", () => switchPage(btn.dataset.page));
  });
  tfSel.addEventListener("change", () => {
    STATE.timeframe = tfSel.value;
    refreshActivePage();
  });
  pwSel.addEventListener("change", () => {
    STATE.pctWindow = pwSel.value;
    if (STATE.page === "overview") renderThermometerTable();
  });
  document.querySelectorAll("#ctrlBenchmark .seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#ctrlBenchmark .seg-btn").forEach((x) => x.classList.remove("active"));
      btn.classList.add("active");
      STATE.benchmark = btn.dataset.val;
      refreshActivePage();
    });
  });
  document.querySelectorAll("#ctrlTenor .seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#ctrlTenor .seg-btn").forEach((x) => x.classList.remove("active"));
      btn.classList.add("active");
      STATE.tenor = btn.dataset.val;
      refreshActivePage();
    });
  });
  document.getElementById("ctrlExtraTenors").addEventListener("change", (e) => {
    STATE.extraTenors = e.target.checked;
    if (STATE.page === "overview") renderThermometerTable();
  });
  document.getElementById("btnExportCsv").addEventListener("click", exportThermometerCsv);
  document.getElementById("btnPrintPdf").addEventListener("click", () => window.print());

  document.getElementById("ovHighlightRating").addEventListener("change", (e) => {
    STATE.highlightRating = e.target.value;
    renderOverview();
  });
  document.getElementById("ovShowEvents").addEventListener("change", (e) => {
    STATE.showEvents = e.target.checked;
    renderOverview();
  });

  document.getElementById("stCtsRating").addEventListener("change", (e) => {
    STATE.ctsRating = e.target.value;
    renderStructure();
  });
  document.getElementById("stCtsPair").addEventListener("change", (e) => {
    STATE.ctsPair = e.target.value;
    renderStructure();
  });
  document.getElementById("stRsPair").addEventListener("change", (e) => {
    STATE.rsPair = e.target.value;
    renderStructure();
  });

  document.getElementById("btnLoadPreset").addEventListener("click", () => {
    applyScenarioPreset();
    renderScenario();
  });
  document.querySelectorAll("#scHorizon .seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#scHorizon .seg-btn").forEach((x) => x.classList.remove("active"));
      btn.classList.add("active");
      STATE.scHorizon = Number(btn.dataset.val);
      renderScenario();
    });
  });
  ["scYtm", "scDuration", "scBenchShift", "scSpreadShift", "scLeverage", "scFundingRate", "scUseLeveredMatrix"].forEach(
    (id) => {
      const handler = () => {
        const bVal = Number(document.getElementById("scBenchShift").value);
        const sVal = Number(document.getElementById("scSpreadShift").value);
        const lVal = Number(document.getElementById("scLeverage").value);
        document.getElementById("scBenchVal").textContent = `${bVal > 0 ? "+" : ""}${bVal} BP`;
        document.getElementById("scSpreadVal").textContent = `${sVal > 0 ? "+" : ""}${sVal} BP`;
        document.getElementById("scLevVal").textContent = `${lVal.toFixed(1)}x`;
        renderScenario();
      };
      document.getElementById(id).addEventListener("input", handler);
      document.getElementById(id).addEventListener("change", handler);
    }
  );

  document.getElementById("evMetricType").addEventListener("change", () => {
    syncEventSelectors();
    renderEvents();
  });
  document.getElementById("evRating").addEventListener("change", (e) => {
    STATE.evRating = e.target.value;
    renderEvents();
  });
  document.getElementById("evTenor").addEventListener("change", (e) => {
    STATE.evTenor = e.target.value;
    renderEvents();
  });

  // Page 04/06/07 V2.0-A listeners
  ["btPair", "btRating", "btHorizon"].forEach((id) => {
    const el = document.getElementById(id);
    if (el) {
      el.addEventListener("change", (e) => {
        STATE[id] = e.target.value;
        renderBacktest();
      });
    }
  });
  ["mcIndicator", "mcRating"].forEach((id) => {
    const el = document.getElementById(id);
    if (el) {
      el.addEventListener("change", (e) => {
        STATE[id] = e.target.value;
        renderMacro();
      });
    }
  });
  ["rgRating", "rgTenor"].forEach((id) => {
    const el = document.getElementById(id);
    if (el) {
      el.addEventListener("change", (e) => {
        STATE[id] = e.target.value;
        renderRegional();
      });
    }
  });
  const tplBtn = document.getElementById("btnDownloadRegionalTemplate");
  if (tplBtn) {
    tplBtn.addEventListener("click", async () => {
      try {
        const v2 = await ensureV2Data();
        downloadRegionalTemplateCsv(v2?.regional?.template_csv);
      } catch {
        downloadRegionalTemplateCsv(null);
      }
    });
  }

  window.addEventListener("resize", resizeVisiblePlots);
  await refreshActivePage();
  ensureV2Data().catch(() => {});
}

document.addEventListener("DOMContentLoaded", () => {
  bootstrapStaticApp().catch((err) => {
    showToast(`静态数据初始化失败：${err.message}`, "error", 0);
  });
});
