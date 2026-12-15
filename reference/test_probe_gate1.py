"""離線測試：python3 -m unittest test_probe_gate1 -v"""
import datetime as dt
import json
import os
import tempfile
import unittest
from unittest import mock

import probe_gate1 as p

NOW = dt.datetime(2026, 12, 9, 10, 0, 0, tzinfo=p.TPE)


class ParseMis(unittest.TestCase):
    def test_last_price_and_change(self):
        ts = NOW - dt.timedelta(seconds=30)
        s = p.parse_mis_item({"c": "2330", "n": "台積電", "ex": "tse", "z": "1050.0000",
                              "y": "1000.0000", "v": "12345", "tlong": str(int(ts.timestamp() * 1000))}, NOW)
        self.assertEqual(s["price"], 1050.0)
        self.assertEqual(s["price_kind"], "last")
        self.assertEqual(s["change_pct"], 5.0)
        self.assertEqual(s["age_sec"], 30)

    def test_no_trade_falls_back_to_mid_quote(self):
        s = p.parse_mis_item({"c": "6590", "z": "-", "y": "50", "b": "49.9_49.8_", "a": "50.1_50.2_",
                              "d": "20261209", "t": "09:59:00"}, NOW)
        self.assertEqual(s["price_kind"], "mid_quote")
        self.assertAlmostEqual(s["price"], 50.0)
        self.assertEqual(s["age_sec"], 60)

    def test_nothing_usable(self):
        s = p.parse_mis_item({"c": "1789", "z": "-", "b": "-", "a": "-", "y": "-"}, NOW)
        self.assertIsNone(s["price"])
        self.assertIsNone(s["change_pct"])
        self.assertIsNone(s["age_sec"])


    def test_prev_close_only_off_hours(self):
        m = {"c": "2330", "z": "-", "b": "-", "a": "-", "y": "1000"}
        self.assertIsNone(p.parse_mis_item(m, NOW)["price"])
        s = p.parse_mis_item(m, NOW, allow_prev_close=True)
        self.assertEqual((s["price"], s["price_kind"], s["change_pct"]), (1000.0, "prev_close", 0.0))


class ParseYahoo(unittest.TestCase):
    def test_ok(self):
        ts = int((NOW - dt.timedelta(minutes=20)).timestamp())
        s = p.parse_yahoo({"chart": {"result": [{"meta": {"regularMarketPrice": 110,
                                                          "chartPreviousClose": 100,
                                                          "regularMarketTime": ts}}]}}, "1789", NOW)
        self.assertEqual(s["source"], "yahoo")
        self.assertEqual(s["change_pct"], 10.0)
        self.assertEqual(s["age_sec"], 1200)

    def test_empty(self):
        self.assertIsNone(p.parse_yahoo({"chart": {"result": None}}, "x", NOW))


class Judge(unittest.TestCase):
    T = {"mis_cov": 0.9, "total_cov": 0.95, "wall": 120, "age": 300}

    def rnd(self, n_mis, n_yahoo, n_missing, errors=(), wall=30):
        snaps = [{"source": "mis", "price": 1.0, "age_sec": 20} for _ in range(n_mis)]
        snaps += [{"source": "yahoo", "price": 1.0, "age_sec": 1200} for _ in range(n_yahoo)]
        snaps += [{"source": "mis", "price": None, "age_sec": None} for _ in range(n_missing)]
        return {"snapshots": snaps, "batches": [{"secs": 0.4}], "errors": list(errors),
                "yahoo": {"ok": n_yahoo}, "wall_secs": wall}

    def test_pass(self):
        v, m, f, w = p.judge(self.rnd(98, 2, 0), 100, True, self.T)
        self.assertEqual(v, "PASS")

    def test_blocked_is_fail(self):
        v, *_ = p.judge(self.rnd(98, 2, 0, errors=[{"status": 429, "source": "mis"}]), 100, True, self.T)
        self.assertEqual(v, "FAIL")

    def test_low_total_coverage_is_fail(self):
        v, m, f, w = p.judge(self.rnd(85, 5, 10), 100, True, self.T)
        self.assertEqual(v, "FAIL")

    def test_mis_low_but_yahoo_covers_is_warn(self):
        v, *_ = p.judge(self.rnd(80, 20, 0), 100, True, self.T)
        self.assertEqual(v, "WARN")

    def test_off_hours_is_warn(self):
        v, *_ = p.judge(self.rnd(100, 0, 0), 100, False, self.T)
        self.assertEqual(v, "WARN")

    def test_yahoo_blocked_only_is_warn(self):
        v, m, f, w = p.judge(self.rnd(100, 0, 0, errors=[{"status": 429, "source": "yahoo"}] * 3),
                             100, True, self.T)
        self.assertEqual(v, "WARN")
        self.assertEqual(m["yahoo_blocked"], 3)
        self.assertEqual(m["mis_blocked"], 0)

    def test_slow_round_is_fail(self):
        v, *_ = p.judge(self.rnd(100, 0, 0, wall=200), 100, True, self.T)
        self.assertEqual(v, "FAIL")


