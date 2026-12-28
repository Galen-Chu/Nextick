"""櫃買 OpenAPI（§4.4，盤後）：上櫃估值與月營收。每日收盤見 `daily_quotes.py`。

代號欄位為 SecuritiesCompanyCode（§4.4）。
"""
from __future__ import annotations

from nextick.adapters.base import http_get_json, to_float
from nextick.adapters.twse_openapi import revenue_rows_to_map

PERATIO = "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_peratio_analysis"
MONTHLY_REVENUE = "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap05_O"
CODE_FIELD = "SecuritiesCompanyCode"


def _pick(row: dict, keys: tuple[str, ...]):
    for k in keys:
        if k in row and row[k] not in (None, ""):
            return to_float(row[k])
    return None


# 估值欄位（FR-13）——2026-12-18 實測 tpex_mainboard_peratio_analysis 釘住（896 筆，
# 與官方 swagger 一致）。DividendPerShare＝每股股利（上市 BWIBBU 無此欄）。
VALUATION_FIELDS = {
    "yield_rate": ("YieldRatio",),
    "per": ("PriceEarningRatio",),
    "pbr": ("PriceBookRatio",),
    "dividend": ("DividendPerShare",),
}


def fetch_valuation(fetch=http_get_json, url: str = PERATIO) -> dict[str, dict]:
    """上櫃全檔估值（FR-13：殖利率／本益比／股價淨值比／每股股利）。"""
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


def fetch_monthly_revenue(fetch=http_get_json, url: str = MONTHLY_REVENUE) -> dict[str, dict]:
    """上櫃公司月營收（FR-13；2026-12-18 實測 900 筆，欄位與上市 MOPS 表同一套中文鍵）。"""
    data, _ = fetch(url)
    rows = data if isinstance(data, list) else []
    return revenue_rows_to_map(rows)
