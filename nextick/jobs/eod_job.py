"""eod_job（§5.4，16:30，盤後）：

1. 官方收盤覆蓋：抓證交所／櫃買指定日期的全市場收盤（§4.4，`adapters/daily_quotes.py`），把 latest 的顯示價覆蓋為
   `official_close`（§4.3 盤後列）；`last_trade_price` 不動。
2. 日 K 追加到 bars/daily/{code}.json（GCS／local，冪等）。
3. 代號核對：觀察清單不在兩份清單 → `securities.active=false`（不自動替換代號）；
   來源失敗的市場不據此判失效（規則 3：不捏造）。
4. 日線指標＋RSI(14)寫入 `indicators/{YYYYMMDD}`；基準模型（六票趨勢 × KD 時機）
   每日預測寫入 `predictions/{YYYYMMDD}`（§11 裁決提前；趨勢需 ≥65 個交易日 bars，
   上線初期 direction 為 null——honest，不捏造）。
5. 題材摘要寫 `reports/{YYYYMMDD}`（FR-12：Gemini 優先、缺 key／失敗退確定性樣板；
   以官方收盤重算的題材強弱為本），並附 TASK-Schedule 日報的 Drive 連結（FR-11：
   有設定 NEXTICK_DRIVE_FOLDER_ID 時取資料夾內最近檔案；失敗只記錄、不加連結）。
   基本面寫 `fundamentals/{YYYYMMDD}`（FR-13：上市估值 BWIBBU_ALL＋上櫃估值 peratio
   ＋上市／上櫃月營收 t187ap05，四來源各自 best-effort，不影響狀態）。
6. 大盤與籌碼（§5.7 引用清單）：加權指數日 K／32 類股／三大法人／融資融券／
   外資期貨淨 OI／Put-Call 比／漲跌家數 → `market/*.json`（GCS／local；
   `jobs/market_update.py`，全部 best-effort 不影響狀態）。
   步驟 6 實際先於 5 執行——大盤／籌碼事實（facts）會納入當日摘要。

交易日判斷：以「今日有快照」為準——latest 日期非今日 → `skipped_closed`
（當日 snapshot 全失敗也會走到這裡，失敗已在 system_runs 留痕，fail-visible）。
來源日期核對（§10 地雷 14）：每列的資料日期必須是今天才算「官方收盤」。來源還沒出版
今天的檔案時，舊資料只補進它自己日期的日 K，不覆蓋顯示價、不產生今日預測。
狀態：`ok`（兩來源成功且有官方收盤）、`partial`（一個來源失敗或尚未出版）、`failed`
（兩來源皆失敗、或一筆官方收盤都沒有）、`skipped_closed`。結束碼同 §5.4。

執行：python -m nextick.jobs.eod_job
"""
from __future__ import annotations

import datetime as dt
import json
import sys
import time
import uuid
from functools import partial

from nextick.adapters import daily_quotes, tpex_openapi, twse_openapi
from nextick.adapters.base import HttpError
from nextick.adapters.google_drive import default_token, latest_report_link
from nextick.domain.alerts import EOD_KINDS, evaluate_eod_rule, triggered_event
from nextick.domain.fundamentals import merge_fundamentals
from nextick.domain.indicators import baseline_predict, daily_indicators
from nextick.domain.report import gemini_summary, template_summary
from nextick.domain.themes import theme_strengths
from nextick.jobs.snapshot_job import exit_code, load_watchlist
from nextick.settings import Settings, build_bars, build_repo
from nextick.util import date_str, now_tpe, slot_str


