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
  evSingleEvent: "2026_high_grade_rebound",
  evCrossTenor: "3Y",
  btPair: "ALL",
  btRating: "AA(2)",
  btHorizon: "6M",
  mcIndicator: "TSF_STOCK_YOY",
  mcRating: "AA(2)",
  rgCombo: "",
  rgProvinces: ["陕西", "云南", "天津", "山东", "河南", "贵州", "江苏", "浙江", "全国"],
  ctMethod: "",
  ctProvince: "全部",
  ctSearch: "",
  ctYtmBench: "CGB",
  ctYtmTenor: "3Y",
  ctChartMode: "spread",
  ctSelectedCities: ["江苏|苏州市", "江苏|徐州市", "浙江|宁波市", "河北|石家庄市", "山东|淄博市", "贵州|遵义市"],
  boot: null,
  series: null,
  v2: null,
  v2Promise: null,
  city: null,
  cityPromise: null,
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

  // 4b. Rating Spread Acceleration & Streak Table + Chart
  const accelMap = s.rating_accel?.[STATE.tenor] || {};
  const accelPairs = ["AA(2)-AAA", "AA-AAA", "AA--AAA", "AA+-AAA", "AA-AA+", "AA(2)-AA"].filter((p) => accelMap[p]);
  const aWrap = document.getElementById("ratingAccelTableWrap");
  if (aWrap) {
    aWrap.innerHTML =
      accelPairs.length === 0
        ? `<p class="card-sub">暂无加速度序列。</p>`
        : `<table class="fin-table">
            <thead><tr><th>等级组合 (${esc(STATE.tenor)})</th><th class="num-col">当前利差(BP)</th><th class="num-col">20日变动(BP)</th><th class="num-col">20日二阶加速度(BP)</th><th class="num-col">连续加速日数</th><th>动能研判</th></tr></thead>
            <tbody>${accelPairs
              .map((p) => {
                const info = accelMap[p];
                const a20 = info.latest_a20;
                const st = info.streak ?? 0;
                const badge = st >= 5 && (a20 ?? 0) > 0
                  ? `<span class="status-pill status-bad">持续加速走阔</span>`
                  : (a20 ?? 0) > 0
                  ? `<span class="status-pill status-warn">边际走阔</span>`
                  : `<span class="status-pill status-ok">动能趋缓/收敛</span>`;
                return `<tr>
                  <td><strong>${esc(p)}</strong></td>
                  <td class="num-col">${fmtNum(info.latest_v, 2)}</td>
                  <td class="num-col">${fmtNum(info.latest_d20, 2, true)}</td>
                  <td class="num-col">${fmtNum(a20, 2, true)}</td>
                  <td class="num-col">${st} 日</td>
                  <td>${badge}</td>
                </tr>`;
              })
              .join("")}</tbody>
          </table>`;
  }
  const accelTraces = [];
  const accelColors = { "AA(2)-AAA": "#d97706", "AA-AAA": "#0d9488", "AA--AAA": "#dc2626", "AA+-AAA": "#0284c7", "AA-AA+": "#7c3aed", "AA(2)-AA": "#475569" };
  accelPairs.slice(0, 4).forEach((p) => {
    accelTraces.push({
      type: "scatter",
      mode: "lines",
      name: `${p} 加速度`,
      x: subDates,
      y: (accelMap[p].a20 || []).slice(startIdx),
      line: { color: accelColors[p] || "#1d4ed8", width: 1.9 },
    });
  });
  renderPlot("chartRatingAccel", accelTraces, {
    title: { text: `等级利差 20日加速度序列（${STATE.tenor}，>0 表示走阔加速）`, font: { size: 14 } },
    height: 300,
    yaxis: { title: "二阶加速度 (BP)" },
    legend: { orientation: "h", yanchor: "top", y: -0.24, xanchor: "center", x: 0.5 },
    margin: { l: 55, r: 25, t: 48, b: 80 },
    shapes: [{ type: "line", xref: "paper", x0: 0, x1: 1, y0: 0, y1: 0, line: { color: "#94a3b8", width: 1, dash: "dot" } }],
  });

  // 5. Funding Percentiles KPI + Funding & Carry Chart
  const fpMap = b.funding_percentiles || {};
  const fkWrap = document.getElementById("fundingKpis");
  if (fkWrap) {
    fkWrap.innerHTML = ["DR007", "R007", "R007-DR007"]
      .map((k) => {
        const it = fpMap[k] || {};
        const lbl = k === "R007-DR007" ? "非银分层 (R007-DR007)" : `${k} 资金利率`;
        return `<div class="kpi-card">
          <div class="kpi-label">${esc(lbl)}</div>
          <div class="kpi-value num">${it.latest_value !== undefined ? fmtNum(it.latest_value, it.unit === "%" ? 4 : 2, false, it.unit === "%" ? "%" : " BP") : "-"}</div>
          <div class="kpi-sub">近1年分位 ${fmtNum(it.pct_1y, 1, false, "%")} · 近3年分位 ${fmtNum(it.pct_3y, 1, false, "%")} · 20D ${fmtNum(it.delta_20d_bp, 1, true, "BP")}</div>
        </div>`;
      })
      .join("");
  }

  // 5b. Funding & carry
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

