#!/usr/bin/env python3
"""NexTick 階段 1 驗收檢查（Spec §9；PLAN 優化候選 O2）。

讀 Firestore system_runs，彙整最近 N 個交易日的判定表：
  - 每日 10 輪（09:00–13:30 每 30 分）至少 9 次 status=ok
    （partial／failed／blocked／交易日的 skipped_closed 都不算成功）
  - 每輪 wall_secs ≤ 120（2026-12-18 使用者裁決）
  - 0 次 403/429（mis_blocked）
整天皆 skipped_closed 的日期視為休市，不計入判定。

在 Cloud Shell（已 gcloud auth login）執行：
    python3 tools/acceptance.py <PROJECT_ID> [--days 2]

結束碼：0＝通過、2＝未通過、1＝執行錯誤。只用 stdlib；
資料經 Firestore REST API（token 取自 gcloud CLI），與部署環境無關。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import urllib.request

API = "https://firestore.googleapis.com/v1/projects/{project}/databases/(default)/documents/system_runs"
OK_MIN = 9          # 每日至少 9 次 ok
SLOTS_PER_DAY = 10  # 09:00–13:30 每 30 分
WALL_MAX = 120.0
LEGACY_EXPECTED = 101  # 2026-12-28 擴充前的 run 沒有 expected 欄位
STANDARD_SLOTS = {f"{h:02d}{m:02d}" for h in range(9, 14) for m in (0, 30)}


def _val(f: dict):
    """Firestore REST 型別值 → 純量。"""
    for k, cast in (("integerValue", int), ("doubleValue", float),
                    ("stringValue", str), ("booleanValue", bool)):
        if k in f:
            return cast(f[k])
    return None


def parse_run(fields: dict) -> dict | None:
    """REST 文件的 fields → run 摘要；缺 run_id 或 status 視為無效。"""
    run_id = _val(fields.get("run_id") or {})
    status = _val(fields.get("status") or {})
    if not run_id or not status:
        return None
    return {
        "run_id": run_id,
        "kind": _val(fields.get("kind") or {}) or "snapshot",
        "date": _val(fields.get("date") or {}) or str(run_id)[:8],
        "slot": _val(fields.get("slot") or {}) or str(run_id)[9:13],
        "status": status,
        "wall_secs": _val(fields.get("wall_secs") or {}),
        "resolved": _val(fields.get("resolved") or {}),
        "expected": _val(fields.get("expected") or {}) or LEGACY_EXPECTED,
        "mis_blocked": _val(fields.get("mis_blocked") or {}) or 0,
        "started_at": _val(fields.get("started_at") or {}) or "",
    }


def _day_report(date: str, runs: list[dict]) -> dict:
    n = len(runs)
    ok = sum(1 for r in runs if r["status"] == "ok")
    full = sum(1 for r in runs if r["status"] == "ok" and r["resolved"] == r["expected"])
    walls = [r["wall_secs"] for r in runs if r["wall_secs"] is not None]
    blocked = sum(r["mis_blocked"] or 0 for r in runs) + \
        sum(1 for r in runs if r["status"] == "blocked")
    closed = n > 0 and all(r["status"] == "skipped_closed" for r in runs)
    if closed:
        verdict = "休市（不計）"
    elif n < SLOTS_PER_DAY:
        verdict = "資料不足"  # 部署當日等未滿 10 輪
    elif ok >= OK_MIN and walls and max(walls) <= WALL_MAX and blocked == 0:
        verdict = "PASS"
    else:
        verdict = "FAIL"
    return {"date": date, "n": n, "ok": ok, "full": full,
            "max_wall": max(walls) if walls else None, "blocked": blocked,
            "verdict": verdict}


def evaluate(runs: list[dict], days: int = 2) -> dict:
    """判定主邏輯（純函式，供測試）：runs 為 parse_run 的輸出。"""
    counted = {}
    for r in runs:
        if r["kind"] != "snapshot" or r["slot"] not in STANDARD_SLOTS:
            continue
        key = (r["date"], r["slot"])
        if key not in counted or r["started_at"] > counted[key]["started_at"]:
            counted[key] = r  # 同 slot 多次執行取最新一筆
    by_date: dict[str, list[dict]] = {}
    for (date, _slot), r in counted.items():
        by_date.setdefault(date, []).append(r)
    reports = [_day_report(d, rs) for d, rs in sorted(by_date.items())]
    # 判定窗口只取「可判定」的完整交易日；休市與資料不足（部署當日）僅列在表中
    judged = [r for r in reports if r["verdict"] in ("PASS", "FAIL")]
    window = judged[-days:] if days > 0 else []
    if len(window) < days:
        overall = "樣本不足"
    elif all(r["verdict"] == "PASS" for r in window):
        overall = "PASS"
    else:
        overall = "FAIL"
    return {"days": reports, "window": window, "overall": overall}


def fetch_runs(project: str, limit: int = 300) -> list[dict]:
    """從 Firestore REST 讀 system_runs（需 gcloud 已登入）。"""
    token = subprocess.check_output(
        ["gcloud", "auth", "print-access-token"], text=True).strip()
    url = API.format(project=project) + "?pageSize=100"
    fields: list[dict] = []
    while url and len(fields) < limit:
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        fields.extend(d.get("fields", {}) for d in data.get("documents", []))
        token_param = data.get("nextPageToken")
        url = (url.split("&pageToken=")[0] + f"&pageToken={token_param}") if token_param else None
    return [r for r in (parse_run(f) for f in fields) if r]


def _fmt(report: dict) -> str:
    wall = f"{report['max_wall']:.1f}s" if report["max_wall"] is not None else "-"
    return (f"{report['date']}　輪數 {report['n']:>2}　ok {report['ok']:>2}"
            f"　全數取得 {report['full']:>2}　最長 {wall:>7}　403/429 {report['blocked']}"
            f"　→ {report['verdict']}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="NexTick 階段 1 驗收檢查（Spec §9）")
    ap.add_argument("project", help="GCP 專案 ID（如 nextick-517806）")
    ap.add_argument("--days", type=int, default=2, help="判定天數（預設 2 個交易日）")
    args = ap.parse_args(argv)
    try:
        runs = fetch_runs(args.project)
    except Exception as e:  # gcloud 未登入、網路、權限
        print(f"✗ 讀取 system_runs 失敗：{e}", file=sys.stderr)
        return 1
    if not runs:
        print("（system_runs 沒有資料）")
        return 1
    result = evaluate(runs, days=args.days)
    print(f"system_runs 共 {len(runs)} 筆（snapshot、標準時段）判定：\n")
    for r in result["days"]:
        print("  " + _fmt(r))
    print(f"\n最近 {args.days} 個交易日（不含休市）："
          + "、".join(r["date"] for r in result["window"] or ["—"]))
    print(f"判定：{result['overall']}")
    return {"PASS": 0, "FAIL": 2}.get(result["overall"], 1)


if __name__ == "__main__":
    sys.exit(main())
