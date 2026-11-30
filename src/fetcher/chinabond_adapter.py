"""ChinaBond official curve directory & annual yield curve adapter."""

from __future__ import annotations

from datetime import datetime
import io
import json
from pathlib import Path
import random
import time
from typing import Any, Iterable, Sequence
import warnings

import pandas as pd
import requests

from .base import (
    BaseYieldAdapter,
    empty_yield_frame,
    normalize_curve_name,
    standardize_yield_frame,
)

CHINABOND_TREE_URL = "https://yield.chinabond.com.cn/cbweb-mn/yc/queryTree?locale=cn_ZH"
CHINABOND_YEAR_URL = "https://yield.chinabond.com.cn/cbweb-mn/yc/downYearBzqx"


class ChinaBondAdapter(BaseYieldAdapter):
    """Fetch ChinaBond standard-tenor yield curves with annual Parquet caching."""

    name = "chinabond"

    def __init__(
        self,
        config: dict[str, Any],
        raw_cache_dir: Path,
        *,
        session: requests.Session | None = None,
    ) -> None:
        self.config = config
        self.raw_cache_dir = Path(raw_cache_dir)
        self.raw_cache_dir.mkdir(parents=True, exist_ok=True)
        self.catalog_file = self.raw_cache_dir / "curve_catalog.json"

        net_cfg = config.get("network", {})
        delay = net_cfg.get("request_delay_range", [0.8, 1.8])
        self.delay_min = float(delay[0])
        self.delay_max = float(delay[1])
        self.max_retries = int(net_cfg.get("max_retries", 3))
        self.backoff_base = float(net_cfg.get("backoff_base", 1.5))
        self.timeout = int(net_cfg.get("timeout", 20))

        self.session = session or requests.Session()
        self.session.headers.setdefault(
            "User-Agent",
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        )
        self.session.headers.setdefault(
            "Referer",
            "https://yield.chinabond.com.cn/cbweb-mn/yield_main?locale=cn_ZH",
        )

    def _sleep_polite(self) -> None:
        if self.delay_max > 0:
            time.sleep(random.uniform(self.delay_min, self.delay_max))

    def _request_with_retry(self, method: str, url: str, **kwargs: Any) -> requests.Response:
        last_err: Exception | None = None
        for attempt in range(self.max_retries):
            try:
                resp = self.session.request(method, url, timeout=self.timeout, **kwargs)
                resp.raise_for_status()
                return resp
            except Exception as exc:
                last_err = exc
                if attempt + 1 < self.max_retries:
                    time.sleep(self.backoff_base ** attempt)
        raise RuntimeError(f"ChinaBond request failed for {url}: {last_err}") from last_err

    def discover_curve_ids(self, *, refresh: bool = True) -> dict[str, str]:
        """Resolve curve_key -> ChinaBond ycDefId dynamically from queryTree."""
        curves_cfg = self.config.get("curves", {})
        target_by_norm_name: dict[str, str] = {}
        fallback_ids: dict[str, str] = {}

        for curve_key, meta in curves_cfg.items():
            cb_name = normalize_curve_name(meta.get("chinabond_name", ""))
            if cb_name:
                target_by_norm_name[cb_name] = curve_key
            if meta.get("chinabond_id"):
                fallback_ids[curve_key] = str(meta["chinabond_id"]).strip()

        discovered: dict[str, str] = {}
        if refresh:
            try:
                resp = self._request_with_retry("POST", CHINABOND_TREE_URL)
                nodes = resp.json()
                catalog_rows: list[dict[str, Any]] = []
                for node in nodes:
                    if node.get("isParent"):
                        continue
                    norm_name = normalize_curve_name(node.get("name", ""))
                    cid = str(node.get("id", "")).strip()
                    if norm_name and cid:
                        catalog_rows.append({"id": cid, "name": norm_name})
                    if norm_name in target_by_norm_name and cid:
                        discovered[target_by_norm_name[norm_name]] = cid
                if catalog_rows:
                    self.catalog_file.write_text(
                        json.dumps(
                            {
                                "updated_at": datetime.now().isoformat(timespec="seconds"),
                                "curves": catalog_rows,
                                "resolved": discovered,
                            },
                            ensure_ascii=False,
                            indent=2,
                        ),
                        encoding="utf-8",
                    )
            except Exception:
                discovered = {}

        if not discovered and self.catalog_file.exists():
            try:
                cached = json.loads(self.catalog_file.read_text(encoding="utf-8"))
                for row in cached.get("curves", []):
                    norm_name = normalize_curve_name(row.get("name", ""))
                    if norm_name in target_by_norm_name:
                        discovered[target_by_norm_name[norm_name]] = str(row["id"])
            except Exception:
                pass

        for curve_key, fallback_id in fallback_ids.items():
            discovered.setdefault(curve_key, fallback_id)
        return discovered

    def _parse_year_excel(
        self,
        payload: bytes,
        curve_key: str,
        allowed_tenors: Iterable[str] | None,
    ) -> pd.DataFrame:
        if len(payload) < 500:
            return empty_yield_frame()
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", category=UserWarning, module="openpyxl")
            raw = pd.read_excel(io.BytesIO(payload))
        if raw.empty or raw.shape[1] < 4:
            return empty_yield_frame()

        date_col = "日期" if "日期" in raw.columns else raw.columns[0]
        tenor_col = "标准期限说明" if "标准期限说明" in raw.columns else raw.columns[1]
        yield_col = "收益率(%)" if "收益率(%)" in raw.columns else raw.columns[3]

        frame = pd.DataFrame({
            "date": raw[date_col],
            "curve_key": curve_key,
            "tenor": raw[tenor_col],
            "yield_pct": raw[yield_col],
            "source": self.name,
        })
        return standardize_yield_frame(frame, allowed_tenors=allowed_tenors)

    def _fetch_curve_year(
        self,
        curve_key: str,
        curve_id: str,
        year: int,
        allowed_tenors: Iterable[str] | None,
        *,
        force_refresh: bool = False,
    ) -> pd.DataFrame:
        cache_path = self.raw_cache_dir / f"{curve_key}_{year}.parquet"
        current_year = datetime.now().year
        use_cache = (not force_refresh) and (year < current_year) and cache_path.exists()
        if use_cache:
            try:
                cached = pd.read_parquet(cache_path)
                if not cached.empty:
                    return standardize_yield_frame(cached, allowed_tenors=allowed_tenors)
            except Exception:
                pass

        self._sleep_polite()
        params = {
            "year": str(year),
            "wrjxCBFlag": "0",
            "zblx": "txy",
            "ycDefId": curve_id,
            "locale": "cn_ZH",
        }
        resp = self._request_with_retry("GET", CHINABOND_YEAR_URL, params=params)
        parsed_full = self._parse_year_excel(resp.content, curve_key, allowed_tenors=None)
        if not parsed_full.empty:
            parsed_full.to_parquet(cache_path, index=False)
        return standardize_yield_frame(parsed_full, allowed_tenors=allowed_tenors)

    def fetch(
        self,
        curve_keys: Sequence[str],
        start_date: str,
        end_date: str,
        allowed_tenors: Iterable[str] | None = None,
        *,
        force_refresh: bool = False,
    ) -> pd.DataFrame:
        start_dt = pd.to_datetime(start_date).strftime("%Y-%m-%d")
        end_dt = pd.to_datetime(end_date).strftime("%Y-%m-%d")
        start_year = int(start_dt[:4])
        end_year = int(end_dt[:4])

        curve_id_map = self.discover_curve_ids(refresh=True)
        frames: list[pd.DataFrame] = []

        for curve_key in curve_keys:
            curve_id = curve_id_map.get(curve_key)
            if not curve_id:
                continue
            for year in range(start_year, end_year + 1):
                try:
                    year_df = self._fetch_curve_year(
                        curve_key,
                        curve_id,
                        year,
                        allowed_tenors=allowed_tenors,
                        force_refresh=force_refresh,
                    )
                except Exception:
                    cache_path = self.raw_cache_dir / f"{curve_key}_{year}.parquet"
                    if cache_path.exists():
                        year_df = standardize_yield_frame(
                            pd.read_parquet(cache_path),
                            allowed_tenors=allowed_tenors,
                        )
                    else:
                        year_df = empty_yield_frame()
                if not year_df.empty:
                    mask = (year_df["date"] >= start_dt) & (year_df["date"] <= end_dt)
                    if mask.any():
                        frames.append(year_df.loc[mask])

        if not frames:
            return empty_yield_frame()
        return standardize_yield_frame(pd.concat(frames, ignore_index=True), allowed_tenors=allowed_tenors)
