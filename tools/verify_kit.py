#!/usr/bin/env python3
"""檢查 NexTick dev kit 是否完整一致，並執行參考實作的離線測試。

用法（在 repo 根目錄）：
    python3 tools/verify_kit.py（Windows 用 python）
只用標準函式庫，不連網。全部通過回傳 0。
"""
import json
import pathlib
import re
import subprocess
import sys

KIT = pathlib.Path(__file__).resolve().parents[1]
REQUIRED = ["README.md", "LICENSE", ".gitignore", "CLAUDE.md", "AGENTS.md", "NexTick_Spec.md", "config/watchlist.json", "evidence/gate1_results.json",
            "reference/probe_gate1.py", "reference/test_probe_gate1.py", "reference/README.md",
            "reference/Dockerfile", "reference/deploy_job.sh", "docs/PLAN.md"]
EXPECTED_CODES = 118
EXPECTED_THEMES = 17
GATE1_CODES = 101  # 關卡 1 實測當時的檔數；reference/ 與 evidence/ 是當時的紀錄，不隨清單擴充改動
EXPECTED_CATEGORIES = 4
RETIRED_CODES = {"5371", "6806"}  # 5371 → 3718（股份轉換）、6806 已下市

problems = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        problems.append(msg)


print("1. 檔案齊全")
for rel in REQUIRED:
    check((KIT / rel).is_file(), rel)

print("2. config/watchlist.json")
w = json.loads((KIT / "config/watchlist.json").read_text(encoding="utf-8"))
themes, cats, codes = w["themes"], w["categories"], w["unique_codes"]
check(len(themes) == EXPECTED_THEMES, f"題材數 {len(themes)} == {EXPECTED_THEMES}")
check(len(cats) == EXPECTED_CATEGORIES, f"分類數 {len(cats)} == {EXPECTED_CATEGORIES}")
check(len(codes) == len(set(codes)) == EXPECTED_CODES, f"不重複代號 {len(set(codes))} == {EXPECTED_CODES}")
check(all(re.fullmatch(r"\d{4,6}", c) for c in codes), "代號皆為 4–6 位數字")
check(not (RETIRED_CODES & set(codes)), "不含已失效代號 5371、6806")
theme_codes = {c for t in themes for c in t["codes"]}
check(theme_codes == set(codes), "unique_codes 與各題材成員一致")
theme_ids = [t["id"] for t in themes]
cat_theme_ids = [i for c in cats for i in c["themes"]]
check(sorted(theme_ids) == sorted(cat_theme_ids), "每個題材恰屬一個分類")
check(all(t["category"] in {c["id"] for c in cats} for t in themes), "題材的 category 欄位有效")
check({c["role"] for c in cats} == {"core", "satellite"}, "分類角色只有 core／satellite")

print("3. 參考實作的代號都在 watchlist 內")
sys.path.insert(0, str(KIT / "reference"))
import probe_gate1 as probe  # noqa: E402
check(len(probe.all_codes()) == GATE1_CODES and set(probe.all_codes()) <= set(codes),
      f"probe_gate1.WATCHLIST 的 {GATE1_CODES} 檔都在 config/watchlist.json")

print("4. NexTick_Spec.md 關鍵數字")
h = (KIT / "NexTick_Spec.md").read_text(encoding="utf-8")
for needle in ["118 檔", "0,30 9-13 * * 1-5", "40 14 * * 1-5", "批次 40", "price_kind",
               "附錄 A：功能需求", "附錄 B：非功能需求", "13. 變更紀錄"]:
    check(needle in h, f"含「{needle}」")
check("120 檔" not in h, "沒有過時的「120 檔」")
check(not (KIT / "HANDOFF.md").exists() and not (KIT / "watchlist.json").exists(), "已無舊檔 HANDOFF.md、根目錄 watchlist.json")
check("Galen-Chu/Nextick" in h and "5.7 引用 TASK-Schedule 程式碼的規則" in h, "Spec 註明獨立 repo 與程式碼引用規則")
check("TASK-Schedule/\n" not in h and "NexTick/" not in h, "Spec 沒有舊的同 repo 目錄結構")
check("MIT License" in (KIT / "LICENSE").read_text(encoding="utf-8"), "LICENSE 為 MIT")
c = (KIT / "CLAUDE.md").read_text(encoding="utf-8")
check("NexTick_Spec.md" in c and "HANDOFF" not in c, "CLAUDE.md 指向 NexTick_Spec.md")

print("5. 實測證據")
ev = json.loads((KIT / "evidence/gate1_results.json").read_text(encoding="utf-8"))
intraday = [r for r in ev["runs"] if r["session"].startswith("盤中")]
check(ev["verdict"] == "PASS", "關卡 1 判定 PASS")
check(all(r["mis_blocked"] == 0 for r in ev["runs"]), "所有實測 MIS 被擋 0 次")
check(all(r["mis_coverage"] == 1.0 and r["resolved"] == GATE1_CODES for r in intraday),
      f"盤中每次都取得 {GATE1_CODES}/{GATE1_CODES}")

print("6. 參考實作離線測試")
# 子程序 stdout 是管線，Windows 地區編碼（如 cp950）編不了 ✗ 等字元 → 固定 UTF-8
import os
env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
res = subprocess.run([sys.executable, "-m", "unittest", "test_probe_gate1"], cwd=KIT / "reference",
                     capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
tail = ((res.stderr or res.stdout) or "").strip().splitlines()[-1:]
check(res.returncode == 0, f"unittest {' '.join(tail)}")

print()
if problems:
    print(f"未通過 {len(problems)} 項")
    sys.exit(1)
print("全部通過")
