"""大盤面板計算（純函式）：market 儲存的文件 → /api/market 的呈現資料。

- 加權指數日 K（taiex store）直接餵 `daily_indicators`（與個股同一套六票趨勢／
  MA／MACD／RSI／量比——常數一致，可比較）；成交值（億）當 volume。
- 類股：以 sectors store 的收盤序列算當日漲跌、5／20 日報酬與相對大盤強弱（RS20）；
  歷史不足（<2／<6／<21 日）如實回 None（不捏造）。
- 籌碼：chips store 最新一個交易日（各子項自帶資料日期）；外資／投信以「張」呈現
  （來源股數 ÷1000）。
- 類股龍頭（§5.7）：leaders store 月更地圖（各類股市值最大者）＋leader_bars store
  每日 HLC → 每列附龍頭的 KD 時機（vendor `leader_timing`；≥20 日才算，不足 None）。
"""
from __future__ import annotations

from nextick.domain.indicators import daily_indicators, indicator_series
from nextick.vendor.task_schedule.backtest import leader_timing
from nextick.vendor.task_schedule.twse_history import SECTOR_CODES, SECTOR_GROUPS

GROUP_OF = {s: g for g, ss in SECTOR_GROUPS for s in ss}


def _close(day: dict, sec: str):
    v = day.get(sec) or []
    return v[0] if v else None


def _turnover(day: dict, sec: str):
    v = day.get(sec) or []
    return v[1] if len(v) > 1 else None


def _ret(closes: list[float], n: int):
    """n 日報酬（%）；樣本不足回 None。closes 舊→新。"""
    if len(closes) < n + 1 or closes[-n - 1] in (None, 0):
        return None
    return round((closes[-1] / closes[-n - 1] - 1) * 100, 2)


def taiex_panel(taiex: dict) -> dict | None:
    """{ISO: [o,h,l,c,turn]} → 加權指數摘要（最近盤後）。空 store 回 None。"""
    if not taiex:
        return None
    items = sorted(taiex.items())
    bars = [{"date": d.replace("-", ""), "open": v[0], "high": v[1], "low": v[2],
             "close": v[3], "volume": v[4]} for d, v in items]
    last = bars[-1]
    out = {"date": last["date"], "close": last["close"],
           "turnover": last["volume"], "sessions": len(bars)}
    if len(bars) >= 2 and bars[-2]["close"]:
        prev = bars[-2]["close"]
        out["chg_pts"] = round(last["close"] - prev, 2)
        out["chg_pct"] = round((last["close"] / prev - 1) * 100, 2)
    if len(bars) >= 65:
        ind = daily_indicators(bars)
        out.update({k: ind.get(k) for k in
                    ("trend", "ma_arrangement", "macd_state", "rsi14", "vol_ratio")})
    return out


def taiex_series(taiex: dict, limit: int = 180) -> dict | None:
    """{ISO: [o,h,l,c,turn]} → K 線序列（尾端 limit 根）：dates／ohlc／turnover／
    ma20／ma60（與個股頁同一套 MA 定義，§5.6 大盤頁）。空 store 回 None。"""
    if not taiex:
        return None
    bars = sorted(taiex.items())[-limit:]
    rows = [{"date": d.replace("-", ""), "open": v[0], "high": v[1], "low": v[2],
             "close": v[3], "volume": v[4]} for d, v in bars]
    s = indicator_series(rows, keys=("ma20", "ma60"))
    return {"dates": s["dates"], "close": s["close"],
            "ma20": s.get("ma20"), "ma60": s.get("ma60"),
            "ohlc": [[b["open"], b["high"], b["low"], b["close"]] for b in rows],
            "turnover": [b["volume"] for b in rows]}


