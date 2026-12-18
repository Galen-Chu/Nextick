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

    def test_market_facts_appended(self):
        market = {"taiex": {"close": 27000.25, "chg_pct": 0.55, "turnover": 4021.0},
                  "chips": {"advance": 3120, "decline": 1504, "foreign_net_lots": -15222,
                            "trust_net_lots": 1200, "tx_net_oi": -35100,
                            "pc_oi": 0.9832}}
        s = template_summary(THEMES, "20261218", market)
        assert "加權指數 27,000 點、+0.55%、成交值 4,021 億元" in s
        assert "上漲 3,120 家／下跌 1,504 家" in s
        assert "外資 -15,222 張、投信 +1,200 張" in s
        assert "-35,100 口" in s and "0.98" in s
        # 部分可用：只有 taiex → 只出大盤行；None 區塊不出現（不捏造）
        s2 = template_summary(THEMES, "20261218", {"taiex": {"close": 27000.25}})
        assert "加權指數 27,000 點" in s2 and "外資" not in s2 and "廣度" not in s2

    def test_market_facts_only_still_renders(self):
        market = {"taiex": {"close": 27000.25, "chg_pct": 0.55}, "chips": None}
        s = template_summary([], "20261218", market)
        assert "尚無題材" not in s and "加權指數 27,000 點" in s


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

    def test_market_facts_in_prompt(self):
        post = self.fake_post({"candidates": [{"content": {"parts": [{"text": "ok"}]}}]})
        market = {"taiex": {"close": 27000.25, "chg_pct": 0.55}, "chips": None}
        gemini_summary("KEY", THEMES, "20261218", market=market, post=post)
        text = self.payload["contents"][0]["parts"][0]["text"]
        assert "大盤與籌碼事實" in text and "加權指數 27,000 點" in text
        # 沒有 market → 不出現事實段
        post2 = self.fake_post({"candidates": [{"content": {"parts": [{"text": "ok"}]}}]})
        gemini_summary("KEY", THEMES, "20261218", post=post2)
        assert "大盤與籌碼事實" not in self.payload["contents"][0]["parts"][0]["text"]

    def test_http_error_propagates(self):
        post = self.fake_post(HttpError(403, "bad key"))
        with pytest.raises(HttpError):
            gemini_summary("KEY", THEMES, "20261218", post=post)

    def test_empty_response_raises(self):
        post = self.fake_post({"candidates": []})
        with pytest.raises(ValueError):
            gemini_summary("KEY", THEMES, "20261218", post=post)
