"""snapshot_job 端到端（假 MIS、本地儲存）：§5.4 全流程與驗收重點。"""
import datetime as dt

from nextick.jobs.snapshot_job import (attach_themes, build_quotes, exit_code,
                                       has_failed_batch, is_trading_day, run_snapshot)
from nextick.storage.local_repo import LocalRepo
from nextick.util import TPE

from fakes import NOW, FakeMisAdapter

TRADING_DATE = "20261215"


def make_adapter(market_map, **kw):
    return FakeMisAdapter(market_map, TRADING_DATE, **kw)


class TestTradingDay:
    def test_majority_today_is_trading(self):
        items = [{"c": str(i), "d": TRADING_DATE} for i in range(60)] + \
                [{"c": "x", "d": "20261214"} for i in range(40)]
        assert is_trading_day(items, TRADING_DATE)

    def test_majority_stale_means_closed(self):
        items = [{"c": str(i), "d": "20261214"} for i in range(60)] + \
                [{"c": "x", "d": TRADING_DATE} for i in range(40)]
        assert not is_trading_day(items, TRADING_DATE)

    def test_no_dates_means_closed(self):
        assert not is_trading_day([{"c": "2330"}], TRADING_DATE)


class TestBuildQuotes:
    def test_stale_when_item_has_no_price(self):
        items = [{"c": "2330", "n": "台積電", "ex": "tse", "z": "-", "pz": "-",
                  "b": "-", "a": "-", "y": "-", "d": TRADING_DATE, "t": "10:30:00"}]
        prev = {"2330": {"price": 600.0, "price_kind": "last", "name": "台積電",
                         "market": "tse", "data_time": "2026-12-15T10:00:00+08:00",
                         "last_trade_price": 600.0, "change_pct": 1.0}}
        quotes = build_quotes(["2330"], items, prev, NOW)
        q = quotes["2330"]
        assert q["price_kind"] == "stale" and q["price"] == 600.0
        assert q["last_trade_price"] == 600.0  # 跨快照保留
        assert q["data_time"] == "2026-12-15T10:00:00+08:00"

    def test_missing_code_without_prev_is_placeholder(self):
        quotes = build_quotes(["9999"], [], {}, NOW)
        q = quotes["9999"]
        assert q["price"] is None and q["price_kind"] is None and q["source"] == "missing"

    def test_attach_themes_multi_membership(self, watchlist):
        quotes = {"2330": {"code": "2330"}, "0056": {"code": "0056"}}
        attach_themes(quotes, watchlist)
        assert "chips" in quotes["2330"]["themes"]
        assert "optical_cpo" in quotes["2330"]["themes"]
        assert quotes["0056"]["themes"] == ["high_dividend_etf"]


