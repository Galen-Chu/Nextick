from __future__ import annotations

import json
from pathlib import Path

import pytest

from nextick.settings import Settings

REPO_ROOT = Path(__file__).resolve().parents[1]
WATCHLIST_PATH = REPO_ROOT / "config" / "watchlist.json"


@pytest.fixture()
def watchlist() -> dict:
    return json.loads(WATCHLIST_PATH.read_text(encoding="utf-8"))


@pytest.fixture()
def settings(tmp_path) -> Settings:
    return Settings(
        storage_mode="local", data_dir=tmp_path / "data",
        watchlist_path=WATCHLIST_PATH, gcp_project="",
        auth_mode="none", allowed_emails=(), google_client_id="",
        mis_batch=40, mis_pause=1.0, mis_timeout=30, mis_retries=1, mis_budget=110, gcs_bucket="",
        gemini_key="", gemini_model="gemini-2.5-flash",
        drive_folder_id="", drive_impersonate="",
        backfill_months=12, backfill_pause=1.0)


@pytest.fixture()
def market_map(watchlist) -> dict[str, str]:
    """上市/上櫃分布比照關卡 1 實測（reference/probe_gate1.py MockFetcher.OTC）。"""
    otc = {"3081", "3363", "3163", "4979", "6690", "7765", "8033", "2233", "4576", "3131",
           "6187", "3583", "6446", "6919", "4743", "4174", "6589", "4726", "5904",
           "3374", "6147", "3718", "7402", "7642", "4123", "1795", "6472", "6712", "4142",
           "6669", "3661", "5269", "3443", "4977",
           # 2026-12-28 新增（櫃買中心名冊）
           "3491", "6263", "3558", "7714", "8272", "6245", "4561"}
    return {c: ("otc" if c in otc else "tse") for c in watchlist["unique_codes"]}
