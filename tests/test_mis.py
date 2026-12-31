"""MIS Adapter 測試：批次參數、403/429 立即停（不重試不規避）、其他錯誤重試一次。"""
import re
import socket
import threading
import time
import urllib.request
from pathlib import Path

import pytest

from nextick.adapters.base import HttpError, MisBlocked
from nextick.adapters.mis import (MIS_API, MIS_HOME, WARM_PAUSE, WARM_TIMEOUT,
                                  Fetcher, MisAdapter)
from nextick.jobs.snapshot_job import has_failed_batch
from nextick.settings import Settings


class StubFetcher:
    def __init__(self, payloads):
        self.payloads = list(payloads)
        self.urls = []

    def warm(self):
        pass

    def get_json(self, url, referer=None, deadline=None):
        self.urls.append(url)
        p = self.payloads.pop(0)
        if isinstance(p, Exception):
            raise p
        return p, 0.01


def adapter(payloads, **kw):
    f = StubFetcher(payloads)
    return MisAdapter(fetcher=f, pause=0, sleeper=lambda _s: None, **kw), f


def payload(codes, ex="tse"):
    return {"msgArray": [{"c": c, "n": f"N{c}", "ex": ex, "z": "100", "y": "99",
                          "d": "20261215", "t": "10:00:00"} for c in codes],
            "rtcode": "0000", "rtmessage": "OK"}


class TestFetchChannels:
    def test_url_has_contract_params(self):
        ad, f = adapter([payload(["2330", "2454"])])
        items, meta = ad.fetch_channels(["tse_2330.tw", "tse_2454.tw"])
        assert [i["c"] for i in items] == ["2330", "2454"]
        url = f.urls[0]
        assert url.startswith(MIS_API)
        assert "ex_ch=tse_2330.tw%7Ctse_2454.tw" in url or "ex_ch=tse_2330.tw|tse_2454.tw" in url
        assert "json=1" in url and "delay=0" in url and "_=" in url

    def test_batches_chunked_by_size(self):
        codes = [f"{i:04d}" for i in range(90)]
        ad, _ = adapter([payload(codes[:40]), payload(codes[40:80]), payload(codes[80:])])
        items, meta = ad.fetch_channels([f"tse_{c}.tw" for c in codes], )
        assert len(items) == 90
        assert [m["size"] for m in meta] == [40, 40, 10]

    def test_403_raises_blocked_without_retry(self):
        ad, f = adapter([HttpError(403, "Forbidden")])
        with pytest.raises(MisBlocked):
            ad.fetch_channels(["tse_2330.tw"])
        assert len(f.urls) == 1  # 不重試、不規避（規則 5）

    def test_429_raises_blocked_without_retry(self):
        ad, f = adapter([HttpError(429, "Too Many Requests")])
        with pytest.raises(MisBlocked):
            ad.fetch_channels(["tse_2330.tw"])
        assert len(f.urls) == 1

    def test_timeout_retried_once_then_success(self):
        ad, _ = adapter([HttpError(0, "TimeoutError"), payload(["2330"])])
        items, meta = ad.fetch_channels(["tse_2330.tw"])
        assert len(items) == 1
        assert len(meta) == 2  # 失敗一次＋成功一次
        assert meta[-1]["attempt"] == 2 and meta[-1]["status"] == 200

    def test_timeout_gives_up_after_retries(self):
        ad, _ = adapter([HttpError(0, "TimeoutError"), HttpError(0, "TimeoutError")])
        items, meta = ad.fetch_channels(["tse_2330.tw"])
        assert items == []
        assert meta[-1]["status"] == 0 and meta[-1]["attempt"] == 2


class TestResolveMarkets:
    def test_both_prefixes_and_ex_wins(self):
        ad, _ = adapter([payload(["3081"], ex="otc"), payload([])])
        found, unresolved, errors = ad.resolve_markets(["3081"])
        assert found == {"3081": "otc"}
        assert not unresolved and not errors

    def test_unresolved_when_both_empty(self):
        ad, _ = adapter([payload([]), payload([])])
        found, unresolved, _ = ad.resolve_markets(["9999"])
        assert found == {}
        assert unresolved == ["9999"]


