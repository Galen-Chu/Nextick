"""當日官方收盤（§4.4，盤後）：兩個市場都用「指定日期」的官方網站查詢，一次拿全市場。

不用 OpenAPI 的 STOCK_DAY_ALL／tpex_mainboard_quotes：那是「最近出版的交易日」，2026-12-28
14:42 實測仍是 12/24 的內容（§10 地雷 14）。以下兩個端點同日 14:53 實測已有當日資料：

上市：/rwd/zh/afterTrading/MI_INDEX?date=YYYYMMDD&type=ALLBUT0999&response=json
  → {stat:"OK", tables:[…, {title:"115年12月28日 每日收盤行情(…)", fields, data}]}；
  無資料時 stat 為「很抱歉，沒有符合條件的資料!」且沒有 tables。
上櫃：/www/zh-tw/afterTrading/dailyQuotes?date=YYYY/MM/DD&type=EW&response=json
  → {stat:"ok", tables:[{title:"上櫃股票行情", date:"115/12/28", fields, data}, …]}；
  無資料時 data 為空。約 2 MB、偶有逾時或 525，因此重試。

量都是**股數**，與日 K 同單位。尚未出版或休市 → {}；傳輸／格式失敗 → HttpError。
"""
from __future__ import annotations

import re
import time

from nextick.adapters.base import HttpError, http_get_json, to_float
from nextick.adapters.history_quotes import roc_date_to_ymd

TWSE_MI_INDEX = "https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX"
TPEX_DAILY = "https://www.tpex.org.tw/www/zh-tw/afterTrading/dailyQuotes"
TIMEOUT = 60
RETRIES = 2
RETRY_WAIT = 20.0

TWSE_FIELDS = {"code": "證券代號", "name": "證券名稱", "open": "開盤價", "high": "最高價",
               "low": "最低價", "close": "收盤價", "volume": "成交股數"}
TPEX_FIELDS = {"code": "代號", "name": "名稱", "open": "開盤", "high": "最高",
               "low": "最低", "close": "收盤", "volume": "成交股數"}


def _get(url: str, fetch, sleeper):
    """失敗隔 20 秒重試 ≤2 次；403/429 代表被拒，立即停止。"""
    for attempt in range(RETRIES + 1):
        try:
            return fetch(url)[0]
        except HttpError as e:
            if attempt == RETRIES or e.status in (403, 429):
                raise
            sleeper(RETRY_WAIT)


def _rows(table: dict, names: dict[str, str], date: str | None) -> dict[str, dict]:
    """依欄名（不依位置）取值；欄位改名時明確失敗，不可默默存成空值。"""
    fields = table.get("fields") or []
    missing = [n for n in names.values() if n not in fields]
    if missing:
        raise HttpError(0, f"收盤表缺少欄位：{'、'.join(missing)}")
    idx = {k: fields.index(n) for k, n in names.items()}
    out: dict[str, dict] = {}
    for r in table.get("data") or []:
        if len(r) < len(fields):
            continue
        code = str(r[idx["code"]]).strip()
        out[code] = {"date": date, "name": str(r[idx["name"]]).strip(),
                     **{k: to_float(r[idx[k]]) for k in ("open", "high", "low", "close", "volume")}}
    return out


def _tables(payload) -> list[dict]:
    if not isinstance(payload, dict):
        raise HttpError(0, "回應不是預期的格式")
    return [t for t in payload.get("tables") or [] if t]


def fetch_twse(date: str, fetch=None, sleeper=time.sleep) -> dict[str, dict]:
    """全上市 {代號: {date, name, open, high, low, close, volume}}；date=YYYYMMDD。"""
    fetch = fetch or (lambda url: http_get_json(url, timeout=TIMEOUT))
    payload = _get(f"{TWSE_MI_INDEX}?date={date}&type=ALLBUT0999&response=json", fetch, sleeper)
    for t in _tables(payload):
        title = str(t.get("title") or "")
        if "每日收盤行情" in title and t.get("data"):
            m = re.match(r"(\d+)年(\d+)月(\d+)日", title)   # 資料自己的日期，不是查詢的日期
            return _rows(t, TWSE_FIELDS, roc_date_to_ymd("/".join(m.groups())) if m else None)
    return {}


def fetch_tpex(date: str, fetch=None, sleeper=time.sleep) -> dict[str, dict]:
    """全上櫃，欄位同 fetch_twse。"""
    fetch = fetch or (lambda url: http_get_json(url, timeout=TIMEOUT))
    payload = _get(f"{TPEX_DAILY}?date={date[:4]}/{date[4:6]}/{date[6:]}&type=EW&response=json",
                   fetch, sleeper)
    for t in _tables(payload):
        if t.get("title") == "上櫃股票行情" and t.get("data"):
            return _rows(t, TPEX_FIELDS, roc_date_to_ymd(t.get("date")))
    return {}
