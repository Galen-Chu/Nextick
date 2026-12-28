"""每日題材摘要（FR-12）：Gemini 優先、缺 key／失敗退回確定性樣板。

金鑰只從環境變數來（規則 6：不進前端、不進版控）。任何 Gemini 錯誤（含模型名變動）
都退樣板——摘要失敗不可讓 eod_job 失敗。
"""
from __future__ import annotations

from nextick.adapters.base import http_post_json

GEMINI_URL = ("https://generativelanguage.googleapis.com/v1beta/models/"
              "{model}:generateContent?key={key}")


def market_fact_lines(market: dict | None) -> list[str]:
    """market facts（market_update 的 out["facts"]）→ 呈現行；只含可用部分，不捏造。"""
    m = market or {}
    t = m.get("taiex") or {}
    c = m.get("chips") or {}
    lines: list[str] = []
    if t.get("close") is not None:
        parts = [f"加權指數 {t['close']:,.0f} 點"]
        if t.get("chg_pct") is not None:
            parts.append(f"{t['chg_pct']:+.2f}%")
        if t.get("turnover") is not None:
            parts.append(f"成交值 {t['turnover']:,.0f} 億元")
        lines.append("大盤：" + "、".join(parts) + "。")
    if c.get("advance") is not None and c.get("decline") is not None:
        lines.append(f"廣度：上漲 {c['advance']:,} 家／下跌 {c['decline']:,} 家。")
    lots = []
    if c.get("foreign_net_lots") is not None:
        lots.append(f"外資 {c['foreign_net_lots']:+,} 張")
    if c.get("trust_net_lots") is not None:
        lots.append(f"投信 {c['trust_net_lots']:+,} 張")
    if lots:
        lines.append("法人：" + "、".join(lots) + "。")
    if c.get("tx_net_oi") is not None:
        lines.append(f"外資台指期淨部位：{c['tx_net_oi']:+,} 口。")
    if c.get("pc_oi") is not None:
        lines.append(f"選擇權 Put/Call 比（OI）：{c['pc_oi']:.2f}。")
    return lines


def template_summary(themes: list[dict], date: str, market: dict | None = None) -> str:
    """無 Gemini 時的確定性樣板（同資料同輸出，可測試）。"""
    priced = [t for t in themes if t.get("avg_change_pct") is not None]
    facts = market_fact_lines(market)
    if not priced and not facts:
        return f"{date}：尚無題材報價資料。"
    lines: list[str] = []
    if priced:
        up = sorted(priced, key=lambda t: t["avg_change_pct"], reverse=True)
        adv = sum(1 for t in priced if t["avg_change_pct"] > 0)
        lines.append(f"{date} 盤後：{adv}/{len(priced)} 個題材上漲。")
        lines.append("最強：" + "、".join(
            f"{t['name']} {t['avg_change_pct']:+.2f}%" for t in up[:3]))
        lines.append("最弱：" + "、".join(
            f"{t['name']} {t['avg_change_pct']:+.2f}%" for t in reversed(up[-3:])))
    lines.extend(facts)
    return "\n".join(lines)


def _prompt(themes: list[dict], date: str, market: dict | None = None) -> str:
    lines = [f"{date} 台股收盤後，{len(themes)} 個題材的等權平均漲跌幅："]
    for t in sorted(themes, key=lambda x: x.get("avg_change_pct") or 0, reverse=True):
        pct = t.get("avg_change_pct")
        if pct is not None:
            lines.append(f"- {t['name']}：{pct:+.2f}%（{t.get('priced_count', '?')}/{t.get('member_count', '?')} 檔有價）")
    facts = market_fact_lines(market)
    if facts:
        lines.append("大盤與籌碼事實（eod 步驟 6 market_update 實抓）：")
        lines.extend(f"- {line}" for line in facts)
    lines.append("請用繁體中文寫 150 字內的題材強弱摘要：強勢與弱勢題材各點名 2–3 個、"
                 "整體廣度與大盤各一句話。只依賴上述數據，不要編造數字。")
    return "\n".join(lines)


def gemini_summary(api_key: str, themes: list[dict], date: str,
                   market: dict | None = None, model: str = "gemini-2.5-flash",
                   post=http_post_json) -> str:
    """呼叫 Gemini 產生摘要；任何失敗拋 HttpError（呼叫端退樣板）。"""
    resp = post(GEMINI_URL.format(model=model, key=api_key),
                {"contents": [{"parts": [{"text": _prompt(themes, date, market)}]}]})
    text = ((resp.get("candidates") or [{}])[0]
            .get("content", {}).get("parts", [{}])[0].get("text"))
    if not text:
        raise ValueError("Gemini 回應沒有文字")
    return str(text).strip()