class TestTimeout:
    """§4.1：逾時 30 秒（2026-12-18 由 15 秒調整，地雷 8）；批次 40、間隔 1 秒、重試 1 次不變。"""

    def test_fetcher_default_timeout_is_30(self):
        assert Fetcher().timeout == 30

    def test_adapter_default_timeout_is_30(self):
        assert MisAdapter().fetcher.timeout == 30

    def test_adapter_timeout_reaches_fetcher(self):
        assert MisAdapter(timeout=30).fetcher.timeout == 30

    def test_settings_default_timeout_is_30(self, monkeypatch):
        monkeypatch.delenv("NEXTICK_MIS_TIMEOUT", raising=False)
        assert Settings.from_env().mis_timeout == 30

    def test_throttle_limits_unchanged(self, monkeypatch):
        for k in ("NEXTICK_MIS_BATCH", "NEXTICK_MIS_PAUSE", "NEXTICK_MIS_RETRIES"):
            monkeypatch.delenv(k, raising=False)
        s = Settings.from_env()
        assert s.mis_batch == 40 and s.mis_pause == 1.0 and s.mis_retries == 1


def test_home_is_not_the_retired_jsp():
    """舊首頁 index.jsp 於 2026-12-28 實測 404，預熱拿不到 cookie（§10 地雷 13）。"""
    assert MIS_HOME == "https://mis.twse.com.tw/stock/index?lang=zhHant"


def test_deploy_batch_leaves_no_tiny_tail(watchlist):
    """部署的每批檔數不可讓最後一批只剩零星幾檔——多一次請求卻只換到 1 檔（§10 地雷 13）。"""
    script = (Path(__file__).resolve().parents[1] / "deploy" / "deploy_jobs.sh").read_text(encoding="utf-8")
    batch = int(re.search(r"NEXTICK_MIS_BATCH=(\d+)", script).group(1))
    n = len(watchlist["unique_codes"])
    assert batch <= 40
    assert n % batch == 0 or n % batch >= batch // 2


class TestWarm:
    """Fetcher.warm()：專用短逾時、失敗重試 1 次、403/429 立即停（規則 5）。"""

    @staticmethod
    def _dummy_resp(body: bytes = b"<html>ok</html>"):
        class _Resp:
            def __enter__(self):
                return self

            def __exit__(self, *_a):
                return False

            def read(self):
                return body
        return _Resp()

    def test_warm_uses_dedicated_short_timeout_not_batch_timeout(self):
        seen_timeouts = []
        f = Fetcher(timeout=45, sleeper=lambda _s: None)

        def fake_open(req, timeout=None):
            seen_timeouts.append((req.full_url, timeout))
            return self._dummy_resp(b'{"msgArray": []}')

        f.opener.open = fake_open
        assert f.warm_timeout == WARM_TIMEOUT
        assert f.warm() is True
        f.get_json(MIS_API)
        assert seen_timeouts == [(MIS_HOME, WARM_TIMEOUT), (MIS_API, 45)]

    def test_warm_timeout_respects_smaller_timeout_and_override(self):
        assert Fetcher(timeout=5).warm_timeout == 5
        assert Fetcher(timeout=45, warm_timeout=15).warm_timeout == 15
        assert Fetcher(warm_retries=5).warm_retries == 1  # 規則 5：重試 ≤ 1 次

    def test_warm_retries_once_and_succeeds(self):
        calls = []
        sleeps = []
        f = Fetcher(timeout=45, sleeper=sleeps.append)

        def fake_get(url, referer=None, timeout=None):
            calls.append((url, timeout))
            if len(calls) == 1:
                raise HttpError(0, "TimeoutError: timed out")
            return b"<html></html>", 0.2

        f._get = fake_get
        assert f.warm() is True
        assert calls == [(MIS_HOME, WARM_TIMEOUT), (MIS_HOME, WARM_TIMEOUT)]
        assert sleeps == [WARM_PAUSE]
        assert f.last_warm_error is None

    def test_warm_fails_after_retry_returns_false_and_records_error(self):
        calls = []
        sleeps = []
        f = Fetcher(timeout=45, sleeper=sleeps.append)

        def fake_get(url, referer=None, timeout=None):
            calls.append((url, timeout))
            raise HttpError(0, "RemoteDisconnected: closed")

        f._get = fake_get
        assert f.warm() is False
        assert len(calls) == 2
        assert sleeps == [WARM_PAUSE]
        assert "RemoteDisconnected" in (f.last_warm_error or "")

    @pytest.mark.parametrize("code", [403, 429])
    def test_warm_403_429_raises_blocked_without_retry(self, code):
        calls = []
        sleeps = []
        f = Fetcher(timeout=45, sleeper=sleeps.append)

        def fake_get(url, referer=None, timeout=None):
            calls.append(url)
            raise HttpError(code, "blocked")

        f._get = fake_get
        with pytest.raises(MisBlocked) as exc:
            f.warm()
        assert exc.value.status == code
        assert len(calls) == 1
        assert sleeps == []


