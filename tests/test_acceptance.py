"""tools/acceptance.py 判定邏輯（純函式，不連網）：Spec §9 階段 1 驗收規則。"""
from tools.acceptance import evaluate, parse_run


def run(date, slot, status, *, wall=30.0, resolved=101, blocked=0,
        started_at=None, kind="snapshot", expected=101):
    # started_at 與生產一致用 now_tpe().isoformat() 格式（dedupe 靠字串比較）
    iso = f"{date[:4]}-{date[4:6]}-{date[6:]}T09:00:00+08:00"
    return {"run_id": f"{date}-{slot}-abcd1234", "kind": kind, "date": date,
            "slot": slot, "status": status, "wall_secs": wall,
            "resolved": resolved, "expected": expected, "mis_blocked": blocked,
            "started_at": started_at or iso}


def good_day(date):
    return [run(date, s, "ok") for s in
            ("0900", "0930", "1000", "1030", "1100", "1130", "1200", "1230", "1300", "1330")]


class TestParseRun:
    def test_rest_typed_fields(self):
        fields = {"run_id": {"stringValue": "20261218-0900-ab12cd34"},
                  "kind": {"stringValue": "snapshot"},
                  "date": {"stringValue": "20261218"}, "slot": {"stringValue": "0900"},
                  "status": {"stringValue": "ok"},
                  "wall_secs": {"doubleValue": 31.5},
                  "resolved": {"integerValue": "101"},
                  "mis_blocked": {"integerValue": "0"},
                  "started_at": {"stringValue": "2026-12-18T09:00:05+08:00"}}
        r = parse_run(fields)
        assert r["run_id"] == "20261218-0900-ab12cd34"
        assert r["wall_secs"] == 31.5 and r["resolved"] == 101
        assert r["expected"] == 101                       # 舊 run 沒有 expected → 當時的檔數
        assert parse_run({**fields, "expected": {"integerValue": "118"}})["expected"] == 118

    def test_missing_status_is_invalid(self):
        assert parse_run({"run_id": {"stringValue": "x"}}) is None

    def test_fallback_date_slot_from_run_id(self):
        r = parse_run({"run_id": {"stringValue": "20261218-1030-ab12cd34"},
                       "status": {"stringValue": "ok"}})
        assert r["date"] == "20261218" and r["slot"] == "1030"


class TestEvaluate:
    def test_two_good_days_pass(self):
        result = evaluate(good_day("20261217") + good_day("20261218"))
        assert result["overall"] == "PASS"
        assert len(result["days"]) == 2 and all(d["verdict"] == "PASS" for d in result["days"])
        assert all(d["full"] == 10 for d in result["days"])  # 全數取得另計

    def test_full_count_follows_each_runs_own_list_size(self):
        """清單擴充後新舊日期並存：各輪以自己當時的檔數判斷，118 檔的輪次取得 101 檔不算全數。"""
        slots = [r["slot"] for r in good_day("20261218")]
        grown = [run("20261218", s, "ok", resolved=118 if i else 101, expected=118)
                 for i, s in enumerate(slots)]
        result = evaluate(good_day("20261217") + grown)
        assert [d["full"] for d in result["days"]] == [10, 9]

    def test_eight_ok_fails(self):
        days = good_day("20261217")
        days[9] = run("20261217", "1330", "failed", wall=10.0, resolved=0)
        days[8] = run("20261217", "1300", "partial", wall=40.0, resolved=61)
        result = evaluate(days + good_day("20261218"))
        assert result["days"][0]["verdict"] == "FAIL" and result["overall"] == "FAIL"

    def test_wall_over_120_fails(self):
        days = good_day("20261217")
        days[0] = run("20261217", "0900", "ok", wall=125.0)
        assert evaluate(days, days=1)["overall"] == "FAIL"

    def test_mis_blocked_fails(self):
        days = good_day("20261217")
        days[3] = run("20261217", "1030", "blocked", blocked=1)
        assert evaluate(days, days=1)["overall"] == "FAIL"

    def test_holiday_all_skipped_excluded(self):
        holiday = [run("20261219", s, "skipped_closed", wall=5.0, resolved=0)
                   for s in ("0900", "0930", "1000")]
        result = evaluate(holiday + good_day("20261220"), days=1)
        assert result["days"][0]["verdict"] == "休市（不計）"
        assert result["overall"] == "PASS"  # 假日不計、交易日通過

    def test_partial_day_marks_insufficient_not_fail(self):
        partial = [run("20261218", s, "ok") for s in ("1100", "1130", "1200")]
        result = evaluate(good_day("20261217") + partial)
        assert result["days"][-1]["verdict"] == "資料不足"
        assert result["window"] == [result["days"][0]]  # 窗口跳過資料不足日
        assert result["overall"] == "樣本不足"  # 只剩 1 個可判定日

    def test_manual_slot_and_other_kind_excluded(self):
        runs = good_day("20261218") + [
            run("20261218", "1432", "ok"),                # 手動執行（非標準時段）
            run("20261218", "1440", "ok", kind="eod"),    # 未來 eod_job
        ]
        result = evaluate(runs)
        assert result["days"][0]["n"] == 10

    def test_duplicate_slot_keeps_latest(self):
        early = run("20261218", "0900", "ok", started_at="2026-12-18T09:00:03+08:00")
        rerun = run("20261218", "0900", "failed", wall=99.0, resolved=0,
                    started_at="2026-12-18T09:05:00+08:00")
        result = evaluate(good_day("20261218")[:1] + [early, rerun]
                          + good_day("20261218")[1:], days=1)
        day = result["days"][0]
        assert day["ok"] == 9  # 0900 取較新的 failed

    def test_insufficient_when_empty(self):
        assert evaluate([])["overall"] == "樣本不足"
