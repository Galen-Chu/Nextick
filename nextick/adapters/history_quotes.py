"""歷史日 K 回補來源（§4.4，2026-12-18 逐項實測釘住）——官方網站的傳統 JSON 端點
（非 OpenAPI；OpenAPI 只提供「最近一日」）。

上市（TWSE）：
  /rwd/zh/afterTrading/STOCK_DAY?date=YYYYMM01&stockNo=<code>&response=json
  → {stat:"OK", fields:[日期,成交股數,成交金額,開盤價,最高價,最低價,收盤價,漲跌價差,
     成交筆數,註記], data:[["115/12/01","40,249,937",...],...]}
  日期為民國年、量為**股數**（與 eod 的 STOCK_DAY_ALL TradeVolume 同單位）。
  stat != "OK"（「很抱歉，沒有符合條件的資料!」等）＝當月無資料，回空清單（非錯誤）。

上櫃（TPEX）：
  /www/zh-tw/afterTrading/tradingStock?d=<民國年/月>&date=<西元YYYY/MM/01>&code=<code>
  → {tables:[{fields:[日期,成交張數,成交仟元,開盤,最高,最低,收盤,漲跌,筆數],
     data:[["115/12/01","9,901",...]]}]}
  量為**張數**→×1000 轉股數。**月份由 date 參數控制**：只給 d 會被忽略（永遠回當月）、
  只給 date 回「參數輸入錯誤」，兩者並用才正確（2026-12-18 實測，連續三種日期驗證）。

禮儀（地雷 2＋TASK-Schedule 經驗）：請求間隔 ≥1 秒；TWSE 對過速以 HTTP 307 轉址到
封鎖頁（跟隨轉址後非 JSON → HttpError），以 20 秒退避重試 ≤2 次，仍失敗即停止該來源。
"""
from __future__ import annotations

from nextick.adapters.base import http_get_json, to_float

TWSE_STOCK_DAY = "https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY"
TPEX_TRADING_STOCK = "https://www.tpex.org.tw/www/zh-tw/afterTrading/tradingStock"


def roc_date_to_ymd(roc) -> str | None:
    """'115/12/01' → '20261201'（民國年＋1911）。"""
    try:
        y, m, d = str(roc).strip().split("/")
        return f"{int(y) + 1911:04d}{int(m):02d}{int(d):02d}"
    except (ValueError, AttributeError):
        return None


def ym_to_roc(ym: str) -> str:
    """'202611' → '115/11'。"""
    return f"{int(ym[:4]) - 1911}/{int(ym[4:]):02d}"


def ym_to_ce_month_start(ym: str) -> str:
    """'202611' → '2026/11/01'（TPEX date 參數格式）。"""
    return f"{ym[:4]}/{ym[4:]}/01"


def parse_twse_month(payload) -> list[dict]:
    """STOCK_DAY 回應 → bars（升冪同原始順序）；stat 非 OK → []。"""
    if not isinstance(payload, dict) or payload.get("stat") != "OK":
        return []
    out = []
    for row in payload.get("data") or []:
        if not isinstance(row, list) or len(row) < 7:
            continue
        date = roc_date_to_ymd(row[0])
        close = to_float(row[6])
        if not date or close is None:
            continue
        out.append({"date": date,
                    "open": to_float(row[3]), "high": to_float(row[4]),
                    "low": to_float(row[5]), "close": close,
                    "volume": to_float(row[1])})
    return out


def parse_tpex_month(payload) -> list[dict]:
    """tradingStock 回應 → bars（成交張數 ×1000 轉股數，與 eod 同單位）。"""
    tables = (payload or {}).get("tables") if isinstance(payload, dict) else None
    rows = (tables[0].get("data") if tables else None) or []
    out = []
    for row in rows:
        if not isinstance(row, list) or len(row) < 7:
            continue
        date = roc_date_to_ymd(row[0])
        close = to_float(row[6])
        lots = to_float(row[1])
        if not date or close is None:
            continue
        out.append({"date": date,
                    "open": to_float(row[3]), "high": to_float(row[4]),
                    "low": to_float(row[5]), "close": close,
                    "volume": lots * 1000.0 if lots is not None else None})
    return out


def fetch_twse_month(code: str, ym: str, fetch=http_get_json) -> list[dict]:
    """上市個股某月（ym='202611'）日 K。當月無資料回 []；傳輸／格式失敗拋 HttpError。"""
    payload, _ = fetch(f"{TWSE_STOCK_DAY}?date={ym}01&stockNo={code}&response=json")
    return parse_twse_month(payload)


def fetch_tpex_month(code: str, ym: str, fetch=http_get_json) -> list[dict]:
    """上櫃個股某月（ym='202611'）日 K。當月無資料回 []；傳輸／格式失敗拋 HttpError。"""
    payload, _ = fetch(
        f"{TPEX_TRADING_STOCK}?d={ym_to_roc(ym)}&date={ym_to_ce_month_start(ym)}&code={code}")
    return parse_tpex_month(payload)
