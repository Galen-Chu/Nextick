"""證交所 OpenAPI（§4.4，盤後）：上市每日收盤 STOCK_DAY_ALL（關卡 1 實測 1,396 筆）。

上市欄位：Code／Name／ClosingPrice／OpeningPrice／HighestPrice／LowestPrice／
TradeVolume／Dir／Change…（字串值，缺值 "--"）。端點列無日期欄位——內容即「最近一個交易日」。
"""
from __future__ import annotations

from nextick.adapters.base import http_get_json, to_float

STOCK_DAY_ALL = "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL"
VALUATION = "https://openapi.twse.com.tw/v1/exchangeReport/BWIBBU_ALL"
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


# 估值欄位（FR-13）以官方文件命名為主、常見別名輪詢；實機首跑確認後可收斂。
VALUATION_FIELDS = {
    "yield_rate": ("YieldRate", "殖利率(%)"),
    "per": ("PER", "本益比"),
    "pbr": ("PBR", "股價淨值比"),
    "eps": ("FiscalQuarterEPS", "EPS", "每股盈餘"),
}


def _pick(row: dict, keys: tuple[str, ...]):
    for k in keys:
        if k in row and row[k] not in (None, "", "-"):
            return to_float(row[k])
    return None


def fetch_valuation(fetch=http_get_json, url: str = VALUATION) -> dict[str, dict]:
    """上市全檔估值（FR-13：殖利率／本益比／股價淨值比／EPS）。上櫃無此檔——前端顯示待補。"""
    data, _ = fetch(url)
    rows = data if isinstance(data, list) else []
    out: dict[str, dict] = {}
    for r in rows:
        if not isinstance(r, dict):
            continue
        code = str(r.get(CODE_FIELD) or "").strip()
        if not code:
            continue
        entry = {field: _pick(r, keys) for field, keys in VALUATION_FIELDS.items()}
        if any(v is not None for v in entry.values()):
            out[code] = entry
    return out
