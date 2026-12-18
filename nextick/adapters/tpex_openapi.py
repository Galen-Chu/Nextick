"""櫃買 OpenAPI（§4.4，盤後）：上櫃每日收盤 tpex_mainboard_quotes（關卡 1 實測 1,023 筆）。

上櫃代號欄位為 SecuritiesCompanyCode（§4.4）；價量欄位名以幾個常見命名輪詢
（實測欄位名若不同，改 CANDIDATES 即可，HISTORY 已列入待實測）。
"""
from __future__ import annotations

from nextick.adapters.base import http_get_json, to_float

MAINBOARD_QUOTES = "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_quotes"
CODE_FIELD = "SecuritiesCompanyCode"
PRICE_CANDIDATES = {
    "close": ("Close", "ClosingPrice", "收盤"),
    "open": ("Open", "OpeningPrice", "開盤"),
    "high": ("High", "HighestPrice", "最高"),
    "low": ("Low", "LowestPrice", "最低"),
    "volume": ("TradeVolume", "Volume", "成交量"),
}


def _pick(row: dict, keys: tuple[str, ...]):
    for k in keys:
        if k in row and row[k] not in (None, ""):
            return to_float(row[k])
    return None


def fetch_daily(fetch=http_get_json, url: str = MAINBOARD_QUOTES) -> dict[str, dict]:
    """回傳 {代號: {name, open, high, low, close, volume}}（全上櫃）。"""
    data, _ = fetch(url)
    rows = data if isinstance(data, list) else []
    out: dict[str, dict] = {}
    for r in rows:
        if not isinstance(r, dict):
            continue
        code = str(r.get(CODE_FIELD) or "").strip()
        if not code:
            continue
        out[code] = {"name": r.get("CompanyName") or r.get("Name")}
        for field, keys in PRICE_CANDIDATES.items():
            out[code][field] = _pick(r, keys)
    return out