class TestRunSnapshot:
    def test_ok_round_full_watchlist(self, settings, market_map, watchlist):
        repo = LocalRepo(settings.data_dir)
        ad = make_adapter(market_map, no_trade={"6590"}, one_side={"1789"})
        run = run_snapshot(settings, adapter=ad, repo=repo, now=NOW, log=lambda *_: None)
        assert run["status"] == "ok"
        assert run["resolved"] == len(watchlist["unique_codes"])
        assert run["priced"] == len(watchlist["unique_codes"])  # 無成交者走 mid/單邊報價
        kinds = run["price_kinds"]
        assert kinds.get("last", 0) > 0 and kinds.get("mid_quote", 0) == 1 and kinds.get("one_side_quote", 0) == 1

        latest = repo.get_latest()
        assert latest["date"] == TRADING_DATE and latest["slot"] == "1030"
        assert len(latest["quotes"]) == len(watchlist["unique_codes"])
        assert len(latest["themes"]) == 15
        for q in latest["quotes"].values():
            assert q["price_kind"] is not None or q["price"] is None  # 每檔都帶 price_kind（規則 4）
            assert "themes" in q

        sec = repo.load_securities()
        assert set(sec) == set(watchlist["unique_codes"])
        assert sec["2330"]["market"] == "tse" and sec["3081"]["market"] == "otc"
        assert sec["2330"]["name"] == "測試2330"
        runs = repo.list_runs()
        assert len(runs) == 1 and runs[0]["status"] == "ok"
        assert (settings.data_dir / "snapshots" / TRADING_DATE / "1030.json").exists()

    def test_closed_day_skips_and_writes_nothing(self, settings, market_map):
        repo = LocalRepo(settings.data_dir)
        ad = FakeMisAdapter(market_map, "20261214")
        run = run_snapshot(settings, adapter=ad, repo=repo, now=NOW, log=lambda *_: None)
        assert run["status"] == "skipped_closed"
        assert repo.get_latest() is None
        assert repo.list_runs()[0]["status"] == "skipped_closed"

    def test_blocked_keeps_previous_latest(self, settings, market_map):
        repo = LocalRepo(settings.data_dir)
        ok_run = run_snapshot(settings, adapter=make_adapter(market_map), repo=repo,
                              now=NOW, log=lambda *_: None)
        assert ok_run["status"] == "ok"
        before = repo.get_latest()
        later = NOW + dt.timedelta(minutes=30)
        ad = make_adapter(market_map, block_on_batches={2})  # 第一批成功、第二批被擋
        run = run_snapshot(settings, adapter=ad, repo=repo, now=later, log=lambda *_: None)
        assert run["status"] == "blocked" and run["mis_blocked"] == 1
        assert repo.get_latest() == before  # 保留上一筆（不覆蓋、不捏造）
        assert repo.list_runs()[0]["status"] == "blocked"

    def test_stale_carry_across_rounds(self, settings, market_map):
        repo = LocalRepo(settings.data_dir)
        run1 = run_snapshot(settings, adapter=make_adapter(market_map), repo=repo,
                            now=NOW, log=lambda *_: None)
        q1 = repo.get_latest()["quotes"]["2330"]
        later = NOW + dt.timedelta(minutes=30)
        ad = make_adapter(market_map, dead={"2330"})  # 這輪 2330 完全沒報價
        run2 = run_snapshot(settings, adapter=ad, repo=repo, now=later, log=lambda *_: None)
        assert run2["status"] == "ok"
        q2 = repo.get_latest()["quotes"]["2330"]
        assert q2["price_kind"] == "stale"
        assert q2["price"] == q1["price"]
        assert q2["data_time"] == q1["data_time"]
        assert q2["last_trade_price"] == q1["price"]  # 上一輪成交價保留
        assert repo.get_latest()["slot"] == "1100"

    def test_missing_code_shows_placeholder_first_run(self, settings, market_map):
        repo = LocalRepo(settings.data_dir)
        ad = make_adapter(market_map, missing={"2330"})
        run = run_snapshot(settings, adapter=ad, repo=repo, now=NOW, log=lambda *_: None)
        assert run["status"] == "ok"
        q = repo.get_latest()["quotes"]["2330"]
        assert q["price"] is None and q["source"] == "missing"  # 前端顯示「待補」（NFR-03）

    def test_new_code_resolves_market_once(self, settings, market_map):
        repo = LocalRepo(settings.data_dir)
        # 第一輪：securities 空 → 走 resolve（fake 的 market map）
        run = run_snapshot(settings, adapter=make_adapter(market_map), repo=repo,
                           now=NOW, log=lambda *_: None)
        assert run["status"] == "ok"
        assert repo.load_securities()["8033"]["market"] == "otc"
        # 第二輪：securities 已有 market → 不應再呼叫 resolve
        ad = make_adapter(market_map)
        run2 = run_snapshot(settings, adapter=ad, repo=repo,
                            now=NOW + dt.timedelta(minutes=30), log=lambda *_: None)
        assert run2["status"] == "ok"
        assert ad.resolve_calls == 0