function evaluateScenarioMath(
  ytmPct,
  modDur,
  horizonMonths,
  benchBp,
  spreadBp,
  levRatio,
  fundingPct,
  opts = {}
) {
  const years = horizonMonths / 12.0;
  const staticCarry = ytmPct * years;
  const rolldownBp = Number(opts.rolldownAnnualBp || 0);
  const convexity = Number(opts.convexity || 0);
  const tradeCostBp = Number(opts.tradingCostBp || 0);
  const creditLossBp = Number(opts.creditLossAnnualBp || 0);

  const rolldownPnl = (rolldownBp / 100.0) * years;
  const benchPnl = -modDur * (benchBp / 100.0);
  const spreadPnl = -modDur * (spreadBp / 100.0);
  const totalShiftDec = (benchBp + spreadBp) / 10000.0;
  const convexityPnl = 0.5 * convexity * (totalShiftDec * totalShiftDec) * 100.0;
  const costAndCredit = -(tradeCostBp / 100.0) - (creditLossBp / 100.0) * years;
  const unleveredTotal = staticCarry + rolldownPnl + benchPnl + spreadPnl + convexityPnl + costAndCredit;
  const breakevenBp = ((staticCarry + rolldownPnl + benchPnl + costAndCredit) / modDur) * 100.0;
  const fundingCost = (levRatio - 1.0) * fundingPct * years;
  const leveredTotal = levRatio * unleveredTotal - fundingCost;
  return {
    staticCarry,
    rolldownPnl,
    benchPnl,
    spreadPnl,
    convexityPnl,
    costAndCredit,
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
  const enableSecond = document.getElementById("scEnableSecondOrder")?.checked ?? false;
  const secondWrap = document.getElementById("scSecondOrderFields");
  if (secondWrap) secondWrap.style.opacity = enableSecond ? "1" : "0.45";

  const opts = enableSecond
    ? {
        rolldownAnnualBp: Number(document.getElementById("scRolldown")?.value || 0),
        convexity: Number(document.getElementById("scConvexity")?.value || 0),
        tradingCostBp: Number(document.getElementById("scTradeCost")?.value || 0),
        creditLossAnnualBp: Number(document.getElementById("scCreditLoss")?.value || 0),
      }
    : { rolldownAnnualBp: 0, convexity: 0, tradingCostBp: 0, creditLossAnnualBp: 0 };

  const r = evaluateScenarioMath(ytm, dur, horizon, benchBp, spreadBp, lev, fundRate, opts);
  const retCls = r.unleveredTotal >= 0 ? "delta-neg" : "delta-pos";

  document.getElementById("scenarioKpis").innerHTML = `
    <div class="kpi-card highlight">
      <div class="kpi-label">预计持有期收益(无杠杆)</div>
      <div class="kpi-value num ${retCls}">${fmtNum(r.unleveredTotal, 2, true, "%")}</div>
      <div class="kpi-sub">持有 ${horizon} 个月 · ${enableSecond ? "二阶完整版" : "一阶近似"}</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">静态票息 + 骑乘</div>
      <div class="kpi-value num">${fmtNum(r.staticCarry + r.rolldownPnl, 2, true, "%")}</div>
      <div class="kpi-sub">票息 ${fmtNum(r.staticCarry, 2, true, "%")} · 骑乘 ${fmtNum(r.rolldownPnl, 2, true, "%")}</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">利率 + 利差久期贡献</div>
      <div class="kpi-value num">${fmtNum(r.benchPnl + r.spreadPnl, 2, true, "%")}</div>
      <div class="kpi-sub">利率 ${fmtNum(r.benchPnl, 2, true, "%")} · 利差 ${fmtNum(r.spreadPnl, 2, true, "%")}</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">凸性修正 / 成本扣减</div>
      <div class="kpi-value num">${fmtNum(r.convexityPnl + r.costAndCredit, 2, true, "%")}</div>
      <div class="kpi-sub">凸性 ${fmtNum(r.convexityPnl, 2, true, "%")} · 成本 ${fmtNum(r.costAndCredit, 2, true, "%")}</div>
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
      const m = evaluateScenarioMath(ytm, dur, horizon, bm, sp, lev, fundRate, opts);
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
    title: { text: `八大历史事件窗口利差变化轨迹对比（${STATE.evRating} (${STATE.evTenor})）`, font: { size: 14 } },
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

  renderSingleEventCrossRating();
}

function renderSingleEventCrossRating() {
  const s = STATE.series;
  const events = STATE.boot?.historical_events || [];
  const ev = events.find((e) => e.id === STATE.evSingleEvent) || events[events.length - 1];
  const tWrap = document.getElementById("eventCrossTableWrap");
  if (!ev || !tWrap || !s) return;

  const dates = s.dates || [];
  const tenor = STATE.evCrossTenor || "3Y";
  const bench = STATE.benchmark || "CDB";
  const specs = [
    { label: "AAA 信用利差", arr: s.credit_spread?.[bench]?.[tenor]?.["AAA"], color: "#1d4ed8", dash: "solid" },
    { label: "AA+ 信用利差", arr: s.credit_spread?.[bench]?.[tenor]?.["AA+"], color: "#0284c7", dash: "solid" },
    { label: "AA 信用利差", arr: s.credit_spread?.[bench]?.[tenor]?.["AA"], color: "#0d9488", dash: "solid" },
    { label: "AA(2) 信用利差", arr: s.credit_spread?.[bench]?.[tenor]?.["AA(2)"], color: "#d97706", dash: "solid" },
    { label: "AA+-AAA 等级利差", arr: s.adjacent_rating_spread?.[tenor]?.["AA+-AAA"], color: "#64748b", dash: "dot" },
    { label: "AA-AA+ 等级利差", arr: s.adjacent_rating_spread?.[tenor]?.["AA-AA+"], color: "#7c3aed", dash: "dash" },
    { label: "AA(2)-AAA 等级利差", arr: s.rating_spread?.[tenor]?.["AA(2)-AAA"]?.v, color: "#dc2626", dash: "dash" },
  ];

  const crossRows = [];
  const traces = [];
  specs.forEach((sp) => {
    if (!sp.arr) return;
    const vDates = [];
    const vVals = [];
    for (let i = 0; i < dates.length; i++) {
      if (sp.arr[i] !== null && sp.arr[i] !== undefined) {
        vDates.push(dates[i]);
        vVals.push(Number(sp.arr[i]));
      }
    }
    const idx0 = vDates.findIndex((d) => d >= ev.date);
    if (idx0 < 0) return;
    const t0Val = vVals[idx0];
    const deltaAt = (h) => (idx0 + h < vVals.length ? vVals[idx0 + h] - t0Val : null);
    crossRows.push({
      label: sp.label,
      t0Date: vDates[idx0],
      t0Val,
      d5: deltaAt(5),
      d10: deltaAt(10),
      d20: deltaAt(20),
      d40: deltaAt(40),
      dLatest: vVals[vVals.length - 1] - t0Val,
    });
    const lo = Math.max(0, idx0 - 20);
    const hi = Math.min(vVals.length, idx0 + 41);
    const xs = [];
    const ys = [];
    for (let k = lo; k < hi; k++) {
      xs.push(k - idx0);
      ys.push(Number((vVals[k] - t0Val).toFixed(2)));
    }
    traces.push({
      type: "scatter",
      mode: "lines",
      name: sp.label,
      x: xs,
      y: ys,
      line: { color: sp.color, width: 2.0, dash: sp.dash },
    });
  });

  tWrap.innerHTML = crossRows.length === 0
    ? `<p class="card-sub">当前事件尚无可用跨评级数据。</p>`
    : `<table class="fin-table">
        <thead><tr><th>评级/利差序列 (${esc(tenor)})</th><th>基准日(T0)</th><th class="num-col">T0水平(BP)</th><th class="num-col">T+5(BP)</th><th class="num-col">T+10(BP)</th><th class="num-col">T+20(BP)</th><th class="num-col">T+40(BP)</th><th class="num-col">至最新变动(BP)</th></tr></thead>
        <tbody>${crossRows
          .map((r) => `<tr>
            <td><strong>${esc(r.label)}</strong></td>
            <td class="num-col">${esc(r.t0Date)}</td>
            <td class="num-col">${fmtNum(r.t0Val, 2)}</td>
            <td class="num-col">${fmtNum(r.d5, 2, true)}</td>
            <td class="num-col">${fmtNum(r.d10, 2, true)}</td>
            <td class="num-col">${fmtNum(r.d20, 2, true)}</td>
            <td class="num-col">${fmtNum(r.d40, 2, true)}</td>
            <td class="num-col">${fmtNum(r.dLatest, 2, true)}</td>
          </tr>`)
          .join("")}</tbody>
      </table>`;

  renderPlot("chartEventCrossRating", traces, {
    title: { text: `${ev.name} · 各评级信用/等级利差相对 T0 变化 (${tenor})`, font: { size: 14 } },
    height: 330,
    xaxis: { title: "相对事件日 T0 交易日数" },
    yaxis: { title: "较 T0 变动 (BP)" },
    legend: { orientation: "h", yanchor: "top", y: -0.24, xanchor: "center", x: 0.5 },
    margin: { l: 55, r: 25, t: 48, b: 84 },
    shapes: [
      { type: "line", xref: "x", x0: 0, x1: 0, yref: "paper", y0: 0, y1: 1, line: { color: "#334155", width: 1.3, dash: "dash" } },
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
      <div class="kpi-sub">最近构建：${esc(b.generated_at || "-")} · 口径 v${esc(b.calc_version || "2.1.0")}</div>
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
  renderAnomalyTable(b.yield_anomalies || {});
}

function renderAnomalyTable(anom) {
  const wrap = document.getElementById("anomalyTableWrap");
  const info = document.getElementById("anomalySummaryInfo");
  if (!wrap) return;
  const items = anom.recent_items || [];
  if (info) {
    info.textContent = `近 ${anom.lookback_days ?? 120} 日检出 ${anom.recent_count ?? 0} 条异常（全历史累计 ${anom.total_count ?? 0} 条）。`;
  }
  if (items.length === 0) {
    wrap.innerHTML = `<p class="card-sub">近 ${anom.lookback_days ?? 120} 日未检出非正收益率、单日 ≥50 BP 跳变或跨评级倒挂异常。</p>`;
    return;
  }
  wrap.innerHTML = `<table class="fin-table">
    <thead><tr><th>日期</th><th>异常类型</th><th>曲线/评级对</th><th>期限</th><th>详情说明</th><th>等级</th></tr></thead>
    <tbody>${items
      .slice(0, 30)
      .map((it) => {
        const cls = it.severity === "warning" ? "status-bad" : "status-warn";
        return `<tr>
          <td class="num-col">${esc(it.date)}</td>
          <td>${esc(it.anomaly_type)}</td>
          <td><strong>${esc(it.curve_or_pair)}</strong></td>
          <td>${esc(it.tenor)}</td>
          <td>${esc(it.detail)}</td>
          <td><span class="status-pill ${cls}">${esc(it.severity === "warning" ? "警告" : "提示")}</span></td>
        </tr>`;
      })
      .join("")}</tbody>
  </table>`;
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
      kind: "31省区域利差 (iFinD/手动)",
      key: "REGIONAL_31",
      name: `已覆盖省份 ${reg.provinces_covered ?? 0}/31`,
      earliest: reg.earliest_date || "-",
      latest: reg.latest_date || "-",
      rows: reg.rows ?? 0,
      status: reg.has_data ? "正常" : "待导入",
    },
    {
      kind: "地级市信用利差 (iFinD)",
      key: "CITY_SPREADS",
      name: `已覆盖 ${(cov.city || {}).cities_covered ?? 0} 市 / ${(cov.city || {}).provinces_covered ?? 0} 省`,
      earliest: (cov.city || {}).earliest_date || "-",
      latest: (cov.city || {}).latest_date || "-",
      rows: (cov.city || {}).rows ?? 0,
      status: (cov.city || {}).has_data ? "正常" : "未接入",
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
  const comboSel = document.getElementById("rgCombo");
  const opts = reg.combo_options || [];
  if (comboSel && opts.length > 0 && comboSel.options.length !== opts.length) {
    comboSel.innerHTML = opts.map((o) => `<option value="${esc(o.key)}">${esc(o.label)}</option>`).join("");
  }
  const activeKey = STATE.rgCombo && reg.combos?.[STATE.rgCombo] ? STATE.rgCombo : (reg.default_combo || opts[0]?.key || "");
  if (comboSel && activeKey) comboSel.value = activeKey;
  STATE.rgCombo = activeKey;

  const data = reg.combos?.[activeKey];
  if (!reg.has_data || !data || !data.has_data) {
    const chips = (reg.provinces_31 || []).map((p) => `<span class="prov-chip">${esc(p)}</span>`).join("");
    wrap.innerHTML = `
      <div class="empty-guide">
        <h3>当前尚未检测到区域信用利差序列</h3>
        <p class="card-sub">本模块严格禁止使用模拟数据填充空白。请使用 iFinD 区域更新或导入 CSV/XLSX 至 <code>${esc(reg.import_hint || "data/manual_import/regional/")}</code>。</p>
        <div class="kpi-label">已内置标准化的 31 个省级行政区名称：</div>
        <div class="chip-grid" id="regionalProvinceChips">${chips}</div>
      </div>
    `;
    return;
  }

  const s = data.summary || {};
  const rows = data.rows || [];
  const disp = data.dispersion_series || [];
  const hist = data.history || { dates: [], series: {} };
  const activeLabel = (opts.find((o) => o.key === activeKey) || {}).label || activeKey;

  wrap.innerHTML = `
    <div class="kpi-grid kpi-grid-4">
      <div class="kpi-card highlight">
        <div class="kpi-label">最新日期 / 覆盖省份</div>
        <div class="kpi-value num">${s.provinces_covered ?? 0} / 31 省</div>
        <div class="kpi-sub">数据日期：${esc(data.latest_date || "-")}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">省份中位利差 / 全国基准</div>
        <div class="kpi-value num">${fmtNum(s.median_spread_bp, 2)} BP</div>
        <div class="kpi-sub">全国口径 (${esc(data.tenor)})：${fmtNum(data.national_spread_bp, 2)} BP</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">横截面标准差 (Std)</div>
        <div class="kpi-value num">${fmtNum(s.std_bp, 2)} BP</div>
        <div class="kpi-sub">反映省际风险溢价分化程度</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">四分位距 IQR / 极差</div>
        <div class="kpi-value num">${fmtNum(s.iqr_bp, 2)} BP</div>
        <div class="kpi-sub">极差 Max-Min：${fmtNum(s.max_min_bp, 2)} BP</div>
      </div>
    </div>
    <div class="chart-box mt-12" id="chartRegionalBar"></div>
    <div class="mt-12">
      <div class="kpi-label">多省份历史走势对比（点击下方省份标签即可叠加或取消对比，同步顶部“时间范围”）：</div>
      <div class="chip-grid" id="regProvToggleBar"></div>
    </div>
    <div class="chart-box mt-12" id="chartRegionalHistory"></div>
    <div class="chart-box chart-sm" id="chartRegionalDisp"></div>
    <div class="table-wrap mt-12">
      <table class="fin-table">
        <thead><tr><th>省份</th><th class="num-col">利差(BP)</th><th class="num-col">较全国差值(BP)</th><th class="num-col">近1周变动(BP)</th><th class="num-col">近1月变动(BP)</th><th class="num-col">2015至今分位(%)</th></tr></thead>
        <tbody>${rows
          .map(
            (r) => `<tr>
              <td><strong>${esc(r.province)}</strong></td>
              <td class="num-col">${fmtNum(r.spread_bp, 2)}</td>
              <td class="num-col">${fmtNum(r.excess_spread_bp, 2, true)}</td>
              <td class="num-col">${fmtNum(r.chg_5d_bp, 2, true)}</td>
              <td class="num-col">${fmtNum(r.chg_1m_bp, 2, true)}</td>
              <td class="num-col">${fmtNum(r.hist_pct, 1)}</td>
            </tr>`
          )
          .join("")}</tbody>
      </table>
    </div>
  `;

  const ascRows = [...rows].reverse();
  const med = s.median_spread_bp ?? 0;
  plotLineOrDual("chartRegionalBar", [
    {
      y: ascRows.map((r) => r.province),
      x: ascRows.map((r) => r.spread_bp),
      name: "区域利差(BP)",
      type: "bar",
      orientation: "h",
      marker: { color: ascRows.map((r) => (r.spread_bp >= med ? "#d97706" : "#1d4ed8")) },
    },
  ], {
    title: `${data.latest_date} · ${activeLabel} 各省排序 (BP)`,
    height: Math.max(420, ascRows.length * 22 + 120),
    margin: { l: 75, r: 30, t: 48, b: 60 },
    xaxis: { title: "超额利差 / 信用利差 (BP)" },
  });

  // Multi-province historical chart + clickable chips
  const availCols = Object.keys(hist.series || {});
  const allChoiceNames = ["全国", ...rows.map((r) => r.province)].filter((p, i, arr) => availCols.includes(p) && arr.indexOf(p) === i);
  const toggleBar = document.getElementById("regProvToggleBar");
  if (toggleBar) {
    toggleBar.innerHTML = allChoiceNames
      .map((p) => {
        const isOn = STATE.rgProvinces.includes(p);
        return `<span class="prov-chip clickable ${isOn ? "active" : ""}" data-prov="${esc(p)}">${esc(p)}</span>`;
      })
      .join("");
    toggleBar.querySelectorAll(".prov-chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        const p = chip.dataset.prov;
        if (STATE.rgProvinces.includes(p)) {
          STATE.rgProvinces = STATE.rgProvinces.filter((x) => x !== p);
        } else {
          STATE.rgProvinces = [...STATE.rgProvinces, p];
        }
        renderRegionalHistoryChart(hist, activeLabel);
        toggleBar.querySelectorAll(".prov-chip").forEach((c) => c.classList.toggle("active", STATE.rgProvinces.includes(c.dataset.prov)));
      });
    });
  }
  renderRegionalHistoryChart(hist, activeLabel);

  const dispDates = disp.map((d) => d.date);
  const dStartIdx = getTimeframeStartIdx(dispDates, STATE.timeframe);
  const dispSlice = disp.slice(dStartIdx);
  if (dispSlice.length > 0) {
    plotLineOrDual("chartRegionalDisp", [
      { x: dispSlice.map((d) => d.date), y: dispSlice.map((d) => d.std_bp), name: "跨省标准差 Std (BP, 左轴)", type: "scatter", mode: "lines", line: { color: "#dc2626", width: 2.0 } },
      { x: dispSlice.map((d) => d.date), y: dispSlice.map((d) => d.iqr_bp), name: "四分位距 IQR (BP, 左轴)", type: "scatter", mode: "lines", line: { color: "#d97706", width: 2.0 } },
      { x: dispSlice.map((d) => d.date), y: dispSlice.map((d) => d.max_min_bp), name: "极差 Max-Min (BP, 右轴)", type: "scatter", mode: "lines", yaxis: "y2", line: { color: "#64748b", width: 1.5, dash: "dot" } },
    ], {
      title: `区域分化离散度长周期走势（${activeLabel}）`,
      height: 310,
      hovermode: "x unified",
      margin: { l: 55, r: 55, t: 48, b: 82 },
      legend: { orientation: "h", x: 0.5, xanchor: "center", y: -0.24, yanchor: "top" },
      yaxis: { title: "Std / IQR (BP)" },
      yaxis2: { title: "极差 Max-Min (BP)", overlaying: "y", side: "right", showgrid: false },
    });
  }
}

function renderRegionalHistoryChart(hist, activeLabel) {
  const dates = hist.dates || [];
  const series = hist.series || {};
  const startIdx = getTimeframeStartIdx(dates, STATE.timeframe);
  const dSlice = dates.slice(startIdx);
  const palette = ["#dc2626", "#d97706", "#0284c7", "#0d9488", "#7c3aed", "#1d4ed8", "#16a34a", "#ea580c", "#334155"];
  const traces = STATE.rgProvinces
    .filter((p) => Array.isArray(series[p]))
    .map((p, idx) => ({
      x: dSlice,
      y: series[p].slice(startIdx),
      name: p,
      type: "scatter",
      mode: "lines",
      line: {
        color: p === "全国" ? "#0f172a" : palette[idx % palette.length],
        width: p === "全国" ? 2.4 : 1.8,
        dash: p === "全国" ? "dash" : "solid",
      },
    }));

  plotLineOrDual("chartRegionalHistory", traces, {
    title: `多省份城投超额利差历史走势对比（${activeLabel}，周频抽样）`,
    height: 380,
    hovermode: "x unified",
    margin: { l: 55, r: 25, t: 48, b: 88 },
    legend: { orientation: "h", x: 0.5, xanchor: "center", y: -0.22, yanchor: "top" },
    yaxis: { title: "利差 (BP)" },
  });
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

async function ensureCityData() {
  if (STATE.city) return STATE.city;
  if (!STATE.cityPromise) {
    STATE.cityPromise = fetch("./data/city_spreads.json").then((res) => {
      if (!res.ok) throw new Error("无法加载 ./data/city_spreads.json");
      return res.json();
    });
  }
  STATE.city = await STATE.cityPromise;
  return STATE.city;
}

function renderCitySection() {
  const ct = STATE.city;
  const wrap = document.getElementById("cityBody");
  if (!wrap) return;
  if (!ct || !ct.has_data) {
    wrap.innerHTML = `<p class="card-sub">暂无地级市城投信用利差数据，请运行 <code>run_update.py</code> 获取 iFinD 地级市序列后重建。</p>`;
    return;
  }

  const mSel = document.getElementById("ctMethod");
  const methods = ct.methods || [];
  if (mSel && methods.length > 0 && mSel.options.length !== methods.length) {
    mSel.innerHTML = methods.map((m) => `<option value="${esc(m)}">${esc(m)}</option>`).join("");
  }
  const activeMethod = STATE.ctMethod && ct.by_method?.[STATE.ctMethod] ? STATE.ctMethod : (ct.default_method || methods[0]);
  STATE.ctMethod = activeMethod;
  if (mSel && activeMethod) mSel.value = activeMethod;

  const pSel = document.getElementById("ctProvince");
  const provList = ["全部", ...(ct.provinces || [])];
  if (pSel && pSel.options.length !== provList.length) {
    pSel.innerHTML = provList.map((p) => `<option value="${esc(p)}">${esc(p === "全部" ? "全部省份 (全国)" : p)}</option>`).join("");
  }
  if (pSel) pSel.value = provList.includes(STATE.ctProvince) ? STATE.ctProvince : "全部";

  const mObj = ct.by_method?.[activeMethod];
  if (!mObj) return;

  const benchKey = STATE.ctYtmBench || "CGB";
  const benchTenor = STATE.ctYtmTenor || "3Y";
  const benchLabel = benchKey === "CGB" ? `中债国债 ${benchTenor}` : `中债国开 ${benchTenor}`;
  const refBenchYield = ct.latest_benchmarks?.[benchKey]?.[benchTenor] ?? null;

  const kw = (STATE.ctSearch || "").trim();
  const filteredRows = (mObj.rows || [])
    .filter((r) => (STATE.ctProvince === "全部" || r.province === STATE.ctProvince))
    .filter((r) => (!kw || r.city.includes(kw) || r.province.includes(kw)))
    .map((r) => ({
      ...r,
      est_ytm_pct: refBenchYield !== null ? Number((r.spread_bp / 100.0 + refBenchYield).toFixed(4)) : null,
    }));

  const sortedSpreads = filteredRows.map((r) => r.spread_bp).sort((a, b) => a - b);
  const midSpread = sortedSpreads.length > 0 ? sortedSpreads[Math.floor(sortedSpreads.length / 2)] : null;
  const midYtm = midSpread !== null && refBenchYield !== null ? midSpread / 100.0 + refBenchYield : null;
  const topCity = filteredRows[0];
  const lowCity = filteredRows[filteredRows.length - 1];

  wrap.innerHTML = `
    <div class="kpi-grid kpi-grid-4">
      <div class="kpi-card highlight">
        <div class="kpi-label">筛选覆盖地级市</div>
        <div class="kpi-value num">${filteredRows.length} / ${mObj.cities_covered ?? 0} 市</div>
        <div class="kpi-sub">最新日：${esc(mObj.latest_date || "-")} (${esc(activeMethod)})</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">当前区间中位信用利差</div>
        <div class="kpi-value num">${fmtNum(midSpread, 2)} BP</div>
        <div class="kpi-sub">基准利率：${esc(benchLabel)} = ${fmtNum(refBenchYield, 4, false, "%")}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">中位参考估算到期收益率</div>
        <div class="kpi-value num">${fmtNum(midYtm, 2, false, "%")}</div>
        <div class="kpi-sub">≈ 城市信用利差 + ${esc(benchLabel)} 利率</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">利差极值城市（高 / 低）</div>
        <div class="kpi-value num" style="font-size:16px">${topCity ? `${esc(topCity.city)} ${fmtNum(topCity.spread_bp, 1)}` : "-"}</div>
        <div class="kpi-sub">${lowCity ? `最低：${esc(lowCity.city)} ${fmtNum(lowCity.spread_bp, 1)} BP` : "-"}</div>
      </div>
    </div>
    <div class="chart-box mt-12" id="chartCityBar"></div>
    <div class="mt-12">
      <div class="kpi-label">多城市历史走势对比（点击下方城市标签增删曲线，切换顶部“参考估算 YTM”可看绝对收益率走势）：</div>
      <div class="chip-grid" id="cityToggleBar"></div>
    </div>
    <div class="chart-box mt-12" id="chartCityHistory"></div>
    <div class="table-wrap mt-12" style="max-height:460px;overflow-y:auto;">
      <table class="fin-table">
        <thead><tr>
          <th>省份</th><th>地级市</th><th>最新日期</th>
          <th class="num-col">信用利差(BP)</th><th class="num-col">参考估算YTM(%)</th>
          <th class="num-col">近1周变动(BP)</th><th class="num-col">近1月变动(BP)</th><th class="num-col">2015至今分位(%)</th>
        </tr></thead>
        <tbody>${filteredRows.length === 0
          ? `<tr><td colspan="8" style="text-align:center;color:#64748b;">未找到匹配的地级市</td></tr>`
          : filteredRows
              .map((r) => `<tr>
                <td>${esc(r.province)}</td>
                <td><strong>${esc(r.city)}</strong></td>
                <td class="num-col">${esc(r.latest_date)}</td>
                <td class="num-col">${fmtNum(r.spread_bp, 2)}</td>
                <td class="num-col"><strong>${fmtNum(r.est_ytm_pct, 2, false, "%")}</strong></td>
                <td class="num-col">${fmtNum(r.chg_5d_bp, 2, true)}</td>
                <td class="num-col">${fmtNum(r.chg_1m_bp, 2, true)}</td>
                <td class="num-col">${fmtNum(r.hist_pct, 1)}</td>
              </tr>`)
              .join("")}</tbody>
      </table>
    </div>
    <p class="footnote">口径说明：地级市序列取自同花顺 iFinD 全国分地市城投信用利差聚合指标；参考估算到期收益率 = 地级市信用利差 / 100 + 同日中债国债（或国开债）对应期限收益率，仅用于跨区域近似比较。</p>
  `;

  // Bar chart: all filtered cities when province selected, else Top 30 widest
  const isYtmMode = STATE.ctChartMode === "ytm";
  const barRows = (STATE.ctProvince === "全部" && !kw ? filteredRows.slice(0, 30) : filteredRows).slice().reverse();
  const barX = barRows.map((r) => (isYtmMode ? r.est_ytm_pct : r.spread_bp));
  const barTitle = `${mObj.latest_date} · ${STATE.ctProvince === "全部" && !kw ? "全国前30高利差地级市" : `${STATE.ctProvince}各地级市`} ${isYtmMode ? `参考估算YTM (${benchLabel})` : `信用利差 (${activeMethod})`}`;
  plotLineOrDual("chartCityBar", [
    {
      y: barRows.map((r) => (STATE.ctProvince === "全部" ? `${r.province}·${r.city}` : r.city)),
      x: barX,
      name: isYtmMode ? "参考估算YTM(%)" : "信用利差(BP)",
      type: "bar",
      orientation: "h",
      marker: { color: isYtmMode ? "#0d9488" : "#1d4ed8" },
    },
  ], {
    title: barTitle,
    height: Math.max(340, barRows.length * 22 + 120),
    margin: { l: 120, r: 30, t: 48, b: 60 },
    xaxis: { title: isYtmMode ? "参考估算到期收益率 (%)" : "信用利差 (BP)" },
  });

  // Toggle chips for multi-city history
  const histSeries = mObj.history?.series || {};
  const candidateRows = filteredRows.filter((r) => Array.isArray(histSeries[r.key]));
  const chipPool = candidateRows.slice(0, 24);
  STATE.ctSelectedCities.forEach((k) => {
    if (Array.isArray(histSeries[k]) && !chipPool.some((x) => x.key === k)) {
      const found = (mObj.rows || []).find((r) => r.key === k);
      if (found) chipPool.unshift(found);
    }
  });
  const toggleBar = document.getElementById("cityToggleBar");
  if (toggleBar) {
    toggleBar.innerHTML = chipPool
      .map((r) => {
        const on = STATE.ctSelectedCities.includes(r.key);
        return `<span class="prov-chip clickable ${on ? "active" : ""}" data-city="${esc(r.key)}">${esc(r.province)}·${esc(r.city)}</span>`;
      })
      .join("");
    toggleBar.querySelectorAll(".prov-chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        const k = chip.dataset.city;
        STATE.ctSelectedCities = STATE.ctSelectedCities.includes(k)
          ? STATE.ctSelectedCities.filter((x) => x !== k)
          : [...STATE.ctSelectedCities, k];
        renderCityHistoryChart(ct, mObj);
        toggleBar.querySelectorAll(".prov-chip").forEach((c) => c.classList.toggle("active", STATE.ctSelectedCities.includes(c.dataset.city)));
      });
    });
  }
  renderCityHistoryChart(ct, mObj);
}

function renderCityHistoryChart(ct, mObj) {
  const dates = mObj.history?.dates || [];
  const series = mObj.history?.series || {};
  const startIdx = getTimeframeStartIdx(dates, STATE.timeframe);
  const dSlice = dates.slice(startIdx);
  const isYtmMode = STATE.ctChartMode === "ytm";
  const benchKey = STATE.ctYtmBench || "CGB";
  const benchTenor = STATE.ctYtmTenor || "3Y";
  const benchArr = (ct.weekly_benchmarks?.[benchKey]?.[benchTenor] || []).slice(startIdx);
  const palette = ["#1d4ed8", "#d97706", "#0d9488", "#dc2626", "#7c3aed", "#0284c7", "#16a34a", "#ea580c"];

  const traces = STATE.ctSelectedCities
    .filter((k) => Array.isArray(series[k]))
    .map((k, idx) => {
      const rawArr = series[k].slice(startIdx);
      const yArr = isYtmMode
        ? rawArr.map((v, i) => (v !== null && v !== undefined && benchArr[i] !== null && benchArr[i] !== undefined ? Number((v / 100.0 + benchArr[i]).toFixed(4)) : null))
        : rawArr;
      return {
        x: dSlice,
        y: yArr,
        name: k.replace("|", "·"),
        type: "scatter",
        mode: "lines",
        line: { color: palette[idx % palette.length], width: 1.9 },
      };
    });

  plotLineOrDual("chartCityHistory", traces, {
    title: `多城市城投 ${isYtmMode ? `参考估算到期收益率 (% · 加${benchKey === "CGB" ? "国债" : "国开"}${benchTenor})` : `信用利差 (${mObj.method})`} 历史走势对比`,
    height: 380,
    hovermode: "x unified",
    margin: { l: 55, r: 25, t: 48, b: 88 },
    legend: { orientation: "h", x: 0.5, xanchor: "center", y: -0.22, yanchor: "top" },
    yaxis: { title: isYtmMode ? "参考估算 YTM (%)" : "信用利差 (BP)" },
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
      else if (STATE.page === "regional") {
        renderRegional();
        await ensureCityData();
        renderCitySection();
      }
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
  const rd = b.rolldown_presets?.[STATE.benchmark]?.[r]?.[t] ?? b.rolldown_presets?.CDB?.[r]?.[t];
  if (ytm !== undefined) document.getElementById("scYtm").value = Number(ytm).toFixed(4);
  if (dur !== undefined) document.getElementById("scDuration").value = Number(dur).toFixed(2);
  if (b.latest_r007 !== undefined) document.getElementById("scFundingRate").value = Number(b.latest_r007).toFixed(4);
  if (rd && document.getElementById("scRolldown") && document.getElementById("scConvexity")) {
    document.getElementById("scRolldown").value = Number(rd.rolldown_annual_bp ?? 0).toFixed(1);
    document.getElementById("scConvexity").value = Number(rd.convexity ?? 10.31).toFixed(2);
  }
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
  const evSingleSel = document.getElementById("evSingleEvent");
  if (evSingleSel) {
    const evs = b.historical_events || [];
    evSingleSel.innerHTML = evs.map((e) => `<option value="${esc(e.id)}">${esc(e.name)} (${esc(e.date)})</option>`).join("");
    if (evs.some((e) => e.id === STATE.evSingleEvent)) evSingleSel.value = STATE.evSingleEvent;
    else if (evs.length > 0) {
      STATE.evSingleEvent = evs[evs.length - 1].id;
      evSingleSel.value = STATE.evSingleEvent;
    }
  }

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
  ["scYtm", "scDuration", "scBenchShift", "scSpreadShift", "scLeverage", "scFundingRate", "scUseLeveredMatrix", "scEnableSecondOrder", "scRolldown", "scConvexity", "scTradeCost", "scCreditLoss"].forEach(
    (id) => {
      const el = document.getElementById(id);
      if (!el) return;
      const handler = () => {
        const bVal = Number(document.getElementById("scBenchShift").value);
        const sVal = Number(document.getElementById("scSpreadShift").value);
        const lVal = Number(document.getElementById("scLeverage").value);
        document.getElementById("scBenchVal").textContent = `${bVal > 0 ? "+" : ""}${bVal} BP`;
        document.getElementById("scSpreadVal").textContent = `${sVal > 0 ? "+" : ""}${sVal} BP`;
        document.getElementById("scLevVal").textContent = `${lVal.toFixed(1)}x`;
        renderScenario();
      };
      el.addEventListener("input", handler);
      el.addEventListener("change", handler);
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
  ["evSingleEvent", "evCrossTenor"].forEach((id) => {
    const el = document.getElementById(id);
    if (el) {
      el.addEventListener("change", (e) => {
        STATE[id] = e.target.value;
        renderSingleEventCrossRating();
      });
    }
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
  const rgComboEl = document.getElementById("rgCombo");
  if (rgComboEl) {
    rgComboEl.addEventListener("change", (e) => {
      STATE.rgCombo = e.target.value;
      renderRegional();
    });
  }
  ["ctMethod", "ctProvince", "ctYtmBench", "ctYtmTenor", "ctChartMode"].forEach((id) => {
    const el = document.getElementById(id);
    if (el) {
      el.addEventListener("change", (e) => {
        STATE[id] = e.target.value;
        ensureCityData().then(renderCitySection);
      });
    }
  });
  const ctSearchEl = document.getElementById("ctSearch");
  if (ctSearchEl) {
    ctSearchEl.addEventListener("input", (e) => {
      STATE.ctSearch = e.target.value;
      ensureCityData().then(renderCitySection);
    });
  }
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
  ensureCityData().catch(() => {});
}

document.addEventListener("DOMContentLoaded", () => {
  bootstrapStaticApp().catch((err) => {
    showToast(`静态数据初始化失败：${err.message}`, "error", 0);
  });
});
