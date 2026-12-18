"""自 TASK-Schedule 複製（NexTick Spec §5.7）。

來源：https://github.com/Galen-Chu/TASK-Schedule
commit fd3d233 的 core/data/twse_history.py（2026-12-18 複製）。來源授權 MIT。

複製內容：SECTOR_CODES／SECTOR_GROUPS（32 產業類股常數）、_num／_roc_to_iso／
_sector_name 解析輔助、parse_sector_closes／parse_sector_turnover／parse_taiex_month
三個純解析器、_month_starts、leaders_from_openapi（類股龍頭＝市值最大）——演算法與
常數不改，僅刪去 NexTick 用不到的部分（檔案儲存 I/O、FALLBACK_LEADERS 內建名單
——NexTick 缺地圖時如實待補、不 fallback；update_* 抓取迴圈由 market_update 重組）。

之後若刻意改寫，更新 tests/test_vendor_market.py 並記入 Spec §13。
"""
from __future__ import annotations

import datetime

# 32 TWSE 產業類股指數 (MI_INDEX type=IND 的「類指數」去尾) → t187ap03_L 產業別.
# The five aggregate indices (水泥窯製/塑膠化工/機電/化學生技醫療/電子工業)
# are excluded — they double-count their member sectors.
SECTOR_CODES = {
    "水泥": "01", "食品": "02", "塑膠": "03", "紡織纖維": "04",
    "電機機械": "05", "電器電纜": "06", "玻璃陶瓷": "08", "造紙": "09",
    "鋼鐵": "10", "橡膠": "11", "汽車": "12", "建材營造": "14",
    "航運": "15", "觀光餐旅": "16", "金融保險": "17", "貿易百貨": "18",
    "其他": "20", "化學": "21", "生技醫療": "22", "油電燃氣": "23",
    "半導體": "24", "電腦及週邊設備": "25", "光電": "26", "通信網路": "27",
    "電子零組件": "28", "電子通路": "29", "資訊服務": "30", "其他電子": "31",
    "綠能環保": "35", "數位雲端": "36", "運動休閒": "37", "居家生活": "38",
}

# Report grouping (依產業整理) — page order of the sector pages.
SECTOR_GROUPS = [
    ("電子科技", ["半導體", "電腦及週邊設備", "電子零組件", "光電", "通信網路",
                  "電子通路", "資訊服務", "其他電子", "數位雲端"]),
    ("傳產原物料", ["塑膠", "化學", "鋼鐵", "水泥", "玻璃陶瓷", "造紙",
                    "橡膠", "紡織纖維", "油電燃氣"]),
    ("製造與內需消費", ["電機機械", "電器電纜", "汽車", "生技醫療", "食品",
                        "貿易百貨", "觀光餐旅", "運動休閒", "居家生活"]),
    ("金融・營建・航運", ["金融保險", "建材營造", "航運", "綠能環保", "其他"]),
]
assert sorted(s for _, ss in SECTOR_GROUPS for s in ss) == sorted(SECTOR_CODES)


def _num(text):
    """'39,308.08' → 39308.08; '--' / '' / junk → None."""
    try:
        return float(str(text).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def _roc_to_iso(roc):
    """'115/11/27' → '2026-11-27' (民國年 + 1911)."""
    try:
        y, m, d = str(roc).strip().split("/")
        return f"{int(y) + 1911:04d}-{int(m):02d}-{int(d):02d}"
    except (ValueError, AttributeError):
        return None


def _sector_name(raw):
    """'半導體類指數' / '航運業類指數  ' → '半導體' / '航運'; non-sector → None."""
    name = str(raw).strip().replace(" ", "")
    if not name.endswith("類指數"):
        return None
    name = name[:-3]
    if name == "航運業":
        name = "航運"
    return name if name in SECTOR_CODES else None


def month_starts(start: datetime.date, end: datetime.date):
    d = start.replace(day=1)
    while d <= end:
        yield d
        d = (d.replace(day=28) + datetime.timedelta(days=4)).replace(day=1)


def parse_sector_closes(payload):
    """MI_INDEX type=IND → {sector: close}. Empty dict on a no-trade day."""
    out = {}
    for tb in (payload or {}).get("tables") or []:
        if "價格指數(臺灣證券交易所)" not in (tb.get("title") or ""):
            continue
        for row in tb.get("data") or []:
            sec = _sector_name(row[0]) if row else None
            close = _num(row[1]) if sec and len(row) > 1 else None
            if sec and close is not None:
                out[sec] = close
    return out


def parse_sector_turnover(payload):
    """BFIAMU → {sector: 成交金額 億元}."""
    out = {}
    if (payload or {}).get("stat") != "OK":
        return out
    for row in payload.get("data") or []:
        sec = _sector_name(row[0]) if row else None
        val = _num(row[2]) if sec and len(row) > 2 else None
        if sec and val is not None:
            out[sec] = round(val / 1e8, 2)
    return out


def parse_taiex_month(ohlc_payload, turnover_payload):
    """MI_5MINS_HIST + FMTQIK (same month) → {date: [o, h, l, c, turnover]}."""
    turnover = {}
    if (turnover_payload or {}).get("stat") == "OK":
        for row in turnover_payload.get("data") or []:
            d = _roc_to_iso(row[0])
            v = _num(row[2]) if len(row) > 2 else None
            if d and v is not None:
                turnover[d] = round(v / 1e8, 2)
    out = {}
    if (ohlc_payload or {}).get("stat") == "OK":
        for row in ohlc_payload.get("data") or []:
            d = _roc_to_iso(row[0])
            vals = [_num(x) for x in row[1:5]]
            if d and None not in vals:
                out[d] = vals + [turnover.get(d)]
    return out


def leaders_from_openapi(companies, quotes):
    """t187ap03_L + STOCK_DAY_ALL → {sector: {code, name, cap(億)}} by market cap."""
    px = {}
    for q in quotes or []:
        c = _num(q.get("ClosingPrice"))
        if c:
            px[str(q.get("Code", "")).strip()] = c
    code_to_sector = {v: k for k, v in SECTOR_CODES.items()}
    best = {}
    for co in companies or []:
        sec = code_to_sector.get(str(co.get("產業別", "")).strip())
        code = str(co.get("公司代號", "")).strip()
        shares = _num(co.get("已發行普通股數或TDR原股發行股數"))
        if not sec or not shares or code not in px:
            continue
        cap = shares * px[code] / 1e8
        if sec not in best or cap > best[sec]["cap"]:
            best[sec] = {"code": code, "name": str(co.get("公司簡稱", "")).strip(),
                         "cap": round(cap)}
    return best
