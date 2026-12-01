"""Unit tests for the Starlette Web API backend and strict JSON serialization."""

from __future__ import annotations

import json
import socket
import threading
import time

import pytest
import requests
import uvicorn

from server import create_app


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="module")
def base_url() -> str:
    port = _find_free_port()
    app = create_app()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    url = f"http://127.0.0.1:{port}"
    for _ in range(40):
        try:
            r = requests.get(f"{url}/api/health", timeout=1)
            if r.status_code == 200:
                break
        except Exception:
            time.sleep(0.1)
    else:
        raise RuntimeError("Test uvicorn server failed to start")

    yield url
    server.should_exit = True
    thread.join(timeout=3)


def _assert_strict_json(response: requests.Response) -> dict:
    assert response.status_code == 200
    text = response.text
    assert ": NaN" not in text and ": Infinity" not in text
    return json.loads(text)


def test_health_and_assets(base_url: str) -> None:
    health = _assert_strict_json(requests.get(f"{base_url}/api/health", timeout=5))
    assert health["status"] == "ok"

    idx = requests.get(f"{base_url}/", timeout=5)
    assert idx.status_code == 200
    assert "中国城投债" in idx.text

    pjs = requests.get(f"{base_url}/assets/plotly.min.js", timeout=10)
    assert pjs.status_code == 200
    assert len(pjs.content) > 1000000


def test_bootstrap_overview_structure_events_quality(base_url: str) -> None:
    boot = _assert_strict_json(requests.get(f"{base_url}/api/bootstrap", timeout=10))
    assert "AA(2)" in boot["target_ratings"]
    assert len(boot["historical_events"]) == 8
    assert boot.get("calc_version")

    ov = _assert_strict_json(
        requests.get(f"{base_url}/api/overview?benchmark=CDB&tenor=3Y&timeframe=近3年&pct_window=3", timeout=15)
    )
    assert "thermometer" in ov and len(ov["thermometer"]["rows"]) >= 5
    assert "credit_fig" in ov and len(ov["credit_fig"]["data"]) >= 5

    st = _assert_strict_json(
        requests.get(f"{base_url}/api/structure?benchmark=CDB&tenor=3Y&timeframe=近3年", timeout=15)
    )
    for fig_key in ("cts_fig", "term_fig", "rating_fig", "adjacent_fig", "funding_fig"):
        assert fig_key in st and len(st[fig_key]["data"]) >= 1

    ev = _assert_strict_json(
        requests.get(f"{base_url}/api/events?metric_type=credit_spread&benchmark=CDB&rating=AA(2)&tenor=3Y", timeout=15)
    )
    assert len(ev["summary"]["rows"]) == 8
    assert len(ev["trajectory_fig"]["data"]) == 8
    assert ev["cross_rating"]["has_data"] is True

    ql = _assert_strict_json(requests.get(f"{base_url}/api/quality", timeout=10))
    assert len(ql["curve_quality_report"]) == 9

    v2 = _assert_strict_json(requests.get(f"{base_url}/api/v2_backtest", timeout=15))
    assert "wealth_nav" in v2 and "macro" in v2 and "regional" in v2

    ct = _assert_strict_json(requests.get(f"{base_url}/api/city_spreads", timeout=15))
    assert "by_method" in ct


def test_scenario_endpoint_exact_math(base_url: str) -> None:
    resp = requests.post(
        f"{base_url}/api/scenario",
        json={
            "ytm_pct": 2.40,
            "mod_duration": 2.8,
            "horizon_months": 12.0,
            "bench_shift_bp": 0.0,
            "spread_shift_bp": 30.0,
            "leverage_ratio": 1.0,
            "funding_rate_pct": 1.45,
            "use_levered_matrix": False,
        },
        timeout=10,
    )
    data = _assert_strict_json(resp)
    res = data["result"]
    assert res["unlevered_total_return_pct"] == pytest.approx(1.56)
    assert res["breakeven_spread_bp"] == pytest.approx(85.71, abs=0.02)
    assert len(data["heatmap_fig"]["data"]) == 1