class TestPartialAndFailed:
    """§4.2／§5.4：抓取失敗不可當休市；批失敗 → partial；零筆有效資料 → failed。"""

    def test_first_batch_fail_is_partial_not_closed(self, settings, market_map, watchlist):
        """第一批（40 檔）重試後仍逾時、其餘批有今日資料 → partial，不可誤判休市。"""
        repo = LocalRepo(settings.data_dir)
        ad = make_adapter(market_map, fail_batches={1})
        run = run_snapshot(settings, adapter=ad, repo=repo, now=NOW, log=lambda *_: None)
        assert run["status"] == "partial"
        assert run["resolved"] == len(watchlist["unique_codes"]) - 40
        assert exit_code(run["status"]) != 0
        assert any(e.get("step") == "mis" for e in run["errors"])  # 失敗批留在 errors
        latest = repo.get_latest()  # 有資料的批仍寫入
        assert latest is not None
        missing = [q for q in latest["quotes"].values() if q.get("source") == "missing"]
        assert len(missing) == 40  # 失敗批首輪無前筆 → 待補（NFR-03）

    def test_partial_carries_stale_from_prev_round(self, settings, market_map, watchlist):
        """前輪 ok、本輪第二批失敗 → partial，該批標的沿用上一筆（stale、延遲）。"""
        repo = LocalRepo(settings.data_dir)
        run1 = run_snapshot(settings, adapter=make_adapter(market_map), repo=repo,
                            now=NOW, log=lambda *_: None)
        assert run1["status"] == "ok"
        prev = repo.get_latest()
        later = NOW + dt.timedelta(minutes=30)
        ad = make_adapter(market_map, fail_batches={2})
        run2 = run_snapshot(settings, adapter=ad, repo=repo, now=later, log=lambda *_: None)
        assert run2["status"] == "partial"
        assert run2["resolved"] == len(watchlist["unique_codes"]) - 40
        q = repo.get_latest()["quotes"][watchlist["unique_codes"][40]]
        prev_q = prev["quotes"][watchlist["unique_codes"][40]]
        assert q["price_kind"] == "stale" and q["price"] == prev_q["price"]
        assert q["data_time"] == prev_q["data_time"]  # 顯示資料時間（規則 3）

    def test_all_batches_fail_is_failed(self, settings, market_map):
        """全部批次重試後仍失敗 → failed（非 skipped_closed）、結束碼非 0、不寫快照。"""
        repo = LocalRepo(settings.data_dir)
        ad = make_adapter(market_map, fail_batches={1, 2, 3})
        run = run_snapshot(settings, adapter=ad, repo=repo, now=NOW, log=lambda *_: None)
        assert run["status"] == "failed"
        assert run["resolved"] == 0 and run["priced"] == 0
        assert exit_code(run["status"]) != 0
        assert repo.get_latest() is None  # 不寫快照（不捏造）
        assert repo.list_runs()[0]["status"] == "failed"

    def test_zero_valid_data_is_failed_not_closed(self, settings, market_map):
        """有 HTTP 回應但全無資料日期（零筆有效資料）→ failed，不是休市（§4.2）。"""
        repo = LocalRepo(settings.data_dir)
        ad = make_adapter(market_map)
        ad.fetch_channels = lambda channels: (
            [{"c": "2330", "n": "無日期", "ex": "tse", "z": "100"}],
            [{"size": len(channels), "secs": 0.01, "got": 1, "rtcode": "0000",
              "attempt": 1, "status": 200}])
        run = run_snapshot(settings, adapter=ad, repo=repo, now=NOW, log=lambda *_: None)
        assert run["status"] == "failed"
        assert repo.get_latest() is None

    def test_retry_succeeded_is_ok_not_partial(self, settings, market_map, watchlist):
        """回歸（2026-12-24 0930/1030）：第 1 次逾時但第 2 次重試成功且 101 檔全得 → ok（非 partial）。"""
        repo = LocalRepo(settings.data_dir)
        ad = make_adapter(market_map, retry_ok_batches={1, 2})
        run = run_snapshot(settings, adapter=ad, repo=repo, now=NOW, log=lambda *_: None)
        assert run["status"] == "ok"
        assert run["resolved"] == len(watchlist["unique_codes"])
        assert exit_code(run["status"]) == 0
        # 第一次失敗仍保留在 batches 供診斷追蹤
        assert any(b.get("attempt") == 1 and b.get("error") for b in run["batches"])
        assert any(b.get("attempt") == 2 and b.get("status") == 200 for b in run["batches"])

    def test_retry_ok_and_another_batch_failed_is_partial(self, settings, market_map, watchlist):
        """回歸（2026-12-24 1300）：第 3 批重試成功但第 2 批重試後仍失敗 → partial。"""
        repo = LocalRepo(settings.data_dir)
        ad = make_adapter(market_map, fail_batches={2}, retry_ok_batches={3})
        run = run_snapshot(settings, adapter=ad, repo=repo, now=NOW, log=lambda *_: None)
        assert run["status"] == "partial"
        assert run["resolved"] == len(watchlist["unique_codes"]) - 40
        assert exit_code(run["status"]) != 0

    def test_has_failed_batch_cases(self):
        # 空／全成功
        assert not has_failed_batch([])
        assert not has_failed_batch([{"attempt": 1, "status": 200}])
        # 第 1 次失敗、第 2 次成功（單批／多批）
        assert not has_failed_batch([
            {"attempt": 1, "status": 0, "error": "Timeout"},
            {"attempt": 2, "status": 200},
            {"attempt": 1, "status": 0, "error": "Timeout"},
            {"attempt": 2, "status": 200},
        ])
        # 第 1、2 次皆失敗（非最後一批）
        assert has_failed_batch([
            {"attempt": 1, "status": 0, "error": "Timeout"},
            {"attempt": 2, "status": 0, "error": "Timeout"},
            {"attempt": 1, "status": 200},
        ])
        # 最後一批重試後仍失敗
        assert has_failed_batch([
            {"attempt": 1, "status": 200},
            {"attempt": 1, "status": 0, "error": "Timeout"},
            {"attempt": 2, "status": 0, "error": "Timeout"},
        ])
        # retries=0 單次失敗無重試
        assert has_failed_batch([
            {"attempt": 1, "status": 0, "error": "Timeout"},
            {"attempt": 1, "status": 200},
        ])

    def test_warm_failure_logged_in_errors_without_crashing(self, settings, market_map):
        """warm() 重試後仍失敗（回 False）時記錄 mis_warm，不中斷抓取。"""
        repo = LocalRepo(settings.data_dir)
        ad = make_adapter(market_map)
        ad.warm = lambda: False
        run = run_snapshot(settings, adapter=ad, repo=repo, now=NOW, log=lambda *_: None)
        assert run["status"] == "ok"
        assert any(e.get("step") == "mis_warm" for e in run["errors"])

    def test_exit_code_only_ok_and_closed_are_zero(self):
        assert exit_code("ok") == 0 and exit_code("skipped_closed") == 0
        for s in ("partial", "failed", "blocked"):
            assert exit_code(s) != 0