def run_eod(settings: Settings | None = None, twse_fetch=None, tpex_fetch=None,
            valuation_fetch=None, gemini_fn=None, repo=None, bars=None,
            tpex_valuation_fetch=None, revenue_fetch=None, revenue_otc_fetch=None,
            drive_fn=None, market_fn=None, now: dt.datetime | None = None,
            log=print) -> dict:
    settings = settings or Settings.from_env()
    now = now or now_tpe()
    date = date_str(now)
    twse_fetch = twse_fetch or partial(daily_quotes.fetch_twse, date)
    tpex_fetch = tpex_fetch or partial(daily_quotes.fetch_tpex, date)
    valuation_fetch = valuation_fetch or twse_openapi.fetch_valuation
    tpex_valuation_fetch = tpex_valuation_fetch or tpex_openapi.fetch_valuation
    revenue_fetch = revenue_fetch or twse_openapi.fetch_monthly_revenue
    revenue_otc_fetch = revenue_otc_fetch or tpex_openapi.fetch_monthly_revenue
    if drive_fn is None and settings.drive_folder_id:
        drive_fn = lambda: latest_report_link(   # noqa: E731 —— 保持簽名單純
            settings.drive_folder_id, default_token(settings.drive_impersonate))
    repo = repo or build_repo(settings)
    bars = bars or build_bars(settings)
    watchlist = load_watchlist(settings.watchlist_path)
    codes = watchlist["unique_codes"]

    run = {"run_id": f"{date}-eod-{uuid.uuid4().hex[:8]}", "kind": "eod",
           "date": date, "slot": slot_str(now), "started_at": now.isoformat(),
           "errors": []}

    def finish(**kw) -> dict:
        run.update(kw)
        run["finished_at"] = now_tpe().isoformat()
        run["wall_secs"] = round(time.monotonic() - t0, 2)
        repo.save_run(run)
        log("NEX_RUN " + json.dumps({k: run[k] for k in
             ("run_id", "kind", "date", "status", "wall_secs", "official", "bars",
              "inactive_count", "sources") if k in run}, ensure_ascii=False))
        return run

    t0 = time.monotonic()
    latest = repo.get_latest()
    if latest is None or latest.get("date") != date:
        log("  今日沒有快照（休市或 snapshot 全數失敗）→ 本輪結束")
        return finish(status="skipped_closed", official=0, bars=0, inactive_count=0)

    sources: dict[str, dict] = {}
    daily: dict[str, dict] = {}
    for name, fetch in (("twse", twse_fetch), ("tpex", tpex_fetch)):
        try:
            rows = fetch()
            if not rows:   # 不可當成「全部代號都不在清單上」
                sources[name] = {"ok": False, "codes": 0, "error": "今天的收盤尚未出版"}
                run["errors"].append({"step": name, "error": sources[name]["error"]})
                continue
            data_date = max((r["date"] for r in rows.values() if r.get("date")), default=None)
            sources[name] = {"ok": True, "codes": len(rows), "data_date": data_date}
            if data_date != date:
                sources[name]["stale"] = True
                run["errors"].append({"step": name, "error":
                                      f"來源資料日期為 {data_date or '不明'}，不是今天（{date}）→ 不當成今日收盤"})
            daily.update(rows)
        except HttpError as e:
            sources[name] = {"ok": False, "status": e.status, "error": str(e)}
            run["errors"].append({"step": name, "status": e.status, "error": str(e)})

    if not any(s.get("ok") for s in sources.values()):
        log("  兩個盤後來源都失敗 → failed")
        return finish(status="failed", official=0, bars=0, inactive_count=0, sources=sources)

    # 代號核對（§5.4）：來源失敗的市場跳過，不據此判失效
    securities = repo.load_securities()
    src_ok = {"tse": sources.get("twse", {}).get("ok", False),
              "otc": sources.get("tpex", {}).get("ok", False)}
    changed: dict[str, dict] = {}
    inactive: list[str] = []
    for code in codes:
        market = (securities.get(code) or {}).get("market") or "tse"
        if not src_ok.get(market, False):
            continue
        want = code in daily
        prev = securities.get(code) or {}
        if want != bool(prev.get("active", True)):
            changed[code] = {**prev, "active": want}
        if not want:
            inactive.append(code)
    if inactive:
        log(f"  代號核對：{len(inactive)} 檔不在盤後清單 → active=false（請人工確認）："
            + ", ".join(inactive))
    repo.save_securities(changed)

    # 官方收盤覆蓋（§4.3）：只改顯示價與 price_kind，last_trade_price 不動
    quotes = dict(latest.get("quotes") or {})
    official = 0
    for code, q in quotes.items():
        bar = daily.get(code)
        if bar and bar.get("date") == date and bar.get("close") is not None:
            q["price"] = bar["close"]
            q["price_kind"] = "official_close"
            prev_close = q.get("prev_close")
            if prev_close:
                q["change_pct"] = round((bar["close"] - prev_close) / prev_close * 100, 2)
            official += 1
    stale = any(s.get("stale") for s in sources.values())
    if official == 0 and not stale:
        run["errors"].append({"step": "eod", "error": "觀察清單一筆官方收盤都沒有"})
        return finish(status="failed", official=0, bars=0, inactive_count=len(inactive),
                      inactive=inactive, sources=sources)
    if official:
        latest = {**latest, "quotes": quotes,
                  "eod": {"date": date, "applied_at": now.isoformat(),
                          "official_count": official, "sources": sources}}
        repo.save_latest(latest)

    written = 0
    bars_ok = True
    for code in codes:
        bar = daily.get(code)
        if bar and bar.get("date") and bar.get("close") is not None:
            try:
                bars.append(code, {"date": bar["date"], "open": bar["open"], "high": bar["high"],
                                   "low": bar["low"], "close": bar["close"],
                                   "volume": bar["volume"]})
            except Exception as e:   # 儲存端問題（如無權限）每檔都會一樣：停止寫入並留下紀錄
                bars_ok = False
                run["errors"].append({"step": "bars", "code": code, "error": str(e)[:300]})
                log(f"  日 K 寫入失敗 → 略過指標與預測：{e}")
                break
            written += 1

    # 日線指標＋基準預測（§5.4 步驟 3–4；預測提前為 §11 2026-12-18 裁決）
    indicators_doc = {"date": date, "generated_at": now.isoformat(), "codes": {}}
    predictions_doc = {"date": date, "model": "baseline_v1",
                       "generated_at": now.isoformat(), "predictions": {}}
    ready = 0
    for code in codes if bars_ok else []:
        hist = bars.load(code)
        if not hist:
            continue
        indicators_doc["codes"][code] = {**daily_indicators(hist), "bar_date": hist[-1]["date"]}
        if hist[-1]["date"] != date:
            continue   # 還沒有今天的收盤：不能拿舊資料當今天的預測
        pred = baseline_predict(hist)
        predictions_doc["predictions"][code] = pred
        if pred.get("direction") is not None:
            ready += 1
    if bars_ok:
        repo.save_indicators(date, indicators_doc)
    if predictions_doc["predictions"]:
        repo.save_predictions(date, predictions_doc)

    # 警示評估（FR-08：RSI／KD 交叉等盤後種類）
    rules = [r for r in repo.load_rules()
             if r.get("kind") in EOD_KINDS and r.get("active", True)]
    events = []
    if rules:
        already = {e["id"] for e in repo.load_events(date)}
        names = {c: q.get("name") for c, q in (latest.get("quotes") or {}).items()}
        for rule in rules:
            ind = indicators_doc["codes"].get(rule.get("code") or "")
            if ind and ind["bar_date"] == date and evaluate_eod_rule(rule, ind):
                val = ((ind.get("rsi14") if rule["kind"].startswith("rsi")
                        else (ind.get("kd") or {}).get("k")))
                ev = triggered_event(rule, rule["code"], names.get(rule["code"]), val,
                                     now.isoformat(), "eod")
                if ev["id"] not in already:
                    events.append(ev)
        repo.append_events(date, events)
        if events:
            run["alerts"] = len(events)

    # 大盤與籌碼（步驟 6，提前於摘要執行——facts 餵給 Gemini／樣板）：best-effort
    if market_fn is None:
        from nextick.jobs.market_update import run_market_update
        twse_ok = sources["twse"].get("data_date") == date
        market_fn = partial(run_market_update, settings=settings, log=log,
                            twse_daily={c: b for c, b in daily.items() if b.get("date") == date}
                            if twse_ok else None)
    market_facts = None
    try:
        market = market_fn()
        run["market"] = {k: market.get(k) for k in
                         ("taiex_added", "sector_date", "chips_updated",
                          "leaders_map", "leader_bar_date") if k in market}
        for e in market.get("errors") or []:
            run["errors"].append({"step": f"market.{e.get('step')}",
                                  **{k: e[k] for k in ("status", "error") if k in e}})
        market_facts = market.get("facts")
    except Exception as e:
        run["errors"].append({"step": "market", "error": str(e)})

    # 題材摘要（FR-12）：以官方收盤重算強弱＋市場事實；Gemini 失敗一律退樣板
    themes = theme_strengths(quotes, watchlist)
    if gemini_fn is None and settings.gemini_key:
        gemini_fn = partial(gemini_summary, settings.gemini_key,
                            model=settings.gemini_model)
    report_model = "template"
    try:
        if gemini_fn is not None:
            summary = gemini_fn(themes, date, market_facts)
            report_model = "gemini"
        else:
            summary = template_summary(themes, date, market_facts)
    except Exception as e:
        run["errors"].append({"step": "report", "error": f"gemini 退回樣板：{e}"})
        summary = template_summary(themes, date, market_facts)
    # TASK-Schedule 日報連結（FR-11）：best-effort——失敗只記錄，摘要照存
    daily_report = None
    if drive_fn is not None:
        try:
            daily_report = drive_fn()
        except Exception as e:
            run["errors"].append({"step": "daily_report", "error": str(e)})
    report_doc = {"date": date, "generated_at": now.isoformat(),
                  "model": report_model, "summary": summary}
    if daily_report:
        report_doc["daily_report"] = daily_report
    repo.save_report(date, report_doc)

    # 基本面（FR-13）：四來源（上市估值／上櫃估值／上市月營收／上櫃月營收）
    # 各自 best-effort——單一來源失敗只記錄，其餘照存，不影響本輪狀態
    fund_maps: list[dict[str, dict]] = []
    for src_name, fn in (("fundamentals_twse", valuation_fetch),
                         ("fundamentals_tpex", tpex_valuation_fetch),
                         ("revenue_twse", revenue_fetch),
                         ("revenue_tpex", revenue_otc_fetch)):
        try:
            fund_maps.append(fn())
        except HttpError as e:
            run["errors"].append({"step": src_name, "status": e.status, "error": str(e)})
    merged = merge_fundamentals(codes, *fund_maps)
    if merged:
        repo.save_fundamentals(date, {"date": date, "generated_at": now.isoformat(),
                                      "codes": merged})

    if official == 0:
        status = "failed"
    elif stale or not bars_ok or any(not s.get("ok") for s in sources.values()):
        status = "partial"
    else:
        status = "ok"
    return finish(status=status, official=official, bars=written,
                  indicators=len(indicators_doc["codes"]), predictions_ready=ready,
                  inactive_count=len(inactive), inactive=inactive, sources=sources,
                  alerts=len(events), report=report_model, fundamentals=len(merged))


def main() -> int:
    return exit_code(run_eod()["status"])


if __name__ == "__main__":
    sys.exit(main())
