"""Google Drive Adapter（FR-11）單元測試——不打真實 Drive API。"""
import sys

import pytest

from nextick.adapters.base import HttpError
from nextick.adapters.google_drive import DRIVE_FILES, default_token, latest_report_link


def fake_fetch(files):
    calls = []

    def fetch(url, timeout=30, headers=None):
        calls.append({"url": url, "headers": headers})
        return {"files": files}, 0.1
    return fetch, calls


class TestLatestReportLink:
    def test_returns_first_file(self):
        fetch, calls = fake_fetch([
            {"id": "b", "name": "日報-1215.pdf", "webViewLink": "https://drive/2",
             "modifiedTime": "2026-12-15T15:02:00.000Z"},
            {"id": "a", "name": "日報-1214.pdf", "webViewLink": "https://drive/1",
             "modifiedTime": "2026-12-14T15:01:00.000Z"},
        ])
        out = latest_report_link("FOLDER", "tok", fetch=fetch)
        assert out == {"name": "日報-1215.pdf", "url": "https://drive/2",
                       "modified": "2026-12-15T15:02:00.000Z"}  # orderBy 已按修改時間
        assert calls[0]["url"].startswith(DRIVE_FILES)
        assert "orderBy=modifiedTime+desc" in calls[0]["url"]  # quote_plus 空格→+
        assert calls[0]["headers"]["Authorization"] == "Bearer tok"

    def test_empty_folder_is_none(self):
        fetch, _ = fake_fetch([])
        assert latest_report_link("FOLDER", "tok", fetch=fetch) is None

    def test_no_token_is_none_without_http(self):
        fetch, calls = fake_fetch([{"name": "x", "webViewLink": "y",
                                    "modifiedTime": "z"}])
        assert latest_report_link("FOLDER", None, fetch=fetch) is None
        assert calls == []  # 沒 token 不發請求

    def test_http_error_propagates(self):
        def fetch(url, timeout=30, headers=None):
            raise HttpError(403, "forbidden")
        with pytest.raises(HttpError):
            latest_report_link("FOLDER", "tok", fetch=fetch)


class TestDefaultToken:
    """直接 patch 真實 google-auth 模組的屬性（venv 已安裝，不做網路呼叫）。"""

    def _patch(self, monkeypatch, default, credentials=None):
        import google.auth
        import google.auth.impersonated_credentials as imp
        import google.auth.transport.requests as tr
        monkeypatch.setattr(google.auth, "default", default)
        monkeypatch.setattr(imp, "Credentials", credentials
                            or (lambda **kw: (_ for _ in ()).throw(
                                AssertionError("不應走到 impersonation"))))
        monkeypatch.setattr(tr, "Request", object)

    def test_no_adc_returns_none(self, monkeypatch):
        def broken(scopes=None):
            raise RuntimeError("no ADC")
        self._patch(monkeypatch, broken)
        assert default_token("") is None
        assert default_token("sa@proj.iam.gserviceaccount.com") is None

    def test_impersonation_path(self, monkeypatch):
        class FakeCreds:  # google.auth.default 回的來源憑證
            pass

        class FakeImp:  # impersonated.Credentials
            def __init__(self, **kw):
                assert kw["target_principal"] == "sa@proj.iam.gserviceaccount.com"
                assert any("drive.readonly" in s for s in kw["target_scopes"])

            def refresh(self, request):
                self.token = "imp-tok"
        self._patch(monkeypatch, lambda scopes=None: (FakeCreds(), None),
                    credentials=FakeImp)
        assert default_token("sa@proj.iam.gserviceaccount.com") == "imp-tok"

    def test_import_failure_returns_none(self, monkeypatch):
        monkeypatch.setitem(sys.modules, "google.auth", None)  # import 即失敗
        assert default_token("") is None