class EndToEndMock(unittest.TestCase):
    def test_mock_run_writes_report(self):
        with tempfile.TemporaryDirectory() as d, mock.patch("time.sleep"), \
                mock.patch.object(p, "in_market_hours", return_value=True):
            rc = p.main(["--mock", "--out", d, "--pause", "0"])
            files = os.listdir(d)
            self.assertEqual(len(files), 1)
            rep = json.load(open(os.path.join(d, files[0]), encoding="utf-8"))
        self.assertEqual(rc, 0)
        self.assertEqual(sorted(rep["unresolved_codes"]), ["4585", "6829", "7823"])
        self.assertEqual(rep["unresolved_lookup"]["4585"], ["twse_openapi_STOCK_DAY_ALL"])
        rnd = rep["rounds"][0]
        # 一批模擬逾時後重試成功；兩檔無成交由 Yahoo 補
        self.assertTrue(any(e["step"] == "mis" for e in rnd["errors"]))
        self.assertEqual(rnd["missing_after_fallback"], [])
        self.assertGreaterEqual(rnd["yahoo"]["ok"], 1)
        self.assertEqual(rnd["metrics"]["total_coverage"], 1.0)
        self.assertEqual(rep["exchange_map"]["3081"], "otc")
        self.assertEqual(rep["exchange_map"]["2330"], "tse")


class ResolveFailure(unittest.TestCase):
    def test_failed_resolve_batch_is_not_reported_as_unknown(self):
        with tempfile.TemporaryDirectory() as d, mock.patch("time.sleep"):
            rc = p.main(["--mock", "--out", d, "--pause", "0", "--retries", "0"],
                        mock_options={"fail_on_mis_call": 1})
            rep = json.load(open(os.path.join(d, os.listdir(d)[0]), encoding="utf-8"))
        self.assertEqual(rc, 1)
        self.assertEqual(rep["overall_verdict"], "FAIL")
        self.assertEqual(len(rep["not_asked_due_to_errors"]), 20)
        self.assertNotIn("2330", rep["unresolved_codes"])


class YahooCircuitBreaker(unittest.TestCase):
    def test_stops_after_three_blocks(self):
        f = p.MockFetcher(fail_on_mis_call=0, yahoo_blocked=True)
        exmap = {"6590": "tse", "1789": "tse", "2330": "tse"}
        f.NO_TRADE = {"6590", "1789", "2330"}
        with mock.patch("time.sleep"), mock.patch.object(p, "in_market_hours", return_value=True):
            rnd = p.run_round(f, exmap, 40, 0, 0, lambda *_: None, yahoo_trip=2)
        self.assertTrue(rnd["yahoo"]["circuit_open"])
        self.assertEqual(rnd["yahoo"]["tried"], 2)

    def test_unresolved_lookup(self):
        out = p.lookup_unresolved(["4585", "9999"], {"twse": {"4585"}, "tpex": set()})
        self.assertEqual(out["4585"], ["twse"])
        self.assertIn("興櫃", out["9999"][0])


if __name__ == "__main__":
    unittest.main()
