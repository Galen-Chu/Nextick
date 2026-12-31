"""snapshot_job（§5.4，盤中每 30 分鐘一次）：

1. 讀 securities，新代號先解析市場別（§4.1）
2. 抓完全部批次後判斷交易日（§4.2：多數標的 d != 今天 → 休市 skipped_closed；
   零筆有效資料 → failed，不可當休市）
3. 依 §4.3 計算顯示價；last_trade_price 只在 z 有值時更新、跨快照保留
4. 計算題材強弱（等權平均），寫入 Firestore／本地
5. 量能異常標記（FR-07）：當時點累計量 ÷ 近 20 個交易日同時點平均，≥2 倍標
   vol_spike（基準每日第一輪計算一次存 volume_baselines/{date}；歷史 <20 日
   存未就緒標記；best-effort 不影響本輪狀態）
6. 寫執行紀錄（§5.4）：任一批重試後仍失敗 → partial；任一批 403/429 → blocked、
   保留上一筆快照（規則 5）

執行：python -m nextick.jobs.snapshot_job
"""
from __future__ import annotations

import datetime as dt
import json
import sys
import time
import uuid
from pathlib import Path

from nextick.adapters.base import MisBlocked
from nextick.adapters.mis import MisAdapter
from nextick.domain.alerts import SNAPSHOT_KINDS, evaluate_snapshot_rule, triggered_event
from nextick.domain.pricing import carry_stale, merge_last_trade, parse_mis_item
from nextick.domain.themes import theme_strengths
from nextick.domain.volume import attach_volume_flags, build_baseline, collect_past_day_dates
from nextick.settings import Settings, build_repo
from nextick.util import date_str, in_market_hours, now_tpe, slot_str


def load_watchlist(path: Path | str) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def is_trading_day(items: list[dict], today: str) -> bool:
    """§4.2：多數標的的 d（YYYYMMDD）不等於今天 → 休市。"""
    dated = [m for m in items if m.get("d")]
    if not dated:
        return False
    same = sum(1 for m in dated if m["d"] == today)
    return same * 2 > len(dated)


def build_quotes(codes: list[str], items: list[dict], prev_quotes: dict[str, dict],
                 now: dt.datetime) -> dict[str, dict]:
    """items（MIS 原始）→ 全清單報價。本輪沒價的沿用上一筆標 stale（§4.3 規則 5）。"""
    by_code = {m.get("c"): m for m in items if m.get("c")}
    quotes: dict[str, dict] = {}
    for code in codes:
        m = by_code.get(code)
        prev = prev_quotes.get(code)
        if m is not None:
            q = parse_mis_item(m, now)
            q = merge_last_trade(prev, q)
            if q["price"] is None and prev and prev.get("price") is not None:
                stale = carry_stale(prev)
                stale["name"] = q.get("name") or prev.get("name")
                stale["market"] = q.get("market") or prev.get("market")
                q = merge_last_trade(prev, stale)
            elif q["name"] is None and prev:
                q["name"] = prev.get("name")
        elif prev:
            q = carry_stale(prev)
        else:
            q = {"code": code, "name": None, "market": None, "price": None, "price_kind": None,
                 "last_trade_price": None, "prev_close": None, "change_pct": None,
                 "cum_volume_lots": None, "data_time": None, "source": "missing"}
        quotes[code] = q
    return quotes


def attach_themes(quotes: dict[str, dict], watchlist: dict) -> None:
    code_themes: dict[str, list[str]] = {c: [] for c in quotes}
    for t in watchlist["themes"]:
        for c in t["codes"]:
            if c in code_themes:
                code_themes[c].append(t["id"])
    for code, q in quotes.items():
        q["themes"] = code_themes.get(code, [])


def changed_securities(codes: list[str], items: list[dict], securities: dict[str, dict],
                       today: str) -> dict[str, dict]:
    """有變動才寫（§5.3）：名稱／市場別／active／最後出現日。名稱取自 MIS n（地雷 4）。"""
    by_code = {m.get("c"): m for m in items if m.get("c")}
    changed: dict[str, dict] = {}
    for code in codes:
        m = by_code.get(code)
        prev = securities.get(code) or {}
        if m is not None:
            new = {"market": m.get("ex") or prev.get("market"),
                   "name": m.get("n") or prev.get("name"),
                   "active": True,
                   "first_seen": prev.get("first_seen") or today,
                   "last_seen": today}
        else:
            new = {"market": prev.get("market"), "name": prev.get("name"),
                   "active": bool(prev), "first_seen": prev.get("first_seen"),
                   "last_seen": prev.get("last_seen")}
        if any(prev.get(k) != v for k, v in new.items()):
            changed[code] = new
    return changed