class TestAlertEvaluation:
    """FR-08：snapshot 盤中警示（同一規則同日僅首次觸發）。"""

    def test_price_alert_triggers_once_per_day(self, settings, market_map):
        repo = LocalRepo(settings.data_dir)
        repo.save_rule({"id": "r1", "code": "2330", "kind": "price_above",
                        "value": 1, "active": True})
        run1 = run_snapshot(settings, adapter=make_adapter(market_map), repo=repo,
                            now=NOW, log=lambda *_: None)
        assert run1.get("alerts") == 1
        events = repo.load_events(TRADING_DATE)
        assert len(events) == 1 and events[0]["code"] == "2330"
        assert "2330" in events[0]["message"]

        later = NOW + dt.timedelta(minutes=30)
        run2 = run_snapshot(settings, adapter=make_adapter(market_map), repo=repo,
                            now=later, log=lambda *_: None)
        assert run2.get("alerts", 0) == 0  # 同日去重
        assert len(repo.load_events(TRADING_DATE)) == 1

    def test_no_trigger_for_unknown_or_stale(self, settings, market_map):
        repo = LocalRepo(settings.data_dir)
        repo.save_rule({"id": "r2", "code": "9999", "kind": "price_above",
                        "value": 1, "active": True})  # 不在清單 → 無報價
        repo.save_rule({"id": "r3", "code": "2330", "kind": "price_above",
                        "value": 99999, "active": True})  # 門檻不會到
        run = run_snapshot(settings, adapter=make_adapter(market_map), repo=repo,
                           now=NOW, log=lambda *_: None)
        assert run.get("alerts", 0) == 0
        assert repo.load_events(TRADING_DATE) == []


