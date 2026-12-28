"""Adapter 基礎例外與共用抓取（NFR-07：資料源以 Adapter 介面抽象，換源不動其他模組）。"""
from __future__ import annotations

import datetime as dt
import json
import time
import urllib.request

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537"


class AdapterError(Exception):
    """資料源存取失敗。"""

    def __init__(self, status: int, msg: str):
        super().__init__(f"{status} {msg}")
        self.status = status


class HttpError(AdapterError):
    """底層 HTTP 錯誤（沿用 reference/probe_gate1.py 的 HttpError 語意）。"""


class MisBlocked(AdapterError):
    """證交所 MIS 回 403/429：本輪立即停止，保留上一筆快照（§5.4）。

    不得換 IP 或 User-Agent 規避（CLAUDE.md 規則 5），也不重試。
    """
    def __init__(self, status: int, msg: str = "MIS 回 403/429，本輪停止"):
        super().__init__(status, msg)


def http_get_json(url: str, timeout: int = 30, headers: dict | None = None):
    """GET → (json, 耗時秒)。給盤後 OpenAPI 等「拿一次就走」的來源用；
    失敗一律 HttpError（含逾時、非 JSON）。headers 可疊 Bearer 等（FR-11 Drive）。"""
    hdrs = {"User-Agent": UA, "Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs)
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read()
    except urllib.error.HTTPError as e:
        raise HttpError(e.code, str(e.reason)) from e
    except Exception as e:  # timeout, DNS, TLS
        raise HttpError(0, f"{type(e).__name__}: {e}") from e
    try:
        return json.loads(body.decode("utf-8", errors="replace")), time.monotonic() - t0
    except json.JSONDecodeError as e:
        raise HttpError(0, f"non-JSON response ({body[:60]!r})") from e


def http_post_json(url: str, payload: dict, timeout: int = 30) -> dict:
    """POST JSON → dict（FR-12 Gemini 等）。失敗一律 HttpError。"""
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"User-Agent": UA, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read()
    except urllib.error.HTTPError as e:
        raise HttpError(e.code, str(e.reason)) from e
    except Exception as e:
        raise HttpError(0, f"{type(e).__name__}: {e}") from e
    try:
        return json.loads(body.decode("utf-8", errors="replace"))
    except json.JSONDecodeError as e:
        raise HttpError(0, f"non-JSON response ({body[:60]!r})") from e


def roc_compact_to_ymd(v) -> str | None:
    """'1151224' → '20261224'（OpenAPI 每列的民國日期）；缺值或不合法回 None。"""
    s = str(v or "").strip()
    try:
        return dt.date(int(s[:-4]) + 1911, int(s[-4:-2]), int(s[-2:])).strftime("%Y%m%d")
    except ValueError:
        return None


def to_float(v):
    """OpenAPI 數字欄位 tolerant 解析：字串／千分位／'--'／None → float | None。"""
    if v is None:
        return None
    s = str(v).strip().replace(",", "")
    if not s or s in ("--", "-", "X", "NaN"):
        return None
    try:
        return float(s)
    except ValueError:
        return None
