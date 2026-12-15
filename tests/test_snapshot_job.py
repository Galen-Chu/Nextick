"""snapshot_job 端到端（假 MIS、本地儲存）：§5.4 全流程與驗收重點。"""
import datetime as dt

from nextick.jobs.snapshot_job import (attach_themes, build_quotes, is_trading_day,
                                       run_snapshot)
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
        ad = make_adapter(market_map, block_on_calls={2})  # 第一批成功、其餘被擋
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
