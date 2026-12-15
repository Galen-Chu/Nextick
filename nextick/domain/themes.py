"""題材強弱（§5.4 步驟 4）：成員顯示價漲跌幅等權平均。

沒有漲跌幅的成員（待補／缺值）不計入平均，另以 priced_count 呈現，
避免把缺值當 0% 拉平強弱（規則 3：不捏造數值）。
"""
from __future__ import annotations


def theme_strengths(quotes: dict[str, dict], watchlist: dict) -> list[dict]:
    out: list[dict] = []
    for t in watchlist["themes"]:
        chs = [quotes[c]["change_pct"] for c in t["codes"]
               if c in quotes and quotes[c].get("change_pct") is not None]
        out.append({
            "id": t["id"], "name": t["name"], "role": t["role"],
            "category": t["category"], "driver": t.get("driver", ""),
            "member_count": len(t["codes"]),
            "priced_count": len(chs),
            "avg_change_pct": round(sum(chs) / len(chs), 2) if chs else None,
            "advancers": sum(1 for c in chs if c > 0),
            "decliners": sum(1 for c in chs if c < 0),
        })
    return out
