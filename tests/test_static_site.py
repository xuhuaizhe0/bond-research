"""Tests for GitHub Pages static site bundle generation and safety invariants."""

from __future__ import annotations

import json
from pathlib import Path
import re

from build_static_site import DOCS_DIR, build_static_site


def test_static_site_outputs_and_relative_paths() -> None:
    outputs = build_static_site()
    assert outputs["bootstrap"].exists()
    assert outputs["series"].exists()
    assert outputs["v2_backtest"].exists()
    assert outputs["city_spreads"].exists()
    assert outputs["plotly_js"].exists()
    assert (DOCS_DIR / ".nojekyll").exists()
    assert (DOCS_DIR / "index.html").exists()
    assert (DOCS_DIR / "styles.css").exists()
    assert (DOCS_DIR / "app.js").exists()

    # 1. Strict JSON with no NaN/Inf
    boot_text = outputs["bootstrap"].read_text(encoding="utf-8")
    series_text = outputs["series"].read_text(encoding="utf-8")
    v2_text = outputs["v2_backtest"].read_text(encoding="utf-8")
    city_text = outputs["city_spreads"].read_text(encoding="utf-8")
    for label, txt in (("bootstrap.json", boot_text), ("series.json", series_text), ("v2_backtest.json", v2_text), ("city_spreads.json", city_text)):
        assert ":NaN" not in txt and ":Infinity" not in txt, f"Invalid JSON token in {label}"
        assert "IFINDACCOUNT" not in txt and "serifund" not in txt, f"Credential leak in {label}"

    boot = json.loads(boot_text)
    series = json.loads(series_text)
    v2 = json.loads(v2_text)
    city = json.loads(city_text)
    assert len(boot["thermometer_rows"]["CDB"]) >= 15
    assert len(boot["curve_quality_report"]) == 9
    assert len(boot["historical_events"]) == 8
    assert boot.get("calc_version")
    assert len(series["dates"]) > 2500
    assert "AA(2)" in series["credit_spread"]["CDB"]["3Y"]
    assert "rating_accel" in series
    assert len(series["credit_spread"]["CDB"]["3Y"]["AA(2)"]) == len(series["dates"])
    assert "wealth_nav" in v2 and "macro" in v2 and "regional" in v2
    assert "by_method" in city

    # 2. Verify relative paths only in docs/index.html & docs/app.js (GitHub Pages subpath safe)
    html_text = (DOCS_DIR / "index.html").read_text(encoding="utf-8")
    js_text = (DOCS_DIR / "app.js").read_text(encoding="utf-8")
    assert not re.search(r"""["']/(?:static|assets|api|data)/""", html_text)
    assert not re.search(r"""["']/(?:static|assets|api|data)/""", js_text)
    assert "./data/bootstrap.json" in js_text
    assert "./data/series.json" in js_text
    assert "./data/v2_backtest.json" in js_text
    assert "./data/city_spreads.json" in js_text
    for nav_num in ("01", "02", "03", "04", "05", "06", "07", "08"):
        assert f'class="nav-num">{nav_num}</span>' in html_text