class FakeClock:
    """假時鐘：sleep 與每次請求都推進時間，不真的等待。"""

    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, secs):
        self.t += secs


class SlowFetcher:
    """每次請求依序耗用指定秒數；'timeout' 代表耗滿逾時（受 deadline 限制）後失敗。"""

    def __init__(self, clock, script, timeout=30, warm_secs=1.0):
        self.clock, self.script, self.timeout, self.warm_secs = clock, list(script), timeout, warm_secs
        self.calls = 0

    def warm(self):
        self.clock.t += self.warm_secs
        return True

    def get_json(self, url, referer=None, deadline=None):
        self.calls += 1
        step = self.script.pop(0)
        left = self.timeout if deadline is None else min(self.timeout, deadline - self.clock.t)
        if step == "timeout" or step > left:
            self.clock.t += left
            raise HttpError(0, "TimeoutError: The read operation timed out")
        self.clock.t += step
        return payload([str(self.calls)]), step


def slow_round(script, budget=110, warm_secs=1.0):
    """101 檔、每批 20 → 6 批，跑一輪；回傳 (meta, 耗時, 請求次數)。"""
    clock = FakeClock()
    f = SlowFetcher(clock, script, warm_secs=warm_secs)
    ad = MisAdapter(fetcher=f, batch=20, pause=1.0, sleeper=clock.sleep,
                    budget=budget, clock=clock)
    ad.warm()
    _, meta = ad.fetch_channels([f"tse_{i:04d}.tw" for i in range(101)])
    return meta, clock.t, f.calls


