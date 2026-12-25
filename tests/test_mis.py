"""MIS Adapter 測試：批次參數、403/429 立即停（不重試不規避）、其他錯誤重試一次。"""
import pytest

from nextick.adapters.base import HttpError, MisBlocked
from nextick.adapters.mis import (MIS_API, MIS_HOME, WARM_PAUSE, WARM_TIMEOUT,
                                  Fetcher, MisAdapter)
from nextick.settings import Settings


class StubFetcher:
    def __init__(self, payloads):
        self.payloads = list(payloads)
        self.urls = []

    def warm(self):
        pass

    def get_json(self, url, referer=None):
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
