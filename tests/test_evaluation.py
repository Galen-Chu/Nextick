"""基準模型評估（FR-10）：命中率、雙基準、關卡 3 判定。"""
from nextick.domain.evaluation import evaluate_predictions


def bar(date, close):
    return {"date": date, "close": close}


def seq_dates(n, start="2026-10-01"):
    import datetime as dt
    d0 = dt.date.fromisoformat(start)
    return [(d0 + dt.timedelta(days=i)).strftime("%Y%m%d") for i in range(n)]


def docs_from_preds(preds_by_date):
    return {d: {"predictions": preds_by_date[d]} for d in preds_by_date}


class TestEvaluate:
    def test_perfect_model_hits(self):
        closes = [10, 11, 12, 11, 10, 11, 12, 13, 12]  # 方向 up up down down up up up
        dates = seq_dates(len(closes))
        bars = {"2330": [bar(d, c) for d, c in zip(dates, closes)]}
        actuals = {}
        for i in range(len(closes) - 1):
            d = dates[i]
            diff = closes[i + 1] - closes[i]
            actuals[d] = "up" if diff > 0 else ("down" if diff < 0 else "flat")
        preds = docs_from_preds({d: {"2330": {"direction": a}} for d, a in actuals.items()})
        out = evaluate_predictions(preds, bars)
        assert out["n"] == 8 and out["hit_rate"] == 1.0
        assert out["verdict"] == "insufficient"  # 樣本 < 20
        assert out["baseline_always_up"] == 5 / 8  # 8 個實際裡 5 個 up

    def test_above_baseline_with_enough_samples(self):
        n = 22
        closes = []
        c = 100.0
        for i in range(n):
            c += 1.0 if i % 3 != 2 else -0.5
            closes.append(round(c, 2))
        dates = seq_dates(n)
        bars = {"2330": [bar(d, x) for d, x in zip(dates, closes)]}
        preds = {}
        for i in range(n - 1):
            diff = closes[i + 1] - closes[i]
            preds[dates[i]] = {"2330": {"direction": "up" if diff > 0 else "down"}}
        out = evaluate_predictions(docs_from_preds(preds), bars)
        assert out["n"] == 21 and out["hit_rate"] == 1.0
        assert out["verdict"] == "above_baseline"  # 完美預測 ≥ 基準＋5pp、n≥20

    def test_below_baseline(self):
        # 一路下跌，模型永遠猜 up → 命中率 0，遠低於「永遠猜上漲」之外的基準
        n = 22
        dates = seq_dates(n)
        closes = [100.0 - i for i in range(n)]
        bars = {"2330": [bar(d, c) for d, c in zip(dates, closes)]}
        preds = docs_from_preds({d: {"2330": {"direction": "up"}} for d in dates[:-1]})
        out = evaluate_predictions(preds, bars)
        assert out["hit_rate"] == 0.0 and out["verdict"] == "below_baseline"

    def test_flat_is_its_own_class(self):
        dates = seq_dates(3)
        bars = {"2330": [bar(dates[0], 10), bar(dates[1], 10), bar(dates[2], 11)]}
        preds = docs_from_preds({dates[0]: {"2330": {"direction": "up"}}})  # 實際 0→0 平
        out = evaluate_predictions(preds, bars)
        assert out["n"] == 1 and out["hit_rate"] == 0.0  # up ≠ flat，不算中

    def test_prediction_without_next_day_excluded(self):
        dates = seq_dates(3)
        bars = {"2330": [bar(d, 10 + i) for i, d in enumerate(dates)]}
        preds = docs_from_preds({d: {"2330": {"direction": "up"}} for d in dates})  # 最後一天無 D+1
        out = evaluate_predictions(preds, bars)
        assert out["n"] == 2

    def test_null_direction_and_missing_code_excluded(self):
        dates = seq_dates(3)
        bars = {"2330": [bar(d, 10 + i) for i, d in enumerate(dates)]}
        preds = docs_from_preds({dates[0]: {"2330": {"direction": None}},
                                 dates[1]: {"2330": {"direction": "up"}}})
        preds["x"] = {"predictions": {"9999": {"direction": "up"}}}  # 沒這檔 bars
        out = evaluate_predictions(preds, bars)
        assert out["n"] == 1

    def test_per_code_breakdown(self):
        dates = seq_dates(4)
        bars = {"2330": [bar(d, 10 + i) for i, d in enumerate(dates)],
                "3081": [bar(d, 10 - i) for i, d in enumerate(dates)]}
        preds = {}
        for d in dates[:-1]:
            preds[d] = {"2330": {"direction": "up"},   # 2330 全對
                        "3081": {"direction": "up"}}   # 3081 全錯（一直跌）
        out = evaluate_predictions(docs_from_preds(preds), bars)
        by_code = {c["code"]: c for c in out["codes"]}
        assert by_code["2330"]["hit_rate"] == 1.0 and by_code["2330"]["n"] == 3
        assert by_code["3081"]["hit_rate"] == 0.0
        assert out["n"] == 6


class TestWindowsAreTradingDays:
    """一天就有上百檔預測：視窗與門檻以交易日計，不以筆數計（§6、關卡 3）。"""

    @staticmethod
    def build(days, hit_from):
        """50 檔、每天收盤漲跌交替；第 hit_from 天起全中，之前全錯。"""
        dates = seq_dates(days + 1)
        codes = [f"{i:04d}" for i in range(50)]
        bars = {c: [bar(d, 100 + (i + k) % 2) for i, d in enumerate(dates)] for k, c in enumerate(codes)}
        preds = {}
        for i, d in enumerate(dates[:-1]):
            up = {c: bars[c][i + 1]["close"] > bars[c][i]["close"] for c in codes}
            preds[d] = {c: {"direction": "up" if up[c] == (i >= hit_from) else "down"} for c in codes}
        return evaluate_predictions(docs_from_preds(preds), bars)

    def test_one_day_of_many_codes_is_not_enough(self):
        out = self.build(days=1, hit_from=0)
        assert out["n"] == 50 and out["n_days"] == 1 and out["hit_rate"] == 1.0
        assert out["verdict"] == "insufficient"

    def test_verdict_after_twenty_days(self):
        assert self.build(days=19, hit_from=0)["verdict"] == "insufficient"
        assert self.build(days=20, hit_from=0)["verdict"] == "above_baseline"

    def test_recent_window_covers_twenty_days(self):
        out = self.build(days=30, hit_from=20)          # 最近 20 天：前 10 天全錯、後 10 天全中
        assert out["hit_rate_20"] == 0.5
