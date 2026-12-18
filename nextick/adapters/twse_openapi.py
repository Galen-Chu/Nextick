"""證交所 OpenAPI（§4.4，盤後）：上市每日收盤 STOCK_DAY_ALL（關卡 1 實測 1,396 筆）。

上市欄位：Code／Name／ClosingPrice／OpeningPrice／HighestPrice／LowestPrice／
TradeVolume／Dir／Change…（字串值，缺值 "--"）。端點列無日期欄位——內容即「最近一個交易日」。
"""
from __future__ import annotations

from nextick.adapters.base import http_get_json, to_float

STOCK_DAY_ALL = "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL"
CODE_FIELD = "Code"


def fetch_daily(fetch=http_get_json, url: str = STOCK_DAY_ALL) -> dict[str, dict]:
    """回傳 {代號: {name, open, high, low, close, volume}}（全上市）。
    沒有收盤價的列（"--"）仍保留代號（供核對），價格欄為 None。"""
    data, _ = fetch(url)
    rows = data if isinstance(data, list) else []
    out: dict[str, dict] = {}
    for r in rows:
        if not isinstance(r, dict):
            continue
        code = str(r.get(CODE_FIELD) or "").strip()
        if not code:
            continue
        out[code] = {
            "name": r.get("Name"),
            "open": to_float(r.get("OpeningPrice")),
            "high": to_float(r.get("HighestPrice")),
            "low": to_float(r.get("LowestPrice")),
            "close": to_float(r.get("ClosingPrice")),
            "volume": to_float(r.get("TradeVolume")),
        }
    return out
