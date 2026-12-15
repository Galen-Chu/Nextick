"""§4.3 價格規則。port 自 reference/probe_gate1.py 的 parse_mis_item。

規則（依序取第一個有值者，並記錄 price_kind）：
  1. z  → last（成交價；只有此欄位會更新 last_trade_price）
  2. pz → prev_trade（前一筆成交）
  3. b/a 第一檔���間值 → mid_quote（報價推估）
  4. 單邊報價 → one_side_quote（報價推估）
  5. 盤中都沒有 → 沿用上一次快照 → stale（job 層處理，見 carry_stale）
  盤後官方收盤覆蓋 → official_close（階段 2 eod_job）。
漲跌幅以顯示價對昨收 y 計算，一律帶 price_kind（規則 3／4：不捏造、推估不得當成交價）。
"""
from __future__ import annotations

import datetime as dt

from nextick.util import TPE

PRICE_KIND_LABELS = {
    "last": "成交價",
    "prev_trade": "前筆成交",
    "mid_quote": "報價推估",
    "one_side_quote": "單邊報價",
    "stale": "延遲",
    "official_close": "收盤價",
    "prev_close": "昨收",
}


def _num(s):
    if s is None:
        return None
    s = str(s).strip().rstrip("_")
    if not s or s == "-":
        return None
    try:
        return float(s.split("_")[0].replace(",", ""))
    except ValueError:
        return None


def _data_time(m: dict) -> dt.datetime | None:
    if m.get("tlong"):
        try:
            return dt.datetime.fromtimestamp(int(m["tlong"]) / 1000, TPE)
        except (ValueError, OverflowError):
            pass
    if m.get("d") and m.get("t"):
        try:
            return dt.datetime.strptime(m["d"] + m["t"], "%Y%m%d%H:%M:%S").replace(tzinfo=TPE)
        except ValueError:
            pass
    return None


def parse_mis_item(m: dict, now: dt.datetime, allow_prev_close: bool = False) -> dict:
    """MIS msgArray 一筆 → 統一報價 dict（§4.1 欄位對應）。

    allow_prev_close 僅供盤外驗證工具使用（price_kind=prev_close）；
    正式 snapshot job 一律 False，缺值走 stale（§4.3 規則 5）。
    """
    last = _num(m.get("z"))
    price_kind = "last"
    if last is None:
        last = _num(m.get("pz"))
        if last is not None:
            price_kind = "prev_trade"
    if last is None:
        bid, ask = _num(m.get("b")), _num(m.get("a"))
        if bid is not None and ask is not None:
            last, price_kind = round((bid + ask) / 2, 4), "mid_quote"
        elif bid is not None or ask is not None:
            last, price_kind = (bid if bid is not None else ask), "one_side_quote"
    prev = _num(m.get("y"))
    if last is None and allow_prev_close and prev is not None:
        last, price_kind = prev, "prev_close"
    ts = _data_time(m)
    return {
        "code": m.get("c"), "name": m.get("n"), "market": m.get("ex"),
        "price": last,
        "price_kind": price_kind if last is not None else None,
        "last_trade_price": _num(m.get("z")),  # 只在 z 有值時非 None（§4.3）
        "prev_close": prev,
        "change_pct": round((last - prev) / prev * 100, 2) if last is not None and prev else None,
        "cum_volume_lots": _num(m.get("v")),
        "open": _num(m.get("o")), "high": _num(m.get("h")), "low": _num(m.get("l")),
        "bid1": _num(m.get("b")), "ask1": _num(m.get("a")),
        "data_time": ts.isoformat() if ts else None,
        "age_sec": round((now - ts).total_seconds()) if ts else None,
        "source": "mis",
    }


def merge_last_trade(prev_quote: dict | None, fresh: dict) -> dict:
    """last_trade_price 跨快照保留：本輪 z 有值才覆蓋，否則沿用上一筆（§4.3）。"""
    if fresh.get("last_trade_price") is not None:
        return fresh
    if prev_quote and prev_quote.get("last_trade_price") is not None:
        fresh["last_trade_price"] = prev_quote["last_trade_price"]
    return fresh


def carry_stale(prev_quote: dict) -> dict:
    """本輪完全沒拿到價格 → 沿用上一次快照的顯示價並標「延遲」（§4.3 規則 5）。"""
    q = dict(prev_quote)
    q["price_kind"] = "stale"
    q["age_sec"] = None
    q["source"] = "carry"
    return q


def price_kind_label(kind: str | None) -> str:
    return PRICE_KIND_LABELS.get(kind or "", "待補")