def leader_hlc_from_stock_day_all(quotes: list[dict]) -> tuple[str | None, dict[str, list]]:
    """STOCK_DAY_ALL（OpenAPI 原始列）→（實際資料日 ISO, {code: [high, low, close]}）。

    日期取自 row 的 Date（民國 YYYYMMDD——來源以實際交易日出版，非執行日）；
    缺價的列（如 '-'）如實略過。"""
    out: dict[str, list] = {}
    date = None
    for q in quotes or []:
        try:
            hlc = [float(q[k]) for k in ("HighestPrice", "LowestPrice", "ClosingPrice")]
        except (KeyError, TypeError, ValueError):
            continue
        code = str(q.get("Code", "")).strip()
        if not code:
            continue
        out[code] = hlc
        d = str(q.get("Date", "")).strip()
        if len(d) == 7 and d.isdigit():
            date = f"{int(d[:3]) + 1911}-{d[3:5]}-{d[5:7]}"
    return date, out


def sectors_panel(sectors: dict, taiex: dict, leaders: dict | None = None,
                  leader_bars: dict | None = None) -> list[dict]:
    """32 類股列（依當日漲跌排序）：chg1／ret5／rs20／成交值佔比／龍頭 KD 時機。
    無任何日期回 []；leaders（月更地圖）缺的類股不附 leader 欄。"""
    days = (sectors or {}).get("days") or {}
    dates = sorted(days)
    if not dates:
        return []
    taiex_closes = {d: v[3] for d, v in sorted((taiex or {}).items())}
    mkt_ret5 = _ret([c for c in (taiex_closes.get(d) for d in sorted(taiex_closes))], 5)
    mkt_ret20 = _ret([c for c in (taiex_closes.get(d) for d in sorted(taiex_closes))], 20)
    total_turn = 0.0
    if dates:
        for s in SECTOR_CODES:
            t = _turnover(days[dates[-1]], s)
            if t:
                total_turn += t
    out = []
    for sec in SECTOR_CODES:
        closes = [_close(days[d], sec) for d in dates]
        valid = [c for c in closes if c is not None]
        row = {"name": sec, "group": GROUP_OF.get(sec, ""),
               "chg1": _ret(valid, 1), "ret5": _ret(valid, 5), "ret20": _ret(valid, 20),
               "turnover": (_turnover(days[dates[-1]], sec) if dates else None),
               "sessions": len(valid)}
        r20 = row["ret20"]
        row["rs20"] = round(r20 - mkt_ret20, 2) if r20 is not None and mkt_ret20 is not None else None
        if row["turnover"] and total_turn:
            row["turnover_share"] = round(row["turnover"] / total_turn * 100, 1)
        lead = (leaders or {}).get(sec)
        if lead:
            row["leader"] = {**lead,
                             "timing": leader_timing((leader_bars or {}).get(sec), dates[-1])}
        out.append(row)
    return sorted(out, key=lambda r: (r["chg1"] is None, -(r["chg1"] or 0)))


def chips_panel(chips: dict) -> dict | None:
    """最新交易日的籌碼摘要；外資／投信改以張呈現（來源為股數）。"""
    if not chips:
        return None
    ymd = max(chips)
    day = chips[ymd] or {}
    out = {"date": ymd}
    insti = day.get("insti")
    if insti:
        out.update({
            "insti_date": insti.get("date"),
            "foreign_net_lots": round(insti["foreign_net_shares"] / 1000)
            if insti.get("foreign_net_shares") is not None else None,
            "trust_net_lots": round(insti["trust_net_shares"] / 1000)
            if insti.get("trust_net_shares") is not None else None,
            "foreign_net_shares": insti.get("foreign_net_shares"),
            "trust_net_shares": insti.get("trust_net_shares")})
    margin = day.get("margin")
    if margin:
        out.update({"margin_balance": margin.get("margin_balance"),
                    "short_balance": margin.get("short_balance")})
    futures = day.get("futures")
    if futures:
        out.update({"futures_date": futures.get("date"),
                    "tx_net_oi": futures.get("net_oi"),
                    "tx_trade_net": futures.get("trade_net")})
    pcr = day.get("pcr")
    if pcr:
        out.update({"pcr_date": pcr.get("date"), "pc_oi": pcr.get("pc_oi"),
                    "pc_volume": pcr.get("pc_volume")})
    breadth = day.get("breadth")
    if breadth:
        out.update({"breadth_date": breadth.get("date"),
                    "advance": breadth.get("advance"), "decline": breadth.get("decline")})
    return out
