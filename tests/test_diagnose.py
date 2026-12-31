# SPDX-License-Identifier: MIT
"""tools/diagnose.py 的離線測試（Firestore REST 形狀的 fixture）。"""
from __future__ import annotations

from tools.diagnose import classify, parse_full, timeline


def _f(**kw):
    """純量 → Firestore REST 欄位形狀。"""
    out = {}
    for k, v in kw.items():
        if isinstance(v, bool):
            out[k] = {"booleanValue": v}
        elif isinstance(v, int):
            out[k] = {"integerValue": str(v)}
        elif isinstance(v, float):
            out[k] = {"doubleValue": v}
        else:
            out[k] = {"stringValue": v}
    return out


def _batch(n, status="", error=""):
    f = _f(size=n)
    if status:
        f["status"] = {"stringValue": status}
    if error:
        f["error"] = {"stringValue": error}
    return {"mapValue": {"fields": f}}


class TestParseFull:
    def test_snapshot_standard_slot_with_batches(self):
        fields = {
            "run_id": {"stringValue": "20261222-093000-snap"},
            "kind": {"stringValue": "snapshot"},
            "date": {"stringValue": "20261222"},
            "slot": {"stringValue": "0930"},
            "status": {"stringValue": "partial"},
            "wall_secs": {"doubleValue": 64.2},
            "batches": {"arrayValue": {"values": [
                _batch(40, "ok"),
                _batch(40, "error", "HTTPSConnectionPool: Read timed out. (read timeout=20)"),
                _batch(21, "ok"),
            ]}},
        }
        r = parse_full(fields)
        assert r is not None
        assert (r["date"], r["slot"], r["status"]) == ("20261222", "0930", "partial")
        assert len(r["batches"]) == 3
        assert r["batches"][1]["error"].startswith("HTTPSConnectionPool")
        assert classify(r["batches"][1]["error"]) == "Timeout"

    def test_non_snapshot_or_offslot_ignored(self):
        base = {"run_id": {"stringValue": "20261222-145000-x"}, "status": {"stringValue": "ok"}}
        assert parse_full({**base, "kind": {"stringValue": "eod"}}) is None
        assert parse_full({**base, "kind": {"stringValue": "snapshot"}, "slot": {"stringValue": "1450"}}) is None

    def test_slot_falls_back_to_run_id(self):
        r = parse_full({
            "run_id": {"stringValue": "20261222-100000-snap"},
            "kind": {"stringValue": "snapshot"},
            "date": {"stringValue": "20261222"},
            "status": {"stringValue": "ok"},
        })
        assert r is not None and r["slot"] == "1000"


class TestClassify:
    def test_patterns(self):
        assert classify("Read timed out. (read timeout=20)") == "Timeout"
        assert classify("Connection reset by peer") == "連線重置"
        assert classify("RemoteDisconnected('Server disconnected')") == "連線重置"
        assert classify("HTTP Error 503") == "HTTP 5xx"
        assert classify("something odd") == "其他"


def test_timeline_shows_order_retries_and_seconds():
    old = [{"secs": 5.12, "error": "", "attempt": 1}, {"secs": None, "error": "TimeoutError", "attempt": 1},
           {"secs": None, "error": "TimeoutError", "attempt": 2}]
    assert timeline(old) == "5.1s　Timeout　重Timeout"
    new = [{"secs": None, "error": "RemoteDisconnected", "attempt": 1, "batch": 1},
           {"secs": 4, "error": "", "attempt": 2, "batch": 1}]
    assert timeline(new) == "#1:連線重置　#1重:4.0s"