def has_failed_batch(meta: list[dict]) -> bool:
    """任一批重試後仍失敗才回 True；第 1 次失敗但重試成功者不算失敗（§5.4）。

    meta 紀錄每次嘗試；重試排在所有批次之後，所以用 batch 序號取每批的最後一次結果。
    沒有 batch 序號時依相鄰順序判斷：帶 error 且下一筆不是後續重試（attempt 未遞增）才算最終失敗。
    """
    if meta and all("batch" in b for b in meta):
        last = {b["batch"]: b for b in meta}
        return any(b.get("error") for b in last.values())
    for i, b in enumerate(meta):
        if not b.get("error"):
            continue
        nxt = meta[i + 1] if i + 1 < len(meta) else None
        if nxt is not None and nxt.get("attempt", 1) > b.get("attempt", 1):
            continue
        return True
    return False


def run_snapshot(settings: Settings | None = None, adapter: MisAdapter | None = None,
                 repo=None, now: dt.datetime | None = None, log=print) -> dict:
    settings = settings or Settings.from_env()
    now = now or now_tpe()
    watchlist = load_watchlist(settings.watchlist_path)
    codes = watchlist["unique_codes"]
    adapter = adapter or MisAdapter(batch=settings.mis_batch, pause=settings.mis_pause,
                                    retries=settings.mis_retries, timeout=settings.mis_timeout,
                                    budget=settings.mis_budget)
    repo = repo or build_repo(settings)

    date, slot = date_str(now), slot_str(now)
    run = {"run_id": f"{date}-{slot}-{uuid.uuid4().hex[:8]}", "kind": "snapshot",
           "date": date, "slot": slot, "started_at": now.isoformat(),
           "market_open": in_market_hours(now), "batches": [], "errors": []}

    def finish(**kw) -> dict:
        run.update(kw)
        run["finished_at"] = now_tpe().isoformat()
        run["wall_secs"] = round(time.monotonic() - t0, 2)
        repo.save_run(run)
        log("NEX_RUN " + json.dumps({k: run[k] for k in
             ("run_id", "kind", "date", "slot", "status", "wall_secs", "resolved",
              "priced", "price_kinds", "mis_blocked") if k in run}, ensure_ascii=False))
        return run

    t0 = time.monotonic()
    prev_latest = repo.get_latest()
    if ((prev_latest or {}).get("eod") or {}).get("date") == date:
        # 盤後才部署時會試跑一次：不可把官方收盤換回盤中報價，也不必再打擾來源
        log("  今日官方收盤已套用 → 不再抓盤中報價，本輪結束")
        return finish(status="skipped_closed", resolved=0, priced=0, mis_blocked=0)
    try:
        if adapter.warm() is False:
            err = getattr(getattr(adapter, "fetcher", None), "last_warm_error", None) or "warm failed"
            log(f"  ⚠ MIS 首頁預熱失敗（{err}），無 cookie 繼續抓取")
            run["errors"].append({"step": "mis_warm", "error": err})
        securities = repo.load_securities()
        unknown = [c for c in codes if (securities.get(c) or {}).get("market") not in ("tse", "otc")]
        if unknown:
            found, unresolved, resolve_errors = adapter.resolve_markets(unknown)
            run["errors"].extend(resolve_errors)
            for c, ex in found.items():
                securities.setdefault(c, {})["market"] = ex
            if unresolved:
                log(f"  查無市場別 {len(unresolved)} 檔（先以 tse 嘗試）：{', '.join(unresolved)}")
                for c in unresolved:
                    securities.setdefault(c, {})["market"] = "tse"

        prev_quotes = (prev_latest or {}).get("quotes", {})
        channels = [f"{(securities.get(c) or {}).get('market', 'tse')}_{c}.tw" for c in codes]

        # 先抓完全部批次，再以所有回應判斷交易日（§4.2、地雷 9）
        items, meta = adapter.fetch_channels(channels)
    except MisBlocked as e:
        log(f"  ✗ {e}；保留上一筆快照（標「延遲」）")
        return finish(status="blocked", resolved=0, priced=0, mis_blocked=1,
                      errors=run["errors"] + [{"step": "mis", "status": e.status, "error": str(e)}])

    resolved = len({m.get("c") for m in items if m.get("c")})
    if not any(m.get("d") for m in items):
        log("  一筆有效資料都沒抓到 → failed（不是休市，§4.2）")
        return finish(status="failed", resolved=resolved, priced=0,
                      batches=meta, mis_blocked=0)
    if not is_trading_day(items, date):
        log(f"  多數標的資料日期非今日（{date}）→ 休市，本輪結束")
        return finish(status="skipped_closed", resolved=resolved, priced=0,
                      batches=meta, mis_blocked=0)

    quotes = build_quotes(codes, items, prev_quotes, now)
    attach_themes(quotes, watchlist)
    themes = theme_strengths(quotes, watchlist)

    # 量能異常（FR-07）：基準每日只算一次（第一輪），之後各輪讀同一份文件；
    # 歷史 <20 交易日 → 存未就緒標記本日不再重試。best-effort，不影響本輪狀態。
    vol_spikes = 0
    try:
        baseline = repo.load_volume_baseline(date)
        if baseline is None and len(repo.load_day_slots(date)) <= 1:
            past = collect_past_day_dates(repo, date)
            day_slots = {d: repo.load_day_slots(d) for d in past}
            baseline = build_baseline(day_slots)
            if baseline is None:
                baseline = {"ready": False, "days_found": len(past),
                            "generated_at": now.isoformat()}
            repo.save_volume_baseline(date, baseline)
        vol_spikes = attach_volume_flags(quotes, baseline, slot)
    except Exception as e:  # 儲存層失敗不讓快照失敗（規則 3：沒有比值就沒有）
        run["errors"].append({"step": "volume_baseline", "error": str(e)})

    priced = sum(1 for q in quotes.values() if q.get("price") is not None)
    kinds: dict[str, int] = {}
    for q in quotes.values():
        if q.get("price") is not None:
            k = q.get("price_kind") or "?"
            kinds[k] = kinds.get(k, 0) + 1

    doc = {"date": date, "slot": slot, "generated_at": now.isoformat(),
           "market_open": run["market_open"], "run_id": run["run_id"],
           "quotes": quotes, "themes": themes}
    repo.save_snapshot_and_latest(date, slot, doc)
    repo.save_securities(changed_securities(codes, items, securities, date))
    repo.save_themes_if_absent(watchlist)
    run["errors"].extend([{"step": "mis", **{k: b[k] for k in ("status", "error") if k in b}}
                          for b in meta if b.get("error")])
    batch_failed = has_failed_batch(meta)

    # 警示評估（FR-08；同一規則同日僅首次觸發——stale／待補不觸發，規則 3）
    rules = [r for r in repo.load_rules()
             if r.get("kind") in SNAPSHOT_KINDS and r.get("active", True)]
    events = []
    if rules:
        already = {e["id"] for e in repo.load_events(date)}
        for rule in rules:
            q = quotes.get(rule.get("code") or "")
            if q and evaluate_snapshot_rule(rule, q):
                value = q.get("price") if rule["kind"].startswith("price") else q.get("change_pct")
                ev = triggered_event(rule, rule["code"], q.get("name"), value,
                                     now.isoformat(), slot)
                if ev["id"] not in already:
                    events.append(ev)
        repo.append_events(date, events)
        if events:
            run["alerts"] = len(events)
            for ev in events:
                log(f"  ⚠ {ev['message']}")

    return finish(status="partial" if batch_failed else "ok", resolved=resolved,
                  priced=priced, price_kinds=kinds, mis_blocked=0, batches=meta,
                  vol_spikes=vol_spikes)


def exit_code(status: str) -> int:
    """§5.4：只有 ok、skipped_closed 結束碼為 0（失敗要被看見）。"""
    return 0 if status in ("ok", "skipped_closed") else 1


def main() -> int:
    return exit_code(run_snapshot()["status"])


if __name__ == "__main__":
    sys.exit(main())
