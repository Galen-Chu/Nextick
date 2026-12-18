"""基本面資料合併（FR-13）。

來源：上市估值（證交所 BWIBBU_ALL）、上櫃估值（櫃買 peratio）、上市／上櫃月營收
（MOPS t187ap05）。四份 map 以代號為鍵，觀察清單內的代號才保留；
同代號欄位後到不覆寫已有非 None 值（各來源欄位互補、極少重疊）。
"""
from __future__ import annotations


def merge_fundamentals(codes: list[str], *maps: dict[str, dict]) -> dict[str, dict]:
    """合併多份 {代號: 欄位dict}，只留 codes 內的代號。"""
    out: dict[str, dict] = {}
    for m in maps:
        for code in codes:
            entry_src = m.get(code)
            if not entry_src:
                continue
            entry = out.setdefault(code, {})
            for k, v in entry_src.items():
                if v is not None or k not in entry:
                    entry[k] = v
    return out
