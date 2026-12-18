"""每日題材摘要（FR-12）：Gemini 優先、缺 key／失敗退回確定性樣板。

金鑰只從環境變數來（規則 6：不進前端、不進版控）。任何 Gemini 錯誤（含模型名變動）
都退樣板——摘要失敗不可讓 eod_job 失敗。
"""
from __future__ import annotations

from nextick.adapters.base import http_post_json

GEMINI_URL = ("https://generativelanguage.googleapis.com/v1beta/models/"
              "{model}:generateContent?key={key}")


def template_summary(themes: list[dict], date: str) -> str:
    """無 Gemini 時的確定性樣板（同資料同輸出，可測試）。"""
    priced = [t for t in themes if t.get("avg_change_pct") is not None]
    if not priced:
        return f"{date}：尚無題材報價資料。"
    up = sorted(priced, key=lambda t: t["avg_change_pct"], reverse=True)
    adv = sum(1 for t in priced if t["avg_change_pct"] > 0)
    lines = [f"{date} 盤後：{adv}/{len(priced)} 個題材上漲。"]
    lines.append("最強：" + "、".join(
        f"{t['name']} {t['avg_change_pct']:+.2f}%" for t in up[:3]))
    lines.append("最弱：" + "、".join(
        f"{t['name']} {t['avg_change_pct']:+.2f}%" for t in reversed(up[-3:])))
    return "\n".join(lines)


def _prompt(themes: list[dict], date: str) -> str:
    lines = [f"{date} 台股收盤後，15 個題材的等權平均漲跌幅（官方收盤價）："]
    for t in sorted(themes, key=lambda x: x.get("avg_change_pct") or 0, reverse=True):
        pct = t.get("avg_change_pct")
        if pct is not None:
            lines.append(f"- {t['name']}：{pct:+.2f}%（{t.get('priced_count', '?')}/{t.get('member_count', '?')} 檔有價）")
    lines.append("請用繁體中文寫 150 字內的題材強弱摘要：強勢與弱勢題材各點名 2–3 個、"
                 "整體廣度一句話。只依賴上述數據，不要編造數字。")
    return "\n".join(lines)


def gemini_summary(api_key: str, themes: list[dict], date: str,
                   model: str = "gemini-2.5-flash", post=http_post_json) -> str:
    """呼叫 Gemini 產生摘要；任何失敗拋 HttpError（呼叫端退樣板）。"""
    resp = post(GEMINI_URL.format(model=model, key=api_key),
                {"contents": [{"parts": [{"text": _prompt(themes, date)}]}]})
    text = ((resp.get("candidates") or [{}])[0]
            .get("content", {}).get("parts", [{}])[0].get("text"))
    if not text:
        raise ValueError("Gemini 回應沒有文字")
    return str(text).strip()