class TestRoundBudget:
    """單輪時間上限（§10 地雷 12）：任何情況都不超過，超過只犧牲剩餘批次而非整天驗收。"""

    def test_normal_round_unaffected(self):
        meta, secs, calls = slow_round([6.0] * 6)
        assert calls == 6 and secs == 43.0
        assert not has_failed_batch(meta)

    def test_two_timeouts_still_complete(self):
        meta, secs, calls = slow_round(["timeout", 6.0, "timeout", 6.0, 6.0, 6.0, 6.0, 6.0])
        assert calls == 8 and secs <= 110
        assert not has_failed_batch(meta)  # 兩批都重試成功 → ok

    def test_all_timeouts_stop_at_budget(self):
        meta, secs, calls = slow_round(["timeout"] * 12, warm_secs=25.0)
        assert secs <= 110
        assert calls < 12
        assert {m["batch"] for m in meta} == {1, 2, 3, 4, 5, 6}   # 沒發出請求的批次也有紀錄
        assert any(m.get("skipped") and m["size"] == 1 for m in meta)
        assert has_failed_batch(meta)

    def test_skipped_batches_are_visible_and_partial(self):
        meta, secs, _ = slow_round(["timeout", 28.0, "timeout", 28.0] + [6.0] * 4)
        assert secs <= 110
        skipped = [m for m in meta if m.get("skipped")]
        assert skipped and all("單輪時間上限" in m["error"] for m in skipped)
        assert has_failed_batch(meta)

    def test_no_budget_retries_every_batch_once(self):
        _, secs, calls = slow_round(["timeout"] * 12, budget=None)
        assert calls == 12 and secs > 300

    def test_retry_runs_after_all_batches(self):
        """2026-12-30 10:30 型：第一批卡住。先抓完其他批次再重試，延遲的標的最少。"""
        meta, secs, calls = slow_round(["timeout"] + [5.0] * 6)
        assert [(m["batch"], m["attempt"]) for m in meta] == [
            (1, 1), (2, 1), (3, 1), (4, 1), (5, 1), (6, 1), (1, 2)]
        assert calls == 7 and not has_failed_batch(meta)

    def test_stuck_batches_do_not_starve_others(self):
        """兩批兩次都卡住：其他批次仍全部取得（舊順序會因時間用完而沒抓）。"""
        meta, secs, _ = slow_round(["timeout", "timeout", 5.0, 5.0, 5.0, 5.0, "timeout", "timeout"])
        assert secs <= 110 and has_failed_batch(meta)
        assert {m["batch"] for m in meta if m["status"] == 200} == {3, 4, 5, 6}

    def test_burst_of_disconnects_waits_before_retry(self):
        """2026-12-29 13:00 型：整輪 16 秒內全被斷線。隔 45 秒才重試，請求次數不變。"""
        clock, at = FakeClock(), []

        class Burst(SlowFetcher):
            def get_json(self, url, referer=None, deadline=None):
                at.append(self.clock.t)
                self.clock.t += 0.5
                if self.clock.t < 40:                       # 故障持續約 40 秒
                    raise HttpError(0, "RemoteDisconnected")
                return payload([str(len(at))]), 0.5
        ad = MisAdapter(fetcher=Burst(clock, []), batch=21, pause=1.0, sleeper=clock.sleep,
                        budget=110, clock=clock)
        ad.warm()
        _, meta = ad.fetch_channels([f"tse_{i:04d}.tw" for i in range(101)])
        assert len(at) == 10 and at[5] - (at[0] + 0.5) == 45.0
        assert all(b - a >= 1.0 for a, b in zip(at, at[1:]))
        assert not has_failed_batch(meta) and clock.t <= 110

    def test_resolve_failure_is_not_unresolved(self):
        ad, _ = adapter([HttpError(0, "TimeoutError"), HttpError(0, "TimeoutError")])
        found, unresolved, errors = ad.resolve_markets(["3081"])
        assert found == {} and unresolved == []  # 失敗 ≠ 查無代號，不可被當成 tse
        assert errors and errors[0]["step"] == "resolve"

    @pytest.mark.parametrize("raw,expected", [(None, 110), ("90", 90), ("600", 110), ("1", 30)])
    def test_settings_clamped(self, monkeypatch, raw, expected):
        if raw is None:
            monkeypatch.delenv("NEXTICK_MIS_BUDGET", raising=False)
        else:
            monkeypatch.setenv("NEXTICK_MIS_BUDGET", raw)
        assert Settings.from_env().mis_budget == expected


class TestDeadlineOnRealSocket:
    """以本機 socket 驗證 deadline：urllib 的 timeout 只限單次等待，擋不住慢慢吐的回應。"""

    @staticmethod
    def _serve(chunks, gap):
        srv = socket.create_server(("127.0.0.1", 0))

        def run():
            conn, _ = srv.accept()
            with conn:
                conn.recv(4096)
                try:
                    for c in chunks:
                        conn.sendall(c)
                        time.sleep(gap)
                except OSError:
                    pass
        threading.Thread(target=run, daemon=True).start()
        return srv, f"http://127.0.0.1:{srv.getsockname()[1]}/"

    def _fetch(self, chunks, gap, secs):
        srv, url = self._serve(chunks, gap)
        with srv:
            f = Fetcher(timeout=5)
            f.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            t0 = time.monotonic()
            try:
                return f.get_json(url, deadline=t0 + secs)[0], time.monotonic() - t0
            except HttpError as e:
                return e, time.monotonic() - t0

    def test_drip_feed_is_cut_at_deadline(self):
        head = b"HTTP/1.1 200 OK\r\nContent-Length: 1000\r\n\r\n"
        got, secs = self._fetch([head] + [b" "] * 40, 0.1, 0.6)
        assert isinstance(got, HttpError) and got.status == 0
        assert secs < 1.5

    def test_stalled_body_is_cut_at_deadline(self):
        head = b"HTTP/1.1 200 OK\r\nContent-Length: 1000\r\n\r\n"
        got, secs = self._fetch([head], 3, 0.6)
        assert isinstance(got, HttpError) and secs < 1.5

    def test_complete_response_parsed(self):
        body = b'{"msgArray": []}'
        head = f"HTTP/1.1 200 OK\r\nContent-Length: {len(body)}\r\n\r\n".encode()
        got, _ = self._fetch([head, body[:5], body[5:]], 0.05, 3)
        assert got == {"msgArray": []}
