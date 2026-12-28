"""market_update（eod_job 步驟 6 呼叫；也可手動單獨執行）：大盤與籌碼更新。

資料（全部 §5.7 自 TASK-Schedule 複製的解析器；端點 2026-12-18 實測釘住，Spec §4.4）：
- 加權指數日 K：MI_5MINS_HIST（月）＋FMTQIK（月成交值）→ market/taiex（累積，
  每日只需當月＋缺漏的前月，2–4 個請求）。
- 32 類股當日收盤＋成交值：MI_INDEX type=IND＋BFIAMU → market/sectors（當日一筆；
  週末跳過；還沒有當日資料就記錯誤、下次再查，不可記成非交易日）。
- 類股龍頭：eod 已抓的當日全市場收盤（twse_daily；沒有時退回 STOCK_DAY_ALL，內容是
  最近出版的交易日，日期取自 row 的 Date）→ 龍頭 HLC 追加到 market/leader_bars（冪等覆蓋、只留最近
  130 日）；地圖 market/leaders 月更（t187ap03_L × STOCK_DAY_ALL 以市值取各類股
  最大者，≥30 類才採用——來源不完整就不覆蓋也不採用，不 fallback 內建名單）。
- 籌碼：T86 三大法人（假日回「查無資料」→ 最多回看 5 天）、MI_MARGN 融資融券、
  TAIFEX 外資 TX 淨未平倉（API 靜默回退交易日——日期取自 row）、TAIFEX Put/Call 比
  （API 忽略日期範圍→取 ≤ 今日最新列）、MI_INDEX type=ALL 漲跌家數（4–5MB，回看 2 天）
  → market/chips/{執行日}（各子項自帶實際資料日期——不捏造）。

禮儀：請求間隔 ≥1 秒（sleeper 可注入）；全部 best-effort——單項失敗只記 errors，
絕不失敗 eod。假日/盤前由各來源的回看或 no_trade 機制處理。
"""
from __future__ import annotations

import datetime as dt
import sys
import time

from nextick.adapters.base import HttpError, http_get_json
from nextick.domain.market import chips_panel, leader_hlc_from_stock_day_all, taiex_panel
from nextick.settings import Settings, build_market_store
from nextick.util import now_tpe
from nextick.vendor.task_schedule import chips as V
from nextick.vendor.task_schedule import twse_history as H

TWSE_RWD = "https://www.twse.com.tw/rwd/zh"
TWSE_LEGACY = "https://www.twse.com.tw"
OPENAPI = "https://openapi.twse.com.tw/v1"
TAIFEX = "https://openapi.taifex.com.tw/v1"

PAUSE = 1.0


def _ymd(d: dt.date) -> str:
    return d.strftime("%Y%m%d")


