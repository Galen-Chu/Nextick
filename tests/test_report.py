"""題材摘要（FR-12）：樣板確定性、Gemini 成功與失敗路徑。"""
import pytest

from nextick.adapters.base import HttpError
from nextick.domain.report import gemini_summary, template_summary

THEMES = [
    {"name": "AI 供應鏈", "avg_change_pct": 2.1, "priced_count": 10, "member_count": 10},
    {"name": "高股息", "avg_change_pct": 0.4, "priced_count": 5, "member_count": 5},
    {"name": "防禦金融", "avg_change_pct": -0.2, "priced_count": 8, "member_count": 8},
    {"name": "電信", "avg_change_pct": -1.3, "priced_count": 3, "member_count": 3},
]


class TestTemplate:
    def test_deterministic_and_informative(self):
        s1 = template_summary(THEMES, "20261218")
        s2 = template_summary(THEMES, "20261218")
        assert s1 == s2
        assert "20261218" in s1 and "2/4" in s1  # 2 個上漲
        assert "AI 供應鏈 +2.10%" in s1 and "電信 -1.30%" in s1

    def test_empty_themes(self):
        assert "尚無題材" in template_summary([], "20261218")
        assert "尚無題材" in template_summary(
            [{"name": "x", "avg_change_pct": None, "member_count": 1}], "20261218")


class TestGemini:
    def fake_post(self, resp):
        def post(url, payload):
            self.url, self.payload = url, payload
            if isinstance(resp, Exception):
                raise resp
            return resp
        return post

    def test_success(self):
        post = self.fake_post({"candidates": [{"content": {"parts": [{"text": "  摘要文字  "}]}}]})
        out = gemini_summary("KEY", THEMES, "20261218", post=post)
        assert out == "摘要文字"
        assert "gemini-2.5-flash" in self.url and "KEY" in self.url
        assert "題材" in self.payload["contents"][0]["parts"][0]["text"]

    def test_http_error_propagates(self):
        post = self.fake_post(HttpError(403, "bad key"))
        with pytest.raises(HttpError):
            gemini_summary("KEY", THEMES, "20261218", post=post)

    def test_empty_response_raises(self):
        post = self.fake_post({"candidates": []})
        with pytest.raises(ValueError):
            gemini_summary("KEY", THEMES, "20261218", post=post)
