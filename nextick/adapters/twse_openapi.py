"""證交所 OpenAPI（§4.4，盤後）：上市每日收盤 STOCK_DAY_ALL（關卡 1 實測 1,396 筆）。

上市欄位：Code／Name／ClosingPrice／OpeningPrice／HighestPrice／LowestPrice／
TradeVolume／Dir／Change…（字串值，缺值 "--"）。每列有民國日期 Date（2026-12-28 實測 "1151224"）——
內容是「來源最近出版的交易日」，不一定是今天，使用前必須核對（§10 地雷 14）。
"""
from __future__ import annotations

from nextick.adapters.base import http_get_json, roc_compact_to_ymd, to_float

STOCK_DAY_ALL = "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL"
VALUATION = "https://openapi.twse.com.tw/v1/exchangeReport/BWIBBU_ALL"
MONTHLY_REVENUE = "https://openapi.twse.com.tw/v1/opendata/t187ap05_L"
CODE_FIELD = "Code"


def fetch_daily(fetch=http_get_json, url: str = STOCK_DAY_ALL) -> dict[str, dict]:
    """回傳 {代號: {date, name, open, high, low, close, volume}}（全上市）。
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
            "date": roc_compact_to_ymd(r.get("Date")),
            "name": r.get("Name"),
            "open": to_float(r.get("OpeningPrice")),
            "high": to_float(r.get("HighestPrice")),
            "low": to_float(r.get("LowestPrice")),
            "close": to_float(r.get("ClosingPrice")),
            "volume": to_float(r.get("TradeVolume")),
        }
    return out


# 估值欄位（FR-13）——2026-12-18 實測 BWIBBU_ALL 回應釘住（1,087 筆）：
# 實際鍵為 Date/Code/Name/PEratio/DividendYield/PBratio（無 EPS 欄位；
# swagger 文件上的 YieldRate/PER/PBR 與實際回應不一致，輪詢候選留作後備）。
VALUATION_FIELDS = {
    "yield_rate": ("DividendYield", "YieldRate", "殖利率(%)"),
    "per": ("PEratio", "PER", "本益比"),
    "pbr": ("PBratio", "PBR", "股價淨值比"),
}


def _pick(row: dict, keys: tuple[str, ...]):
    for k in keys:
        if k in row and row[k] not in (None, "", "-"):
            return to_float(row[k])
    return None


def fetch_valuation(fetch=http_get_json, url: str = VALUATION) -> dict[str, dict]:
    """上市全檔估值（FR-13：殖利率／本益比／股價淨值比；來源無 EPS 欄位）。"""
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


# 月營收（FR-13）：t187ap05_L＝上市公司每月營業收入彙總表（2026-12-18 實測 1,090 筆，
# 單位新台幣千元）。TPEX mopsfin_t187ap05_O（上櫃）用同一套 MOPS 欄位名，共用解析。
REVENUE_FIELDS = {
    "revenue_month": ("資料年月",),                        # 民國年月 "11511" → "2026-11"
    "revenue": ("營業收入-當月營收",),
    "revenue_yoy_pct": ("營業收入-去年同月增減(%)",),
    "revenue_cum_yoy_pct": ("累計營業收入-前期比較增減(%)",),
}


def _roc_ym(v) -> str | None:
    """民國年月（"11511"）→ 西元 "2026-11"；非數字回 None。"""
    s = str(v or "").strip()
    if not s.isdigit() or len(s) < 5:
        return None
    try:
        return f"{int(s[:-2]) + 1911}-{int(s[-2:]):02d}"
    except ValueError:
        return None


def revenue_rows_to_map(rows) -> dict[str, dict]:
    """MOPS 月營收列（上市／上櫃同鍵名）→ {代號: {revenue_month, revenue(千元),
    revenue_yoy_pct, revenue_cum_yoy_pct}}；全空列不保留。"""
    out: dict[str, dict] = {}
    for r in rows:
        if not isinstance(r, dict):
            continue
        code = str(r.get("公司代號") or "").strip()
        if not code:
            continue
        entry = {
            "revenue_month": _roc_ym(r.get("資料年月")),
            "revenue": _pick(r, REVENUE_FIELDS["revenue"]),
            "revenue_yoy_pct": _pick(r, REVENUE_FIELDS["revenue_yoy_pct"]),
            "revenue_cum_yoy_pct": _pick(r, REVENUE_FIELDS["revenue_cum_yoy_pct"]),
        }
        # 月份不算數值——只有年月、金額全空的列不保留（規則 3：待補而非硬塞）
        if any(entry[k] is not None for k in
               ("revenue", "revenue_yoy_pct", "revenue_cum_yoy_pct")):
            out[code] = entry
    return out


def fetch_monthly_revenue(fetch=http_get_json, url: str = MONTHLY_REVENUE) -> dict[str, dict]:
    """上市公司月營收（FR-13）。上櫃見 tpex_openapi.fetch_monthly_revenue。"""
    data, _ = fetch(url)
    rows = data if isinstance(data, list) else []
    return revenue_rows_to_map(rows)
