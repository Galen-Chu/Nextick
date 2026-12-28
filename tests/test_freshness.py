"""盤中快照遲到的判定：排程停擺要在畫面上看得見，休市不可誤報。"""
import datetime as dt

import pytest

from nextick.domain.freshness import late_notice
from nextick.util import TPE


def at(hhmm, day=15):  # 2026-12-15 是週二
    return dt.datetime(2026, 12, day, int(hhmm[:2]), int(hhmm[2:]), tzinfo=TPE)


def iso(hhmm, day=15):
    return at(hhmm, day).isoformat()


def run(hhmm, status, day=15, kind="snapshot"):
    return {"started_at": iso(hhmm, day), "status": status, "kind": kind}


def notice(now, generated, runs=()):
    return late_notice(now, generated, lambda: list(runs))


@pytest.mark.parametrize("now,generated", [
    (at("1005"), iso("0930")),          # 10:00 那輪還在寬限時間內
    (at("1012"), iso("1000")),
    (at("0905"), iso("1330", 14)),      # 第一輪還沒到
    (at("2000"), iso("1330")),          # 收盤後，最後一輪有
    (at("1100", 19), iso("1330", 18)),  # 週六
])
def test_on_time(now, generated):
    def never():
        raise AssertionError("準時時不該多讀執行紀錄")
    assert late_notice(now, generated, never) is None


def test_scheduler_stopped():
    out = notice(at("1015"), iso("0930"), [run("0930", "ok")])
    assert out["slot"] == "1000" and "沒有執行" in out["reason"]


def test_failed_run_reports_status():
    assert "擋下" in notice(at("1015"), iso("0930"), [run("1000", "blocked"), run("0930", "ok")])["reason"]
    assert "失敗" in notice(at("1015"), iso("0930"), [run("1000", "failed")])["reason"]


def test_holiday_is_not_late():
    assert notice(at("1100"), iso("1330", 14), [run("1030", "skipped_closed")]) is None


def test_eod_runs_ignored_and_no_snapshot_at_all():
    out = notice(at("1500"), None, [run("1440", "skipped_closed", kind="eod")])
    assert out["slot"] == "1330"