def run_market_update(settings: Settings | None = None, fetch=None, store=None,
                      sleeper=time.sleep, now: dt.datetime | None = None,
                      log=print, twse_daily: dict[str, dict] | None = None) -> dict:
    settings = settings or Settings.from_env()
    fetch = fetch or http_get_json
    store = store or build_market_store(settings)
    now = now or now_tpe()
    today = now.date()
    taiex: dict = {}
    out = {"errors": [], "taiex_added": 0, "sector_date": None, "chips_updated": []}

    def get(url, pause=True):
        if pause:
            sleeper(PAUSE)
        return fetch(url)[0]

    # --- 加權指數日 K（當月＋缺漏前月）---
    try:
        taiex = store.load("taiex")
        months = [today.replace(day=1)]
        prev_month = (today.replace(day=1) - dt.timedelta(days=1)).replace(day=1)
        if not any(k.startswith(prev_month.isoformat()) for k in taiex):
            months.insert(0, prev_month)
        before = len(taiex)
        for i, m in enumerate(months):
            if i:
                sleeper(PAUSE)
            ohlc = get(f"{TWSE_RWD}/TAIEX/MI_5MINS_HIST?date={_ymd(m)}&response=json")
            turn = get(f"{TWSE_RWD}/afterTrading/FMTQIK?date={_ymd(m)}&response=json")
            taiex.update(H.parse_taiex_month(ohlc, turn))
        out["taiex_added"] = len(taiex) - before
        store.save("taiex", taiex)
    except HttpError as e:
        out["errors"].append({"step": "taiex", "status": e.status, "error": str(e)})

    # --- 類股（當日；週末跳過）---
    try:
        sectors = store.load("sectors")
        days = sectors.setdefault("days", {})
        iso = today.isoformat()
        if today.weekday() >= 5:
            out["sector_date"] = max(days) if days else None   # 週末：沿用最近日
        elif iso in days:
            out["sector_date"] = iso
        else:
            closes = H.parse_sector_closes(
                get(f"{TWSE_RWD}/afterTrading/MI_INDEX?date={_ymd(today)}&type=IND&response=json"))
            if closes:
                turn = H.parse_sector_turnover(
                    get(f"{TWSE_RWD}/afterTrading/BFIAMU?date={_ymd(today)}&response=json"))
                days[iso] = {s: [c, turn.get(s)] for s, c in closes.items()}
                out["sector_date"] = iso
                store.save("sectors", sectors)
            else:
                out["errors"].append({"step": "sectors", "error": "當日類股尚未出版（或休市）"})
    except HttpError as e:
        out["errors"].append({"step": "sectors", "status": e.status, "error": str(e)})

    # --- 類股龍頭（每日 HLC 追加；地圖月更）——週末無新資料，跳過 ---
    if today.weekday() < 5:
        try:
            leaders = store.load("leaders")
            need_map = leaders.get("month") != f"{today:%Y-%m}"
            quotes = (get(f"{OPENAPI}/exchangeReport/STOCK_DAY_ALL")
                      if need_map or not twse_daily else None)
            if need_map:
                companies = get(f"{OPENAPI}/opendata/t187ap03_L")
                m = H.leaders_from_openapi(companies, quotes)
                if len(m) >= len(H.SECTOR_CODES) - 2:
                    leaders = {"month": f"{today:%Y-%m}", "as_of": today.isoformat(),
                               "map": m}
                    store.save("leaders", leaders)
                    out["leaders_map"] = len(m)
                else:
                    out["errors"].append({"step": "leaders", "error":
                                          f"地圖不完整（{len(m)}/{len(H.SECTOR_CODES)} 類），不採用"})
            if leaders.get("map"):
                if twse_daily:
                    day_iso = today.isoformat()
                    hlc = {c: [b["high"], b["low"], b["close"]] for c, b in twse_daily.items()
                           if None not in (b["high"], b["low"], b["close"])}
                else:
                    day_iso, hlc = leader_hlc_from_stock_day_all(quotes)
                if day_iso:
                    bars_doc = store.load("leader_bars")
                    for sec, lead in leaders["map"].items():
                        h = hlc.get(lead["code"])
                        if h:
                            bars_doc.setdefault(sec, {})[day_iso] = h
                    for sec, days in bars_doc.items():        # 修剪：只留最近 130 日
                        bars_doc[sec] = dict(sorted(days.items())[-130:])
                    store.save("leader_bars", bars_doc)
                    out["leader_bar_date"] = day_iso
        except HttpError as e:
            out["errors"].append({"step": "leaders", "status": e.status, "error": str(e)})

    # --- 籌碼（各子項自帶實際資料日期；keyed by 執行日）---
    chips_doc = store.load("chips")
    day_doc = chips_doc.setdefault(_ymd(today), {})

    def step(name, fn):
        try:
            got = fn()
            if got:
                day_doc[name] = got
                out["chips_updated"].append(name)
        except HttpError as e:
            out["errors"].append({"step": f"chips.{name}", "status": e.status,
                                  "error": str(e)})

    def fetch_t86():
        for back in range(5):                     # 假日回「查無資料」→ 回看
            day = today - dt.timedelta(days=back)
            payload = get(f"{TWSE_LEGACY}/fund/T86?response=json"
                          f"&date={_ymd(day)}&selectType=ALL")
            got = V.t86_net_shares(payload)
            if got:
                return {"date": day.isoformat(), **got}
        return None

    def fetch_margn():
        rows = get(f"{OPENAPI}/exchangeReport/MI_MARGN")
        return V.margn_totals(rows)

    def fetch_futures():
        for back in range(4):
            ds = (today - dt.timedelta(days=back)).strftime("%Y/%m/%d")
            rows = get(f"{TAIFEX}/MarketDataOfMajorInstitutionalTradersDetailsOfFutures"
                       f"ContractsBytheDate?dateStart={ds}&dateEnd={ds}")
            got = V.taifex_tx_oi(rows)
            if got:
                return got
        return None

    def fetch_pcr():
        rows = get(f"{TAIFEX}/PutCallRatio?dateStart={today.strftime('%Y/%m/%d')}"
                   f"&dateEnd={today.strftime('%Y/%m/%d')}")
        return V.put_call_latest(rows, _ymd(today))

    def fetch_breadth():
        for back in range(2):
            day = today - dt.timedelta(days=back)
            payload = get(f"{TWSE_LEGACY}/exchangeReport/MI_INDEX?response=json"
                          f"&date={_ymd(day)}&type=ALL", pause=False)  # 4–5MB，不再多停
            if not isinstance(payload, dict) or payload.get("stat") != "OK":
                continue
            got = V.breadth_from_mi_index(payload)
            if got:
                return {"date": day.isoformat(), **got}
        return None

    step("insti", fetch_t86)
    step("margin", fetch_margn)
    step("futures", fetch_futures)
    step("pcr", fetch_pcr)
    step("breadth", fetch_breadth)
    if day_doc:
        store.save("chips", chips_doc)

    # eod 摘要用的市場事實（更新後的記憶體狀態；無資料的區塊如實為 None）
    out["facts"] = {"taiex": taiex_panel(taiex), "chips": chips_panel(chips_doc)}
    return out


def main() -> int:
    result = run_market_update()
    for e in result["errors"]:
        print("ERROR", e)
    return 1 if result["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