class TestVolumeSpike:
    """FR-07：量能異常（近 20 日同時點平均，≥2 倍標記）。"""

    @staticmethod
    def _weekdays_before(anchor: str, n: int) -> list[str]:
        d = dt.datetime.strptime(anchor, "%Y%m%d").date()
        out = []
        while len(out) < n:
            d -= dt.timedelta(days=1)
            if d.weekday() < 5:
                out.append(d.strftime("%Y%m%d"))
        return out

    def _seed_past(self, repo, codes, days, cum_fn):
        for d in days:
            repo.save_snapshot(d, "1030", {"date": d, "slot": "1030",
                                           "quotes": {c: {"cum_volume_lots": cum_fn(c)}
                                                      for c in codes}})

    def test_spike_flagged_against_baseline(self, settings, market_map):
        repo = LocalRepo(settings.data_dir)
        order = sorted(market_map)
        today_v = lambda c: 1000 + order.index(c)   # FakeMisAdapter 的 v
        days = self._weekdays_before(TRADING_DATE, 20)
        self._seed_past(repo, market_map, days,
                        lambda c: today_v(c) / 2.5 if c == "2330" else today_v(c))
        run = run_snapshot(settings, adapter=make_adapter(market_map), repo=repo,
                           now=NOW, log=lambda *_: None)
        assert run["status"] == "ok" and run["vol_spikes"] == 1
        base = repo.load_volume_baseline(TRADING_DATE)
        assert base["ready"] is True and base["slot_days"]["1030"] == 20
        q = repo.get_latest()["quotes"]
        assert q["2330"]["vol_ratio"] == 2.5 and q["2330"]["vol_spike"] is True
        assert q["3081"]["vol_ratio"] == 1.0 and "vol_spike" not in q["3081"]

    def test_rampup_writes_not_ready_marker(self, settings, market_map):
        repo = LocalRepo(settings.data_dir)
        self._seed_past(repo, market_map, self._weekdays_before(TRADING_DATE, 5),
                        lambda c: 100)
        run = run_snapshot(settings, adapter=make_adapter(market_map), repo=repo,
                           now=NOW, log=lambda *_: None)
        assert run["vol_spikes"] == 0                             # 未啟用（<20 日）
        base = repo.load_volume_baseline(TRADING_DATE)
        assert base["ready"] is False and base["days_found"] == 5
        assert "vol_ratio" not in repo.get_latest()["quotes"]["2330"]

    def test_inactive_rule_skipped(self, settings, market_map):
        repo = LocalRepo(settings.data_dir)
        repo.save_rule({"id": "r4", "code": "2330", "kind": "price_above",
                        "value": 1, "active": False})
        run = run_snapshot(settings, adapter=make_adapter(market_map), repo=repo,
                           now=NOW, log=lambda *_: None)
        assert run.get("alerts", 0) == 0


def test_run_after_official_close_keeps_it(settings, market_map):
    """盤後部署會試跑一次：官方收盤已套用時不可被盤中報價蓋掉，也不必再打擾來源。"""
    repo = LocalRepo(settings.data_dir)
    run_snapshot(settings, adapter=FakeMisAdapter(market_map, "20261215"), repo=repo, now=NOW, log=lambda *_: None)
    latest = repo.get_latest()
    latest["quotes"]["2330"].update(price=123.5, price_kind="official_close")
    latest["eod"] = {"date": "20261215"}
    repo.save_latest(latest)

    class NoFetch:
        def __getattr__(self, name):
            raise AssertionError(f"不該呼叫來源：{name}")

    run = run_snapshot(settings, adapter=NoFetch(), repo=repo, now=NOW.replace(hour=20), log=lambda *_: None)
    assert run["status"] == "skipped_closed" and exit_code(run["status"]) == 0
    assert repo.get_latest() == latest
    # 隔天照常抓
    nxt = NOW + dt.timedelta(days=1)
    run = run_snapshot(settings, adapter=FakeMisAdapter(market_map, "20261216"), repo=repo, now=nxt, log=lambda *_: None)
    assert run["status"] == "ok" and repo.get_latest()["date"] == "20261216"
