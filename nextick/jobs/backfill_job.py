"""backfill_job（手動一次性）：歷史日 K 回補——讓 FR-10 評估與 FR-14 回測不必等
日 K 自然累積 105+ 個交易日（§6 資料累積閘門）。

來源（adapters/history_quotes.py，2026-12-18 實測釘住）：
- 上市 67 檔 × N 月：TWSE STOCK_DAY（個股月表，量＝股數）
- 上櫃 34 檔 × N 月：TPEX tradingStock（個股月表，量＝張數 ×1000）

禮儀與失敗處理（地雷 2、TASK-Schedule 307 教訓）：
- 請求間隔 ≥ NEXTICK_BACKFILL_PAUSE（預設 1.0 秒，夾 ≥0.5）；
- 失敗退避 20×attempt 秒重試 ≤2，仍失敗 → **停止該來源本輪**（不換手法規避），
  已取得的月份照常落地（冪等，重跑續補）；
- 每檔完成即寫入並印出進度；重跑時略過已補齊的舊月份（該月已有 ≥15 根），最近兩個月一律重查；
- 當日列不寫入（今天的官方收盤由 eod_job 擁有，避免盤中執行時抓到未定案值）。

市場別取自 securities（第一次 snapshot/eod 後才有；缺的代號跳過並記錄）。
執行：python -m nextick.jobs.backfill_job（月份數 NEXTICK_BACKFILL_MONTHS，預設 12）。
只補最近幾天（eod 漏跑時）：加 --days 10。改用 daily_quotes 的當日全市場檔，
每個平日每市場只要 1 個請求，不必逐檔查月表。
狀態：ok（無錯誤）／partial（某來源中停）／failed（一筆都沒寫入）。結束碼同 §5.4。
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import time
import uuid
from collections import Counter

from nextick.adapters import daily_quotes
from nextick.adapters.base import HttpError
from nextick.adapters.history_quotes import fetch_tpex_month, fetch_twse_month
from nextick.jobs.snapshot_job import exit_code, load_watchlist
from nextick.settings import Settings, build_bars, build_repo
from nextick.util import date_str, now_tpe

RETRIES = 2           # 失敗重試上限（退避 20×attempt 秒）
BACKOFF_BASE = 20.0
MONTH_DONE_BARS = 15   # 舊月份已有這麼多根就視為補過（春節等短月份會重查，無妨）
TREND_GATE_SESSIONS = 65   # §6：趨勢判定所需最少交易日（低於此的代號在摘要列出）


def month_starts(now: dt.datetime, months: int) -> list[str]:
    """最近 months 個月（含當月），舊→新，格式 YYYYMM。"""
    out = []
    y, m = now.year, now.month
    for _ in range(months):
        out.append(f"{y:04d}{m:02d}")
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return list(reversed(out))


def _fetch_with_retry(fetch, code: str, ym: str, sleeper, log) -> list[dict]:
    """退避重試（20×attempt 秒）；重試後仍失敗拋 HttpError 由呼叫者停止該來源。"""
    for attempt in range(RETRIES + 1):
        if attempt:
            sleeper(BACKOFF_BASE * attempt)
            log(f"  回補失敗退避重試（{attempt}/{RETRIES}）：{code} {ym}")
        try:
            return fetch(code, ym)
        except HttpError:
            if attempt == RETRIES:
                raise
    return []  # unreachable


def run_backfill(settings: Settings | None = None, months: int | None = None,
                 twse_fetch=None, tpex_fetch=None, repo=None, bars=None,
                 sleeper=time.sleep, now: dt.datetime | None = None, log=print) -> dict:
    settings = settings or Settings.from_env()
    now = now or now_tpe()
    months = months or settings.backfill_months
    twse_fetch = twse_fetch or fetch_twse_month
    tpex_fetch = tpex_fetch or fetch_tpex_month
    repo = repo or build_repo(settings)
    bars = bars or build_bars(settings)
    today = date_str(now)
    yms = month_starts(now, months)

    watchlist = load_watchlist(settings.watchlist_path)
    codes = watchlist["unique_codes"]
    securities = repo.load_securities()
    market_of = {c: (securities.get(c) or {}).get("market") for c in codes}
    no_market = [c for c in codes if market_of[c] not in ("tse", "otc")]
    if no_market:
        log(f"  {len(no_market)} 檔沒有市場別（securities 尚未建立）→ 跳過："
            f"請先跑一次 snapshot_job/eod_job。")

    run = {"run_id": f"{today}-backfill-{uuid.uuid4().hex[:8]}", "kind": "backfill",
           "date": today, "months": months, "started_at": now.isoformat(),
           "errors": [], "skipped_no_market": len(no_market)}
    t0 = time.monotonic()
    total_written = 0
    done = 0
    total = len(codes) - len(no_market)
    log(f"  開始回補 {total} 檔 × {months} 個月；可隨時 Ctrl+C，重跑會從未完成處接續")

    for source, fetch, members in (
            ("twse", twse_fetch, [c for c in codes if market_of[c] == "tse"]),
            ("tpex", tpex_fetch, [c for c in codes if market_of[c] == "otc"])):
        if not members:
            continue
        stop_reason = None
        per_source = {"codes": len(members), "bars": 0, "months_done": 0}
        requested = False
        for code in members:
            new_bars: list[dict] = []
            have = Counter(b["date"][:6] for b in bars.load(code))
            todo = [ym for ym in yms[:-2] if have[ym] < MONTH_DONE_BARS] + yms[-2:]
            for ym in todo:
                if requested:
                    sleeper(settings.backfill_pause)
                requested = True
                try:
                    rows = _fetch_with_retry(fetch, code, ym, sleeper, log)
                except HttpError as e:
                    stop_reason = {"source": source, "code": code, "ym": ym,
                                   "status": e.status, "error": str(e)}
                    run["errors"].append({"step": source, **stop_reason})
                    break
                new_bars.extend(b for b in rows if b["date"] != today)
                per_source["months_done"] += 1
            if stop_reason:
                break
            if new_bars:
                bars.append_many(code, new_bars)
                per_source["bars"] += len(new_bars)
                total_written += len(new_bars)
            done += 1
            log(f"  [{done}/{total}] {code}：查 {len(todo)} 個月、寫入 {len(new_bars)} 根"
                f"（已過 {(time.monotonic() - t0) / 60:.0f} 分）")
        run[source] = per_source
        if stop_reason:
            log(f"  {source} 來源中停（{stop_reason['code']} {stop_reason['ym']}："
                f"{stop_reason['error']}）；已取得的資料照常落地，重跑續補。")

    below = sorted(c for c in codes
                   if c not in no_market and len(bars.load(c)) < TREND_GATE_SESSIONS)
    run["below_trend_gate"] = len(below)
    status = "failed" if total_written == 0 else ("partial" if run["errors"] else "ok")
    run.update(status=status, bars_added=total_written,
               finished_at=now_tpe().isoformat(),
               wall_secs=round(time.monotonic() - t0, 2))
    repo.save_run(run)
    log("NEX_RUN " + json.dumps({k: run[k] for k in
         ("run_id", "kind", "status", "bars_added", "below_trend_gate", "wall_secs")
         if k in run}, ensure_ascii=False))
    if below:
        log(f"  提醒：{len(below)} 檔日 K 未達 {TREND_GATE_SESSIONS} 個交易日"
            f"（趨勢預測仍為 null）：{', '.join(below[:10])}"
            + ("…" if len(below) > 10 else ""))
    return run


def run_recent(days: int, settings: Settings | None = None, twse_day=None, tpex_day=None,
               repo=None, bars=None, sleeper=time.sleep, now: dt.datetime | None = None,
               log=print) -> dict:
    """補最近 days 個日曆天（不含今天）：每個平日每市場一個請求；休市日來源回空表即略過。"""
    settings = settings or Settings.from_env()
    now = now or now_tpe()
    repo = repo or build_repo(settings)
    bars = bars or build_bars(settings)
    codes = load_watchlist(settings.watchlist_path)["unique_codes"]
    dates = [now.date() - dt.timedelta(days=n) for n in range(days, 0, -1)]
    dates = [f"{d:%Y%m%d}" for d in dates if d.weekday() < 5]
    today = date_str(now)
    run = {"run_id": f"{today}-backfill-{uuid.uuid4().hex[:8]}", "kind": "backfill",
           "date": today, "days": days, "started_at": now.isoformat(), "errors": []}
    t0 = time.monotonic()
    new_bars: dict[str, list[dict]] = {}
    for source, fetch in (("twse", twse_day or daily_quotes.fetch_twse),
                          ("tpex", tpex_day or daily_quotes.fetch_tpex)):
        for i, date in enumerate(dates):
            if i:
                sleeper(max(settings.backfill_pause, 3.0))
            try:
                rows = fetch(date)
            except HttpError as e:   # adapter 已重試過：停止該來源，已取得的照常寫入
                run["errors"].append({"step": source, "date": date, "status": e.status, "error": str(e)})
                log(f"  {source} {date} 失敗 → 停止該來源：{e}")
                break
            got = 0
            for code in codes:
                b = rows.get(code)
                if b and b["date"] == date and b["close"] is not None:
                    new_bars.setdefault(code, []).append(
                        {k: b[k] for k in ("date", "open", "high", "low", "close", "volume")})
                    got += 1
            log(f"  {source} {date}：{got} 檔" + ("（休市或無資料）" if not rows else ""))
    log(f"  寫入 {len(codes)} 檔日 K…")
    counts = {}
    for i, code in enumerate(codes, start=1):   # 每檔只讀一次；內容沒變就不重寫
        items = new_bars.get(code)
        counts[code] = bars.append_many(code, items) if items else len(bars.load(code))
        if i % 10 == 0 or i == len(codes):
            log(f"  [{i}/{len(codes)}] 已處理（已過 {time.monotonic() - t0:.0f} 秒）")
    written = sum(len(v) for v in new_bars.values())
    below = [c for c in codes if counts[c] < TREND_GATE_SESSIONS]
    run.update(status="failed" if not written else ("partial" if run["errors"] else "ok"),
               bars_added=written, codes=len(new_bars), below_trend_gate=len(below),
               min_bars=min(counts.values()), finished_at=now_tpe().isoformat(),
               wall_secs=round(time.monotonic() - t0, 2))
    repo.save_run(run)
    log("NEX_RUN " + json.dumps({k: run[k] for k in (
        "run_id", "kind", "status", "bars_added", "codes", "below_trend_gate", "min_bars",
        "wall_secs")}, ensure_ascii=False))
    if below:
        log(f"  歷史不足 {TREND_GATE_SESSIONS} 天、仍需完整回補：{', '.join(below)}")
    return run


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="歷史日 K 回補")
    ap.add_argument("--days", type=int, choices=range(1, 32), metavar="1-31",
                    help="只補最近幾個日曆天（快速；不含今天）")
    args = ap.parse_args(argv)
    return exit_code((run_recent(args.days) if args.days else run_backfill())["status"])


if __name__ == "__main__":
    sys.exit(main())
