/* Frontend application logic for the V1.5 LGFV Credit Spread Research Website */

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
  v2: null,
  city: null,
  loadedPages: new Set(),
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

async function apiGet(url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

async function apiPost(url, payload) {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

function showToast(msg, kind = "info", autoHideMs = 4500) {
  const el = document.getElementById("toastBanner");
  el.textContent = msg;
  el.className = `toast ${kind}`;
  if (autoHideMs > 0) {
    setTimeout(() => {
      el.classList.add("hidden");
    }, autoHideMs);
  }
}

function renderPlot(containerId, figDict) {
  const el = document.getElementById(containerId);
  if (!el || !figDict) return;
  const layout = Object.assign({ autosize: true }, figDict.layout || {});
  Plotly.react(el, figDict.data || [], layout, {
    responsive: true,
    displaylogo: false,
    modeBarButtonsToRemove: ["lasso2d", "select2d"],
  });
}

function resizeVisiblePlots() {
  const activePanel = document.querySelector(".page-panel.active");
  if (!activePanel) return;
  activePanel.querySelectorAll(".chart-box").forEach((box) => {
    if (box.data) {
      Plotly.Plots.resize(box);
    }
  });
}

function updateExportLink() {
  const a = document.getElementById("btnExportHtml");
  const params = new URLSearchParams({
    benchmark: STATE.benchmark,
    tenor: STATE.tenor,
    timeframe: STATE.timeframe,
    pct_window: STATE.pctWindow,
    highlight_rating: STATE.highlightRating,
  });
  a.href = `/api/export/html?${params.toString()}`;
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

function renderThermometerTable(therm) {
  const wrap = document.getElementById("thermometerTableWrap");
  if (!therm || !therm.rows || therm.rows.length === 0) {
    wrap.innerHTML = `<p class="card-sub">当前筛选条件下暂无估值温度计数据。</p>`;
    return;
  }
  const cols = therm.columns;
  const deltaSet = new Set(therm.delta_columns || []);
  const pctSet = new Set(therm.pct_columns || []);
  const numSet = new Set(["到期收益率(%)", "信用利差(BP)", ...deltaSet, ...pctSet]);

  const thead = `<thead><tr>${cols
    .map((c) => `<th class="${numSet.has(c) ? "num-col" : ""}">${esc(c)}</th>`)
    .join("")}</tr></thead>`;

  const tbody = `<tbody>${therm.rows
    .map((row) => {
      const tds = cols
        .map((c) => {
          const val = row[c];
          if (deltaSet.has(c)) {
            if (val === null || val === undefined) return `<td class="num-col muted-cell">-</td>`;
            const n = Number(val);
            const cls = n > 0 ? "delta-pos" : n < 0 ? "delta-neg" : "";
            return `<td class="num-col ${cls}">${fmtNum(n, 2, true)}</td>`;
          }
          if (pctSet.has(c)) {
            if (val === null || val === undefined) return `<td class="num-col muted-cell">-</td>`;
            const cls = pctClass(val);
            return `<td class="num-col"><span class="pct-pill ${cls}">${Number(val).toFixed(1)}%</span></td>`;
          }
          if (c === "到期收益率(%)") {
            return `<td class="num-col">${fmtNum(val, 4)}</td>`;
          }
          if (c === "信用利差(BP)") {
            return `<td class="num-col"><strong>${fmtNum(val, 2)}</strong></td>`;
          }
          return `<td>${esc(val)}</td>`;
        })
        .join("");
      return `<tr>${tds}</tr>`;
    })
    .join("")}</tbody>`;

  wrap.innerHTML = `<table class="fin-table">${thead}${tbody}</table>`;
}

async function loadOverview() {
  const params = new URLSearchParams({
    benchmark: STATE.benchmark,
    tenor: STATE.tenor,
    timeframe: STATE.timeframe,
    pct_window: STATE.pctWindow,
    highlight_rating: STATE.highlightRating,
    show_events: STATE.showEvents ? "1" : "0",
    extra_tenors: STATE.extraTenors ? "1" : "0",
  });
  const data = await apiGet(`/api/overview?${params.toString()}`);

  const k = data.kpis || {};
  const benchTxt = STATE.benchmark === "CDB" ? "中债国开债" : "中债国债";
  document.getElementById("thermBenchTag").textContent = `基准：${benchTxt}`;

  const d20Color = k.highlight_delta_20d_bp > 0 ? "delta-pos" : k.highlight_delta_20d_bp < 0 ? "delta-neg" : "";
  const rsColor = k.rating_spread_delta_20d > 0 ? "delta-pos" : k.rating_spread_delta_20d < 0 ? "delta-neg" : "";

  document.getElementById("overviewKpis").innerHTML = `
    <div class="kpi-card highlight">
      <div class="kpi-label">${esc(k.highlight_label || "核心信用利差")}</div>
      <div class="kpi-value num">${fmtNum(k.highlight_spread_bp, 2, false, " BP")}</div>
      <div class="kpi-sub">20D: <span class="${d20Color}">${fmtNum(k.highlight_delta_20d_bp, 2, true, " BP")}</span></div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">分位数对照 (3Y / 化债后)</div>
      <div class="kpi-value num">${fmtNum(k.highlight_pct_3y, 1, false, "%")} <span style="font-size:14px;color:#64748b">/ ${fmtNum(k.highlight_pct_post, 1, false, "%")}</span></div>
      <div class="kpi-sub">近3年窗口 vs 2023H2 化债后中枢</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">等级利差 ${esc(k.rating_pair_label || "")}</div>
      <div class="kpi-value num">${fmtNum(k.rating_spread_bp, 2, false, " BP")}</div>
      <div class="kpi-sub">20D: <span class="${rsColor}">${fmtNum(k.rating_spread_delta_20d, 2, true, " BP")}</span> · Z=${fmtNum(k.rating_spread_zscore, 2, true)}</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">银行间资金面 (DR007 / R007)</div>
      <div class="kpi-value num">${fmtNum(k.dr007_pct, 2, false, "%")} / ${fmtNum(k.r007_pct, 2, false, "%")}</div>
      <div class="kpi-sub">非银分层：${k.r007_pct !== null && k.dr007_pct !== null ? ((k.r007_pct - k.dr007_pct) * 100).toFixed(1) + " BP" : "-"}</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">最新交易日 / 预警数</div>
      <div class="kpi-value num">${esc(k.latest_trade_date || "-")}</div>
      <div class="kpi-sub">当前触发预警：<strong>${k.alert_count ?? 0}</strong> 项</div>
    </div>
  `;

  renderAlerts(data.alerts, "overviewAlerts");
  renderThermometerTable(data.thermometer);
  renderPlot("chartOverviewCredit", data.credit_fig);
  STATE.loadedPages.add("overview");
}

async function loadStructure() {
  const params = new URLSearchParams({
    benchmark: STATE.benchmark,
    tenor: STATE.tenor,
    timeframe: STATE.timeframe,
    cts_rating: STATE.ctsRating,
    cts_pair: STATE.ctsPair,
    rs_pair: STATE.rsPair,
  });
  const data = await apiGet(`/api/structure?${params.toString()}`);
  const cts = (data.summary && data.summary.cts) || {};
  const rs = (data.summary && data.summary.rating_spread) || {};
  const fd = (data.summary && data.summary.funding) || {};

  document.getElementById("ctsKpis").innerHTML = `
    <div class="kpi-card">
      <div class="kpi-label">城投名义期限利差 (${esc(STATE.ctsRating)} ${esc(STATE.ctsPair)})</div>
      <div class="kpi-value num">${fmtNum(cts.nominal_term_bp, 2, false, " BP")}</div>
      <div class="kpi-sub">含无风险与信用两重期限溢价</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">基准利率期限利差 (${esc(STATE.benchmark)} ${esc(STATE.ctsPair)})</div>
      <div class="kpi-value num">${fmtNum(cts.bench_term_bp, 2, false, " BP")}</div>
      <div class="kpi-sub">纯无风险利率曲线斜率</div>
    </div>
    <div class="kpi-card highlight">
      <div class="kpi-label">纯信用期限利差 (CTS)</div>
      <div class="kpi-value num">${fmtNum(cts.cts_bp, 2, false, " BP")}</div>
      <div class="kpi-sub">20D 变动：${fmtNum(cts.cts_delta_20d_bp, 2, true, " BP")}</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">CTS 近3年分位数</div>
      <div class="kpi-value num">${fmtNum(cts.cts_pct_3y, 1, false, "%")}</div>
      <div class="kpi-sub">评估长端纯信用久期补偿水平</div>
    </div>
  `;

  document.getElementById("rsSubInfo").textContent =
    `最新 ${rs.pair || STATE.rsPair} (${STATE.tenor})：${fmtNum(rs.value_bp, 2, false, " BP")} ｜ 20D：${fmtNum(rs.delta_20d_bp, 2, true, " BP")} ｜ 3Y Z-score：${fmtNum(rs.zscore_20d, 2, true)}`;
  document.getElementById("fundSubInfo").textContent =
    `最新非银分层 R007-DR007：${fmtNum(fd.r007_dr007_bp, 2, false, " BP")} ｜ ${fd.carry_label || "杠杆息差"}：${fmtNum(fd.carry_vs_r007_bp, 2, false, " BP")}`;

  renderPlot("chartCts", data.cts_fig);
  renderPlot("chartTermNominal", data.term_fig);
  renderPlot("chartRatingSpread", data.rating_fig);
  renderPlot("chartAdjacentSpread", data.adjacent_fig);
  renderPlot("chartFundingCarry", data.funding_fig);

  const aWrap = document.getElementById("ratingAccelTableWrap");
  const aRows = data.accel_rows || [];
  if (aWrap) {
    aWrap.innerHTML = aRows.length === 0
      ? `<p class="card-sub">暂无加速度序列。</p>`
      : `<table class="fin-table">
          <thead><tr><th>等级组合 (${esc(STATE.tenor)})</th><th class="num-col">当前利差(BP)</th><th class="num-col">20日变动(BP)</th><th class="num-col">20日二阶加速度(BP)</th><th class="num-col">连续加速日数</th><th>动能研判</th></tr></thead>
          <tbody>${aRows.map((info) => {
            const a20 = info.accel_20d_bp;
            const st = info.accel_pos_streak ?? 0;
            const badge = st >= 5 && (a20 ?? 0) > 0
              ? `<span class="status-pill status-bad">持续加速走阔</span>`
              : (a20 ?? 0) > 0
              ? `<span class="status-pill status-warn">边际走阔</span>`
              : `<span class="status-pill status-ok">动能趋缓/收敛</span>`;
            return `<tr><td><strong>${esc(info.pair)}</strong></td><td class="num-col">${fmtNum(info.value_bp, 2)}</td><td class="num-col">${fmtNum(info.delta_20d_bp, 2, true)}</td><td class="num-col">${fmtNum(a20, 2, true)}</td><td class="num-col">${st} 日</td><td>${badge}</td></tr>`;
          }).join("")}</tbody>
        </table>`;
  }
  const aSeries = data.accel_series || {};
  const aColors = { "AA(2)-AAA": "#d97706", "AA-AAA": "#0d9488", "AA--AAA": "#dc2626", "AA+-AAA": "#0284c7", "AA-AA+": "#7c3aed", "AA(2)-AA": "#475569" };
  const aTraces = Object.keys(aSeries).slice(0, 4).map((p) => ({
    type: "scatter",
    mode: "lines",
    name: `${p} 加速度`,
    x: aSeries[p].dates || [],
    y: aSeries[p].a20 || [],
    line: { color: aColors[p] || "#1d4ed8", width: 1.9 },
  }));
  plotLineOrDual("chartRatingAccel", aTraces, {
    title: { text: `等级利差 20日加速度序列（${STATE.tenor}，>0 表示走阔加速）`, font: { size: 14 } },
    height: 300,
    yaxis: { title: "二阶加速度 (BP)" },
    legend: { orientation: "h", yanchor: "top", y: -0.24, xanchor: "center", x: 0.5 },
    margin: { l: 55, r: 25, t: 48, b: 80 },
    shapes: [{ type: "line", xref: "paper", x0: 0, x1: 1, y0: 0, y1: 0, line: { color: "#94a3b8", width: 1, dash: "dot" } }],
  });

  const fkWrap = document.getElementById("fundingKpis");
  const fpMap = data.funding_percentiles || {};
  if (fkWrap) {
    fkWrap.innerHTML = ["DR007", "R007", "R007-DR007"].map((k) => {
      const it = fpMap[k] || {};
      const lbl = k === "R007-DR007" ? "非银分层 (R007-DR007)" : `${k} 资金利率`;
      return `<div class="kpi-card">
        <div class="kpi-label">${esc(lbl)}</div>
        <div class="kpi-value num">${it.latest_value !== undefined ? fmtNum(it.latest_value, it.unit === "%" ? 4 : 2, false, it.unit === "%" ? "%" : " BP") : "-"}</div>
        <div class="kpi-sub">近1年分位 ${fmtNum(it.pct_1y, 1, false, "%")} · 近3年分位 ${fmtNum(it.pct_3y, 1, false, "%")} · 20D ${fmtNum(it.delta_20d_bp, 1, true, "BP")}</div>
      </div>`;
    }).join("");
  }

  STATE.loadedPages.add("structure");
}

async function runScenario() {
  const enableSecond = document.getElementById("scEnableSecondOrder")?.checked ?? false;
  const secondWrap = document.getElementById("scSecondOrderFields");
  if (secondWrap) secondWrap.style.opacity = enableSecond ? "1" : "0.45";

  const payload = {
    ytm_pct: Number(document.getElementById("scYtm").value),
    mod_duration: Number(document.getElementById("scDuration").value),
    horizon_months: Number(STATE.scHorizon),
    bench_shift_bp: Number(document.getElementById("scBenchShift").value),
    spread_shift_bp: Number(document.getElementById("scSpreadShift").value),
    leverage_ratio: Number(document.getElementById("scLeverage").value),
    funding_rate_pct: Number(document.getElementById("scFundingRate").value),
    use_levered_matrix: document.getElementById("scUseLeveredMatrix").checked,
    rolldown_annual_bp: enableSecond ? Number(document.getElementById("scRolldown")?.value || 0) : 0,
    convexity: enableSecond ? Number(document.getElementById("scConvexity")?.value || 0) : 0,
    trading_cost_bp: enableSecond ? Number(document.getElementById("scTradeCost")?.value || 0) : 0,
    credit_loss_annual_bp: enableSecond ? Number(document.getElementById("scCreditLoss")?.value || 0) : 0,
  };
  const data = await apiPost("/api/scenario", payload);
  const r = data.result;
  const retCls = r.unlevered_total_return_pct >= 0 ? "delta-neg" : "delta-pos";

  document.getElementById("scenarioKpis").innerHTML = `
    <div class="kpi-card highlight">
      <div class="kpi-label">预计持有期收益(无杠杆)</div>
      <div class="kpi-value num ${retCls}">${fmtNum(r.unlevered_total_return_pct, 2, true, "%")}</div>
      <div class="kpi-sub">持有 ${STATE.scHorizon} 个月 · ${enableSecond ? "二阶完整版" : "一阶近似"}</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">静态票息 + 骑乘</div>
      <div class="kpi-value num">${fmtNum((r.static_carry_pct || 0) + (r.rolldown_pnl_pct || 0), 2, true, "%")}</div>
      <div class="kpi-sub">票息 ${fmtNum(r.static_carry_pct, 2, true, "%")} · 骑乘 ${fmtNum(r.rolldown_pnl_pct, 2, true, "%")}</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">利率 + 利差久期贡献</div>
      <div class="kpi-value num">${fmtNum((r.bench_rate_pnl_pct || 0) + (r.spread_pnl_pct || 0), 2, true, "%")}</div>
      <div class="kpi-sub">利率 ${fmtNum(r.bench_rate_pnl_pct, 2, true, "%")} · 利差 ${fmtNum(r.spread_pnl_pct, 2, true, "%")}</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">凸性修正 / 成本扣减</div>
      <div class="kpi-value num">${fmtNum((r.convexity_pnl_pct || 0) + (r.cost_and_credit_pct || 0), 2, true, "%")}</div>
      <div class="kpi-sub">凸性 ${fmtNum(r.convexity_pnl_pct, 2, true, "%")} · 成本 ${fmtNum(r.cost_and_credit_pct, 2, true, "%")}</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">盈亏平衡利差走阔</div>
      <div class="kpi-value num">${fmtNum(r.breakeven_spread_bp, 1, true, " BP")}</div>
      <div class="kpi-sub">抗风险缓冲上限</div>
    </div>
  `;

  const levBanner = document.getElementById("scenarioLevBanner");
  if (payload.leverage_ratio > 1.0) {
    levBanner.classList.remove("hidden");
    levBanner.innerHTML = `<strong>${payload.leverage_ratio.toFixed(1)} 倍杠杆测算</strong>：扣除融资成本 <strong>${fmtNum(r.funding_cost_pct, 2)}%</strong> 后，杠杆后预计持有期总收益为 <strong>${fmtNum(r.levered_total_return_pct, 2, true, "%")}</strong>。`;
  } else {
    levBanner.classList.add("hidden");
  }

  renderPlot("chartScenarioHeatmap", data.heatmap_fig);
  STATE.loadedPages.add("scenario");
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

  if (!ratings.includes(STATE.evRating)) {
    STATE.evRating = ratings.includes("AA(2)") ? "AA(2)" : ratings[0];
  }
  if (!tenors.includes(STATE.evTenor)) {
    STATE.evTenor = tenors.includes("3Y") ? "3Y" : tenors[0];
  }

  rSel.innerHTML = ratings.map((r) => `<option value="${esc(r)}">${esc(r)}</option>`).join("");
  rSel.value = STATE.evRating;
  tSel.innerHTML = tenors.map((t) => `<option value="${esc(t)}">${esc(t)}</option>`).join("");
  tSel.value = STATE.evTenor;
}

async function loadEvents() {
  const params = new URLSearchParams({
    metric_type: STATE.evMetricType,
    benchmark: STATE.evMetricType === "rating_spread" ? "AAA" : STATE.benchmark,
    rating: STATE.evRating,
    tenor: STATE.evTenor,
    event_id: STATE.evSingleEvent,
    cross_tenor: STATE.evCrossTenor,
  });
  const data = await apiGet(`/api/events?${params.toString()}`);

  const wrap = document.getElementById("eventSummaryTableWrap");
  const sum = data.summary || {};
  if (!sum.rows || sum.rows.length === 0) {
    wrap.innerHTML = `<p class="card-sub">当前选择在历史事件窗口内暂无足够数据。</p>`;
  } else {
    const cols = sum.columns;
    const deltaSet = new Set(sum.delta_columns || []);
    const numSet = new Set(["T0利差(BP)", ...deltaSet]);
    const thead = `<thead><tr>${cols
      .map((c) => `<th class="${numSet.has(c) ? "num-col" : ""}">${esc(c)}</th>`)
      .join("")}</tr></thead>`;
    const tbody = `<tbody>${sum.rows
      .map((row) => {
        const tds = cols
          .map((c) => {
            const val = row[c];
            if (deltaSet.has(c)) {
              if (val === null || val === undefined) return `<td class="num-col muted-cell">-</td>`;
              const n = Number(val);
              const cls = n > 0 ? "delta-pos" : n < 0 ? "delta-neg" : "";
              return `<td class="num-col ${cls}">${fmtNum(n, 2, true)}</td>`;
            }
            if (c === "T0利差(BP)") return `<td class="num-col"><strong>${fmtNum(val, 2)}</strong></td>`;
            return `<td>${esc(val)}</td>`;
          })
          .join("");
        return `<tr>${tds}</tr>`;
      })
      .join("")}</tbody>`;
    wrap.innerHTML = `<table class="fin-table">${thead}${tbody}</table>`;
  }

  renderPlot("chartEventTraj", data.trajectory_fig);
  renderWebCrossRating(data.cross_rating || {});
  STATE.loadedPages.add("events");
}

function renderWebCrossRating(cr) {
  const tWrap = document.getElementById("eventCrossTableWrap");
  if (!tWrap) return;
  if (!cr || !cr.has_data) {
    tWrap.innerHTML = `<p class="card-sub">当前事件尚无可用跨评级数据。</p>`;
    return;
  }
  const rows = cr.summary_rows || [];
  tWrap.innerHTML = `<table class="fin-table">
    <thead><tr><th>评级/利差序列 (${esc(cr.tenor)})</th><th>基准日(T0)</th><th class="num-col">T0水平(BP)</th><th class="num-col">T+5(BP)</th><th class="num-col">T+10(BP)</th><th class="num-col">T+20(BP)</th><th class="num-col">T+40(BP)</th><th class="num-col">至最新变动(BP)</th></tr></thead>
    <tbody>${rows.map((r) => `<tr>
      <td><strong>${esc(r.series_label)}</strong></td>
      <td class="num-col">${esc(r.t0_date)}</td>
      <td class="num-col">${fmtNum(r.t0_bp, 2)}</td>
      <td class="num-col">${fmtNum(r.d_5d_bp, 2, true)}</td>
      <td class="num-col">${fmtNum(r.d_10d_bp, 2, true)}</td>
      <td class="num-col">${fmtNum(r.d_20d_bp, 2, true)}</td>
      <td class="num-col">${fmtNum(r.d_40d_bp, 2, true)}</td>
      <td class="num-col">${fmtNum(r.d_latest_bp, 2, true)}</td>
    </tr>`).join("")}</tbody>
  </table>`;
  const trajs = cr.trajectories || {};
  const colors = ["#1d4ed8", "#0284c7", "#0d9488", "#d97706", "#64748b", "#7c3aed", "#dc2626"];
  const traces = Object.keys(trajs).map((lbl, idx) => ({
    type: "scatter",
    mode: "lines",
    name: lbl,
    x: trajs[lbl].map((pt) => pt.day_offset),
    y: trajs[lbl].map((pt) => pt.delta_from_t0_bp),
    line: { color: colors[idx % colors.length], width: 2.0 },
  }));
  plotLineOrDual("chartEventCrossRating", traces, {
    title: { text: `${cr.event?.name || ""} · 各评级利差相对 T0 变化 (${cr.tenor})`, font: { size: 14 } },
    height: 330,
    xaxis: { title: "相对事件日 T0 交易日数" },
    yaxis: { title: "较 T0 变动 (BP)" },
    legend: { orientation: "h", yanchor: "top", y: -0.24, xanchor: "center", x: 0.5 },
    margin: { l: 55, r: 25, t: 48, b: 84 },
  });
}

async function loadQuality() {
  const data = await apiGet("/api/quality");
  const xc = data.ifind_cross_check || {};
  const xcTxt = xc.status === "ok" ? `通过 (${xc.max_diff_bp} BP)` : (xc.status || "-");

  document.getElementById("qualityKpis").innerHTML = `
    <div class="kpi-card">
      <div class="kpi-label">数据覆盖区间</div>
      <div class="kpi-value num" style="font-size:16px">${esc(data.earliest_trade_date || "-")} ~ ${esc(data.latest_trade_date || "-")}</div>
      <div class="kpi-sub">最近更新：${esc(data.updated_at || "-")} · 口径 v${esc(data.calc_version || "2.1.0")}</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">收益率 / 资金面记录</div>
      <div class="kpi-value num">${Number(data.total_yield_rows || 0).toLocaleString()} / ${Number(data.total_funding_rows || 0).toLocaleString()}</div>
      <div class="kpi-sub">衍生指标总计：${Number(data.total_metric_rows || 0).toLocaleString()} 条</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">iFinD 交叉核验</div>
      <div class="kpi-value">${esc(xcTxt)}</div>
      <div class="kpi-sub">匹配点数：${xc.matched_points ?? 0}</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">历史修订记录数</div>
      <div class="kpi-value num">${data.revisions_recorded ?? 0}</div>
      <div class="kpi-sub">近5日回溯变动自动留痕</div>
    </div>
  `;

  const qWrap = document.getElementById("qualityTableWrap");
  const rows = data.curve_quality_report || [];
  if (rows.length === 0) {
    qWrap.innerHTML = `<p class="card-sub">暂无分序列质量报告。</p>`;
  } else {
    qWrap.innerHTML = `<table class="fin-table">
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
  }

  const rWrap = document.getElementById("revisionTableWrap");
  const revs = data.revisions || [];
  if (revs.length === 0) {
    rWrap.innerHTML = `<p class="card-sub">当前尚无触发历史数值修订的记录（回溯窗口内数值无变动时保持为空）。</p>`;
  } else {
    rWrap.innerHTML = `<table class="fin-table">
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
  }
  STATE.loadedPages.add("quality");
  renderV2QualityTable(data.v2_coverage || {});
  const anom = data.yield_anomalies || {};
  const aWrap = document.getElementById("anomalyTableWrap");
  const aInfo = document.getElementById("anomalySummaryInfo");
  if (aInfo) aInfo.textContent = `近 ${anom.lookback_days ?? 120} 日检出 ${anom.recent_count ?? 0} 条异常（全历史累计 ${anom.total_count ?? 0} 条）。`;
  if (aWrap) {
    const items = anom.recent_items || [];
    aWrap.innerHTML = items.length === 0
      ? `<p class="card-sub">近 ${anom.lookback_days ?? 120} 日未检出异常收益率记录。</p>`
      : `<table class="fin-table"><thead><tr><th>日期</th><th>异常类型</th><th>曲线/评级对</th><th>期限</th><th>详情说明</th><th>等级</th></tr></thead><tbody>${items.slice(0, 30).map((it) => {
          const cls = it.severity === "warning" ? "status-bad" : "status-warn";
          return `<tr><td class="num-col">${esc(it.date)}</td><td>${esc(it.anomaly_type)}</td><td><strong>${esc(it.curve_or_pair)}</strong></td><td>${esc(it.tenor)}</td><td>${esc(it.detail)}</td><td><span class="status-pill ${cls}">${esc(it.severity === "warning" ? "警告" : "提示")}</span></td></tr>`;
        }).join("")}</tbody></table>`;
  }
}

function getTimeframeStartIdx(dates, timeframe) {
  if (!dates || dates.length === 0) return 0;
  if (timeframe === "全部") return 0;
  if (timeframe === "2015年至今") return Math.max(0, dates.findIndex((d) => d >= "2015-01-01"));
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

function renderV2QualityTable(cov) {
  const wrap = document.getElementById("v2QualityTableWrap");
  if (!wrap) return;
  const wRows = cov.wealth_indices || [];
  const mRows = cov.macro_indicators || [];
  const reg = cov.regional || {};
  if (wRows.length === 0 && mRows.length === 0) {
    wrap.innerHTML = `<p class="card-sub">暂无 V2.0-A 扩展序列台账，请运行全量或增量更新后查看。</p>`;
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

async function ensureV2Data(force = false) {
  if (STATE.v2 && !force) return STATE.v2;
  STATE.v2 = await apiGet("/api/v2_backtest");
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
  const startIdx = getTimeframeStartIdx(allSeries.map((r) => r.date), STATE.timeframe);
  const sliced = allSeries.slice(startIdx);
  const dts = sliced.map((r) => r.date);
  const baseC = sliced[0]?.credit_nav || 1.0;
  const baseB = sliced[0]?.bench_nav || 1.0;
  const navC = sliced.map((r) => Number((r.credit_nav / baseC).toFixed(4)));
  const navB = sliced.map((r) => Number((r.bench_nav / baseB).toFixed(4)));
  const navEx = sliced.map((_, idx) => Number((navC[idx] / navB[idx]).toFixed(4)));
  let peakC = -Infinity;
  let peakB = -Infinity;
  const ddC = navC.map((v) => { peakC = Math.max(peakC, v); return Number(((v / peakC - 1.0) * 100.0).toFixed(2)); });
  const ddB = navB.map((v) => { peakB = Math.max(peakB, v); return Number(((v / peakB - 1.0) * 100.0).toFixed(2)); });
  const nDays = Math.max(1, navC.length - 1);
  const winRetC = (navC[navC.length - 1] - 1.0) * 100.0;
  const winRetB = (navB[navB.length - 1] - 1.0) * 100.0;
  const winAnnC = (Math.pow(navC[navC.length - 1], 252.0 / nDays) - 1.0) * 100.0;
  const winAnnB = (Math.pow(navB[navB.length - 1], 252.0 / nDays) - 1.0) * 100.0;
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
      <div class="kpi-value num">${fmtNum(Math.min(...ddC), 2, false, "%")}</div>
      <div class="kpi-sub">国开债最大回撤 ${fmtNum(Math.min(...ddB), 2, false, "%")}</div>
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

  const rows = cbObj?.rows || [];
  const hRows = rows.filter((r) => r.horizon_label === STATE.btHorizon);
  const sigBanner = document.getElementById("backtestSignalBanner");
  if (sig) {
    const curRow = hRows.find((r) => r.bucket === sig.bucket);
    sigBanner.innerHTML = curRow && curRow.sample_count > 0
      ? `<strong>当前分位信号映射：</strong>截至 ${esc(sig.date)}，${esc(STATE.btRating)} 3Y 利差为 <strong>${fmtNum(sig.spread_bp, 1)} BP</strong>（近3年分位 <strong>${fmtNum(sig.pct_3y, 1, false, "%")}</strong>，落在 <strong>${esc(sig.bucket)}</strong> 区间）。同分位入场持有 <strong>${esc(STATE.btHorizon)}</strong>（共 ${curRow.sample_count} 次），均值收益 <strong>${fmtNum(curRow.mean_return_pct, 2, true, "%")}</strong>、超额均值 <strong>${fmtNum(curRow.mean_excess_pct, 2, true, "%")}</strong>、正收益胜率 <strong>${fmtNum(curRow.win_rate_pct, 1, false, "%")}</strong>。`
      : `当前位于 ${esc(sig.bucket)} 分位区间（3Y分位 ${fmtNum(sig.pct_3y, 1, false, "%")}）。`;
  }

  plotLineOrDual("chartBacktestBuckets", [
    { x: hRows.map((r) => r.bucket), y: hRows.map((r) => r.mean_return_pct), name: `绝对收益均值 (${STATE.btHorizon})`, type: "bar", marker: { color: "#1d4ed8" } },
    { x: hRows.map((r) => r.bucket), y: hRows.map((r) => r.mean_excess_pct), name: `相对国开超额均值 (${STATE.btHorizon})`, type: "bar", marker: { color: "#d97706" } },
  ], {
    title: `不同买入分位区间持有 ${STATE.btHorizon} 真实财富指数收益均值 (%)`,
    barmode: "group",
    height: 290,
    margin: { l: 55, r: 30, t: 46, b: 78 },
    legend: { orientation: "h", x: 0.5, xanchor: "center", y: -0.25, yanchor: "top" },
    yaxis: { title: "持有期收益率 (%)" },
  });

  document.getElementById("backtestMatrixWrap").innerHTML = rows.length === 0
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

  document.getElementById("macroKpis").innerHTML = ["TSF_STOCK_YOY", "M1_YOY", "FISCAL_REV_YOY", "TSF_CORP_BOND"].map((k) => {
    const item = ind[k] || {};
    const corr = (macro.correlations || []).find((c) => c.key === k);
    return `<div class="kpi-card">
      <div class="kpi-label">${esc(item.name || k)}</div>
      <div class="kpi-value num">${item.latest_value !== null && item.latest_value !== undefined ? fmtNum(item.latest_value, 2, false, ` ${item.unit || ""}`) : "-"}</div>
      <div class="kpi-sub">最新月份 ${esc(item.latest_month || "-")}${corr ? ` · 相关性 r=${fmtNum(corr.corr_level, 2, true)}` : ""}</div>
    </div>`;
  }).join("");

  const startIdx = getTimeframeStartIdx(months.map((m) => `${m}-01`), STATE.timeframe);
  const mSlice = months.slice(startIdx);
  const spreadVals = (macro.spread_monthly?.[STATE.mcRating] || []).slice(startIdx);
  const selInd = ind[STATE.mcIndicator] || {};
  const indVals = (selInd.values || []).slice(startIdx);

  plotLineOrDual("chartMacroOverlay", [
    { x: mSlice, y: spreadVals, name: `${STATE.mcRating} 3Y 国开利差月均值 (BP, 左轴)`, type: "scatter", mode: "lines", line: { color: "#1d4ed8", width: 2.2 } },
    { x: mSlice, y: indVals, name: `${selInd.name || STATE.mcIndicator} (${selInd.unit || ""}, 右轴)`, type: "scatter", mode: "lines", yaxis: "y2", line: { color: "#d97706", width: 2.0 } },
  ], {
    title: `城投信用利差 (${STATE.mcRating} 3Y) vs ${selInd.name || STATE.mcIndicator}`,
    height: 390,
    hovermode: "x unified",
    margin: { l: 55, r: 60, t: 48, b: 84 },
    legend: { orientation: "h", x: 0.5, xanchor: "center", y: -0.2, yanchor: "top" },
    yaxis: { title: "月均信用利差 (BP)" },
    yaxis2: { title: `${selInd.unit || "数值"}`, overlaying: "y", side: "right", showgrid: false },
  });

  plotLineOrDual("chartMacroSupply", [
    { x: mSlice, y: (ind.TSF_CORP_BOND?.values || []).slice(startIdx), name: "社融-企业债券净融资 (亿元, 左轴)", type: "bar", marker: { color: "#0d9488" } },
    { x: mSlice, y: (ind.TSF_MONTHLY?.values || []).slice(startIdx), name: "社融增量当月值 (亿元, 右轴)", type: "scatter", mode: "lines", yaxis: "y2", line: { color: "#475569", width: 1.6 } },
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
  document.getElementById("macroCatalogWrap").innerHTML = `<table class="fin-table">
    <thead><tr><th>指标代码</th><th>指标名称</th><th>维度类别</th><th>数据来源</th><th>最新月份</th><th class="num-col">最新值</th><th class="num-col">样本月数</th><th class="num-col">与AA(2)利差相关系数</th><th>状态</th></tr></thead>
    <tbody>${Object.values(ind)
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
        <p class="card-sub">本模块严格禁止使用模拟数据填充空白。请使用 iFinD 区域更新或将省级利差 CSV/XLSX 放入 <code>${esc(reg.import_hint || "data/manual_import/regional/")}</code> 后点击“立即增量更新”。</p>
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
      <div class="kpi-card highlight"><div class="kpi-label">最新日期 / 覆盖省份</div><div class="kpi-value num">${s.provinces_covered ?? 0} / 31 省</div><div class="kpi-sub">日期：${esc(data.latest_date || "-")}</div></div>
      <div class="kpi-card"><div class="kpi-label">省份中位利差 / 全国基准</div><div class="kpi-value num">${fmtNum(s.median_spread_bp, 2)} BP</div><div class="kpi-sub">全国 (${esc(data.tenor)})：${fmtNum(data.national_spread_bp, 2)} BP</div></div>
      <div class="kpi-card"><div class="kpi-label">横截面标准差 (Std)</div><div class="kpi-value num">${fmtNum(s.std_bp, 2)} BP</div><div class="kpi-sub">省际分化程度</div></div>
      <div class="kpi-card"><div class="kpi-label">四分位距 IQR / 极差</div><div class="kpi-value num">${fmtNum(s.iqr_bp, 2)} BP</div><div class="kpi-sub">极差 Max-Min：${fmtNum(s.max_min_bp, 2)} BP</div></div>
    </div>
    <div class="chart-box mt-12" id="chartRegionalBar"></div>
    <div class="mt-12">
      <div class="kpi-label">多省份历史走势对比（点击下方省份标签叠加或取消对比，同步顶部“时间范围”）：</div>
      <div class="chip-grid" id="regProvToggleBar"></div>
    </div>
    <div class="chart-box mt-12" id="chartRegionalHistory"></div>
    <div class="chart-box chart-sm" id="chartRegionalDisp"></div>
    <div class="table-wrap mt-12">
      <table class="fin-table">
        <thead><tr><th>省份</th><th class="num-col">利差(BP)</th><th class="num-col">较全国差值(BP)</th><th class="num-col">近1周变动(BP)</th><th class="num-col">近1月变动(BP)</th><th class="num-col">2015至今分位(%)</th></tr></thead>
        <tbody>${rows.map((r) => `<tr>
          <td><strong>${esc(r.province)}</strong></td>
          <td class="num-col">${fmtNum(r.spread_bp, 2)}</td>
          <td class="num-col">${fmtNum(r.excess_spread_bp, 2, true)}</td>
          <td class="num-col">${fmtNum(r.chg_5d_bp, 2, true)}</td>
          <td class="num-col">${fmtNum(r.chg_1m_bp, 2, true)}</td>
          <td class="num-col">${fmtNum(r.hist_pct, 1)}</td>
        </tr>`).join("")}</tbody>
      </table>
    </div>
  `;

  const ascRows = [...rows].reverse();
  const med = s.median_spread_bp ?? 0;
  plotLineOrDual("chartRegionalBar", [
    { y: ascRows.map((r) => r.province), x: ascRows.map((r) => r.spread_bp), name: "区域利差(BP)", type: "bar", orientation: "h", marker: { color: ascRows.map((r) => (r.spread_bp >= med ? "#d97706" : "#1d4ed8")) } },
  ], { title: `${data.latest_date} · ${activeLabel} 各省排序 (BP)`, height: Math.max(420, ascRows.length * 22 + 120), margin: { l: 75, r: 30, t: 48, b: 60 } });

  const availCols = Object.keys(hist.series || {});
  const allChoiceNames = ["全国", ...rows.map((r) => r.province)].filter((p, i, arr) => availCols.includes(p) && arr.indexOf(p) === i);
  const toggleBar = document.getElementById("regProvToggleBar");
  if (toggleBar) {
    toggleBar.innerHTML = allChoiceNames.map((p) => `<span class="prov-chip clickable ${STATE.rgProvinces.includes(p) ? "active" : ""}" data-prov="${esc(p)}">${esc(p)}</span>`).join("");
    toggleBar.querySelectorAll(".prov-chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        const p = chip.dataset.prov;
        STATE.rgProvinces = STATE.rgProvinces.includes(p) ? STATE.rgProvinces.filter((x) => x !== p) : [...STATE.rgProvinces, p];
        renderRegionalHistoryChart(hist, activeLabel);
        toggleBar.querySelectorAll(".prov-chip").forEach((c) => c.classList.toggle("active", STATE.rgProvinces.includes(c.dataset.prov)));
      });
    });
  }
  renderRegionalHistoryChart(hist, activeLabel);

  const dispSlice = disp.slice(getTimeframeStartIdx(disp.map((d) => d.date), STATE.timeframe));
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
      line: { color: p === "全国" ? "#0f172a" : palette[idx % palette.length], width: p === "全国" ? 2.4 : 1.8, dash: p === "全国" ? "dash" : "solid" },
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

async function ensureCityData(force = false) {
  if (STATE.city && !force) return STATE.city;
  STATE.city = await apiGet("/api/city_spreads");
  return STATE.city;
}

function renderCitySection() {
  const ct = STATE.city;
  const wrap = document.getElementById("cityBody");
  if (!wrap) return;
  if (!ct || !ct.has_data) {
    wrap.innerHTML = `<p class="card-sub">暂无地级市城投信用利差数据，请点击“立即增量更新”抓取 iFinD 地级市序列。</p>`;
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
      <div class="kpi-card highlight"><div class="kpi-label">筛选覆盖地级市</div><div class="kpi-value num">${filteredRows.length} / ${mObj.cities_covered ?? 0} 市</div><div class="kpi-sub">最新日：${esc(mObj.latest_date || "-")} (${esc(activeMethod)})</div></div>
      <div class="kpi-card"><div class="kpi-label">当前区间中位信用利差</div><div class="kpi-value num">${fmtNum(midSpread, 2)} BP</div><div class="kpi-sub">基准：${esc(benchLabel)} = ${fmtNum(refBenchYield, 4, false, "%")}</div></div>
      <div class="kpi-card"><div class="kpi-label">中位参考估算到期收益率</div><div class="kpi-value num">${fmtNum(midYtm, 2, false, "%")}</div><div class="kpi-sub">≈ 城市信用利差 + ${esc(benchLabel)} 利率</div></div>
      <div class="kpi-card"><div class="kpi-label">利差极值城市（高 / 低）</div><div class="kpi-value num" style="font-size:16px">${topCity ? `${esc(topCity.city)} ${fmtNum(topCity.spread_bp, 1)}` : "-"}</div><div class="kpi-sub">${lowCity ? `最低：${esc(lowCity.city)} ${fmtNum(lowCity.spread_bp, 1)} BP` : "-"}</div></div>
    </div>
    <div class="chart-box mt-12" id="chartCityBar"></div>
    <div class="mt-12">
      <div class="kpi-label">多城市历史走势对比（点击下方城市标签增删曲线）：</div>
      <div class="chip-grid" id="cityToggleBar"></div>
    </div>
    <div class="chart-box mt-12" id="chartCityHistory"></div>
    <div class="table-wrap mt-12" style="max-height:460px;overflow-y:auto;">
      <table class="fin-table">
        <thead><tr><th>省份</th><th>地级市</th><th>最新日期</th><th class="num-col">信用利差(BP)</th><th class="num-col">参考估算YTM(%)</th><th class="num-col">近1周变动(BP)</th><th class="num-col">近1月变动(BP)</th><th class="num-col">2015至今分位(%)</th></tr></thead>
        <tbody>${filteredRows.length === 0
          ? `<tr><td colspan="8" style="text-align:center;color:#64748b;">未找到匹配的地级市</td></tr>`
          : filteredRows.map((r) => `<tr><td>${esc(r.province)}</td><td><strong>${esc(r.city)}</strong></td><td class="num-col">${esc(r.latest_date)}</td><td class="num-col">${fmtNum(r.spread_bp, 2)}</td><td class="num-col"><strong>${fmtNum(r.est_ytm_pct, 2, false, "%")}</strong></td><td class="num-col">${fmtNum(r.chg_5d_bp, 2, true)}</td><td class="num-col">${fmtNum(r.chg_1m_bp, 2, true)}</td><td class="num-col">${fmtNum(r.hist_pct, 1)}</td></tr>`).join("")}</tbody>
      </table>
    </div>
    <p class="footnote">口径说明：地级市序列取自同花顺 iFinD 全国分地市城投信用利差聚合指标；参考估算到期收益率 = 地级市信用利差 / 100 + 同日中债国债（或国开债）对应期限收益率，仅用于跨区域近似比较。</p>
  `;

  const isYtmMode = STATE.ctChartMode === "ytm";
  const barRows = (STATE.ctProvince === "全部" && !kw ? filteredRows.slice(0, 30) : filteredRows).slice().reverse();
  plotLineOrDual("chartCityBar", [
    {
      y: barRows.map((r) => (STATE.ctProvince === "全部" ? `${r.province}·${r.city}` : r.city)),
      x: barRows.map((r) => (isYtmMode ? r.est_ytm_pct : r.spread_bp)),
      name: isYtmMode ? "参考估算YTM(%)" : "信用利差(BP)",
      type: "bar",
      orientation: "h",
      marker: { color: isYtmMode ? "#0d9488" : "#1d4ed8" },
    },
  ], {
    title: `${mObj.latest_date} · ${STATE.ctProvince === "全部" && !kw ? "全国前30高利差地级市" : `${STATE.ctProvince}各地级市`} ${isYtmMode ? `参考估算YTM (${benchLabel})` : `信用利差 (${activeMethod})`}`,
    height: Math.max(340, barRows.length * 22 + 120),
    margin: { l: 120, r: 30, t: 48, b: 60 },
  });

  const histSeries = mObj.history?.series || {};
  const chipPool = filteredRows.filter((r) => Array.isArray(histSeries[r.key])).slice(0, 24);
  STATE.ctSelectedCities.forEach((k) => {
    if (Array.isArray(histSeries[k]) && !chipPool.some((x) => x.key === k)) {
      const found = (mObj.rows || []).find((r) => r.key === k);
      if (found) chipPool.unshift(found);
    }
  });
  const toggleBar = document.getElementById("cityToggleBar");
  if (toggleBar) {
    toggleBar.innerHTML = chipPool.map((r) => `<span class="prov-chip clickable ${STATE.ctSelectedCities.includes(r.key) ? "active" : ""}" data-city="${esc(r.key)}">${esc(r.province)}·${esc(r.city)}</span>`).join("");
    toggleBar.querySelectorAll(".prov-chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        const k = chip.dataset.city;
        STATE.ctSelectedCities = STATE.ctSelectedCities.includes(k) ? STATE.ctSelectedCities.filter((x) => x !== k) : [...STATE.ctSelectedCities, k];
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

  const traces = STATE.ctSelectedCities.filter((k) => Array.isArray(series[k])).map((k, idx) => {
    const rawArr = series[k].slice(startIdx);
    const yArr = isYtmMode
      ? rawArr.map((v, i) => (v !== null && v !== undefined && benchArr[i] !== null && benchArr[i] !== undefined ? Number((v / 100.0 + benchArr[i]).toFixed(4)) : null))
      : rawArr;
    return { x: dSlice, y: yArr, name: k.replace("|", "·"), type: "scatter", mode: "lines", line: { color: palette[idx % palette.length], width: 1.9 } };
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
  try {
    if (STATE.page === "overview") await loadOverview();
    else if (STATE.page === "structure") await loadStructure();
    else if (STATE.page === "scenario") await runScenario();
    else if (STATE.page === "events") await loadEvents();
    else if (STATE.page === "quality") await loadQuality();
    else if (STATE.page === "backtest" || STATE.page === "macro" || STATE.page === "regional") {
      await ensureV2Data();
      if (STATE.page === "backtest") renderBacktest();
      else if (STATE.page === "macro") renderMacro();
      else if (STATE.page === "regional") {
        renderRegional();
        await ensureCityData();
        renderCitySection();
      }
    }
    setTimeout(resizeVisiblePlots, 60);
  } catch (err) {
    showToast(`数据加载失败：${err.message}`, "error", 6000);
  }
}

function switchPage(pageName) {
  STATE.page = pageName;
  document.querySelectorAll(".nav-item").forEach((b) => {
    b.classList.toggle("active", b.dataset.page === pageName);
  });
  document.querySelectorAll(".page-panel").forEach((p) => {
    p.classList.toggle("active", p.id === `page-${pageName}`);
  });
  refreshActivePage();
}

function applyScenarioPreset() {
  if (!STATE.boot) return;
  const r = document.getElementById("scPresetRating").value;
  const t = document.getElementById("scPresetTenor").value;
  const ytm = STATE.boot.ytm_presets?.[r]?.[t];
  const dur = STATE.boot.default_durations?.[t];
  const rd = STATE.boot.rolldown_presets?.[r]?.[t];
  if (ytm !== undefined) document.getElementById("scYtm").value = Number(ytm).toFixed(4);
  if (dur !== undefined) document.getElementById("scDuration").value = Number(dur).toFixed(2);
  if (STATE.boot.latest_r007 !== undefined) {
    document.getElementById("scFundingRate").value = Number(STATE.boot.latest_r007).toFixed(4);
  }
  if (rd && document.getElementById("scRolldown") && document.getElementById("scConvexity")) {
    document.getElementById("scRolldown").value = Number(rd.rolldown_annual_bp ?? 0).toFixed(1);
    document.getElementById("scConvexity").value = Number(rd.convexity ?? 10.31).toFixed(2);
  }
}

async function triggerIncrementalUpdate() {
  const btn = document.getElementById("btnUpdate");
  btn.disabled = true;
  btn.textContent = "更新中...";
  showToast("正在后台执行分曲线增量更新与指标重算，期间可继续浏览页面...", "info", 0);
  try {
    await apiPost("/api/update", { mode: "incremental", source: "auto" });
    const timer = setInterval(async () => {
      try {
        const st = await apiGet("/api/update/status");
        if (st.state === "running") return;
        clearInterval(timer);
        btn.disabled = false;
        btn.textContent = "立即增量更新";
        if (st.state === "done") {
          STATE.v2 = null;
          STATE.city = null;
          showToast(`更新完成！最新交易日：${st.latest_trade_date || "-"}（耗时 ${st.elapsed_sec}s）`, "success", 5000);
          await initBootstrap(false);
          await refreshActivePage();
        } else {
          showToast(`更新失败：${st.error || "未知错误"}`, "error", 7000);
        }
      } catch (pollErr) {
        clearInterval(timer);
        btn.disabled = false;
        btn.textContent = "立即增量更新";
        showToast(`查询更新状态失败：${pollErr.message}`, "error", 6000);
      }
    }, 1500);
  } catch (err) {
    btn.disabled = false;
    btn.textContent = "立即增量更新";
    showToast(`启动更新失败：${err.message}`, "error", 6000);
  }
}

async function initBootstrap(bindListeners = true) {
  const boot = await apiGet("/api/bootstrap");
  STATE.boot = boot;

  document.getElementById("sideLatestDate").textContent = boot.latest_trade_date || "-";
  document.getElementById("sideDateRange").textContent =
    boot.earliest_trade_date && boot.latest_trade_date
      ? `${boot.earliest_trade_date.slice(0, 7)} ~ ${boot.latest_trade_date.slice(0, 7)}`
      : "-";
  document.getElementById("sideSources").textContent = (boot.active_sources || []).join(", ") || "-";
  const xc = boot.ifind_cross_check || {};
  document.getElementById("sideCrossCheck").textContent =
    xc.status === "ok" ? `通过 (${xc.max_diff_bp} BP)` : (xc.status || "-");

  if (!bindListeners) return;

  // Populate dropdowns
  const tfSel = document.getElementById("ctrlTimeframe");
  tfSel.innerHTML = boot.timeframes.map((t) => `<option value="${esc(t)}">${esc(t)}</option>`).join("");
  tfSel.value = STATE.timeframe;

  const pwSel = document.getElementById("ctrlPctWindow");
  pwSel.innerHTML = boot.pct_windows
    .map((p) => `<option value="${esc(p.value)}">${esc(p.label)}</option>`)
    .join("");
  pwSel.value = STATE.pctWindow;

  const ratings = boot.target_ratings || ["AAA", "AA+", "AA", "AA(2)", "AA-"];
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
    const evs = boot.historical_events || [];
    evSingleSel.innerHTML = evs.map((e) => `<option value="${esc(e.id)}">${esc(e.name)} (${esc(e.date)})</option>`).join("");
    if (evs.some((e) => e.id === STATE.evSingleEvent)) evSingleSel.value = STATE.evSingleEvent;
    else if (evs.length > 0) {
      STATE.evSingleEvent = evs[evs.length - 1].id;
      evSingleSel.value = STATE.evSingleEvent;
    }
  }
  updateExportLink();

  // Navigation events
  document.querySelectorAll("#navList .nav-item").forEach((btn) => {
    btn.addEventListener("click", () => switchPage(btn.dataset.page));
  });

  // Topbar events
  tfSel.addEventListener("change", () => {
    STATE.timeframe = tfSel.value;
    updateExportLink();
    refreshActivePage();
  });
  pwSel.addEventListener("change", () => {
    STATE.pctWindow = pwSel.value;
    updateExportLink();
    if (STATE.page === "overview") refreshActivePage();
  });
  document.querySelectorAll("#ctrlBenchmark .seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#ctrlBenchmark .seg-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      STATE.benchmark = btn.dataset.val;
      updateExportLink();
      refreshActivePage();
    });
  });
  document.querySelectorAll("#ctrlTenor .seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#ctrlTenor .seg-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      STATE.tenor = btn.dataset.val;
      updateExportLink();
      refreshActivePage();
    });
  });
  document.getElementById("ctrlExtraTenors").addEventListener("change", (e) => {
    STATE.extraTenors = e.target.checked;
    if (STATE.page === "overview") refreshActivePage();
  });

  document.getElementById("btnUpdate").addEventListener("click", triggerIncrementalUpdate);

  // Page 01 controls
  document.getElementById("ovHighlightRating").addEventListener("change", (e) => {
    STATE.highlightRating = e.target.value;
    updateExportLink();
    loadOverview();
  });
  document.getElementById("ovShowEvents").addEventListener("change", (e) => {
    STATE.showEvents = e.target.checked;
    loadOverview();
  });

  // Page 02 controls
  document.getElementById("stCtsRating").addEventListener("change", (e) => {
    STATE.ctsRating = e.target.value;
    loadStructure();
  });
  document.getElementById("stCtsPair").addEventListener("change", (e) => {
    STATE.ctsPair = e.target.value;
    loadStructure();
  });
  document.getElementById("stRsPair").addEventListener("change", (e) => {
    STATE.rsPair = e.target.value;
    loadStructure();
  });

  // Page 03 controls
  document.getElementById("btnLoadPreset").addEventListener("click", () => {
    applyScenarioPreset();
    runScenario();
  });
  document.querySelectorAll("#scHorizon .seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("#scHorizon .seg-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      STATE.scHorizon = Number(btn.dataset.val);
      runScenario();
    });
  });

  let scTimer = null;
  const scheduleScenario = () => {
    const bVal = Number(document.getElementById("scBenchShift").value);
    const sVal = Number(document.getElementById("scSpreadShift").value);
    const lVal = Number(document.getElementById("scLeverage").value);
    document.getElementById("scBenchVal").textContent = `${bVal > 0 ? "+" : ""}${bVal} BP`;
    document.getElementById("scSpreadVal").textContent = `${sVal > 0 ? "+" : ""}${sVal} BP`;
    document.getElementById("scLevVal").textContent = `${lVal.toFixed(1)}x`;
    clearTimeout(scTimer);
    scTimer = setTimeout(runScenario, 80);
  };
  ["scYtm", "scDuration", "scBenchShift", "scSpreadShift", "scLeverage", "scFundingRate", "scUseLeveredMatrix", "scEnableSecondOrder", "scRolldown", "scConvexity", "scTradeCost", "scCreditLoss"].forEach(
    (id) => {
      const el = document.getElementById(id);
      if (!el) return;
      el.addEventListener("input", scheduleScenario);
      el.addEventListener("change", scheduleScenario);
    }
  );

  // Page 04 controls
  document.getElementById("evMetricType").addEventListener("change", () => {
    syncEventSelectors();
    loadEvents();
  });
  document.getElementById("evRating").addEventListener("change", (e) => {
    STATE.evRating = e.target.value;
    loadEvents();
  });
  document.getElementById("evTenor").addEventListener("change", (e) => {
    STATE.evTenor = e.target.value;
    loadEvents();
  });
  ["evSingleEvent", "evCrossTenor"].forEach((id) => {
    const el = document.getElementById(id);
    if (el) {
      el.addEventListener("change", (e) => {
        STATE[id] = e.target.value;
        loadEvents();
      });
    }
  });

  ["btPair", "btRating", "btHorizon"].forEach((id) => {
    const el = document.getElementById(id);
    if (el) {
      el.addEventListener("change", (e) => {
        STATE[id] = e.target.value;
        ensureV2Data().then(renderBacktest);
      });
    }
  });
  ["mcIndicator", "mcRating"].forEach((id) => {
    const el = document.getElementById(id);
    if (el) {
      el.addEventListener("change", (e) => {
        STATE[id] = e.target.value;
        ensureV2Data().then(renderMacro);
      });
    }
  });
  const rgComboEl = document.getElementById("rgCombo");
  if (rgComboEl) {
    rgComboEl.addEventListener("change", (e) => {
      STATE.rgCombo = e.target.value;
      ensureV2Data().then(renderRegional);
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
}

document.addEventListener("DOMContentLoaded", async () => {
  try {
    await initBootstrap(true);
    await refreshActivePage();
  } catch (err) {
    showToast(`初始化失败：${err.message}`, "error", 0);
  }
});
