#!/usr/bin/env python3
"""NexTick 快照失敗診斷（PLAN「診斷工具」段的落實）。

讀 Firestore system_runs，攤開最近 N 個交易日「非 ok」輪次的各批錯誤，
並統計錯誤類型（Timeout／連線重置／其他），判斷是逾時參數問題還是來源端不穩。

在 Cloud Shell（已 gcloud auth login）執行：
    python3 tools/diagnose.py <PROJECT_ID> [--days 2] [--all]

--all 連 ok 輪次也列出（看 partial/ok 的分布）。結束碼 0。只用 stdlib。
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import urllib.request

API = "https://firestore.googleapis.com/v1/projects/{project}/databases/(default)/documents/system_runs"
STANDARD_SLOTS = {f"{h:02d}{m:02d}" for h in range(9, 14) for m in (0, 30)}

PATTERNS = [
    ("Timeout", re.compile(r"timeout|timed?\s*out", re.I)),
    ("連線重置", re.compile(r"reset|disconnected|broken pipe|connection aborted", re.I)),
    ("DNS/連線失敗", re.compile(r"name or service|getaddrinfo|connection refused", re.I)),
    ("HTTP 5xx", re.compile(r"\b5\d\d\b|server error", re.I)),
]


def classify(error: str) -> str:
    for name, pat in PATTERNS:
        if pat.search(error or ""):
            return name
    return "其他"


def _scalar(v: dict):
    for k, cast in (("integerValue", int), ("doubleValue", float),
                    ("stringValue", str), ("booleanValue", bool)):
        if k in v:
            return cast(v[k])
    return None


def _array(v: dict) -> list:
    return (v.get("arrayValue") or {}).get("values") or []


def parse_full(fields: dict) -> dict | None:
    """完整欄位（含 batches／errors）；只保留 snapshot 標準時段。"""
    run_id = _scalar(fields.get("run_id") or {})
    status = _scalar(fields.get("status") or {})
    if not run_id or not status:
        return None
    kind = _scalar(fields.get("kind") or {}) or "snapshot"
    slot = _scalar(fields.get("slot") or {}) or str(run_id)[9:13]
    if kind != "snapshot" or slot not in STANDARD_SLOTS:
        return None
    batches = []
    for b in _array(fields.get("batches") or {}):
        bf = (b.get("mapValue") or {}).get("fields") or {}
        batches.append({
            "n": _scalar(bf.get("size") or bf.get("n") or {}),
            "status": _scalar(bf.get("status") or {}) or "",
            "error": _scalar(bf.get("error") or {}) or "",
            "secs": _scalar(bf.get("secs") or {}),
            "batch": _scalar(bf.get("batch") or {}),
            "attempt": _scalar(bf.get("attempt") or {}),
        })
    errors = [_scalar(e.get("mapValue", {}).get("fields", {}).get("error") or {}) or ""
              for e in _array(fields.get("errors") or {})]
    return {
        "date": _scalar(fields.get("date") or {}) or str(run_id)[:8],
        "slot": slot,
        "run_id": run_id,
        "status": status,
        "wall_secs": _scalar(fields.get("wall_secs") or {}),
        "batches": batches,
        "errors": errors,
    }


def timeline(batches: list[dict]) -> str:
    """各次請求的耗時，依發出順序；失敗標錯誤類型，重試加「重」，新版另標批次序號。"""
    out = []
    for b in batches:
        what = f'{b["secs"]:.1f}s' if isinstance(b.get("secs"), (int, float)) else classify(b["error"])
        tag = f'#{b["batch"]}' if b.get("batch") else ""
        out.append(f'{tag}{"重" if (b.get("attempt") or 1) > 1 else ""}{":" if tag else ""}{what}')
    return "　".join(out)


def fetch(project: str, limit: int = 300) -> list[dict]:
    token = subprocess.check_output(
        ["gcloud", "auth", "print-access-token"], text=True).strip()
    url = API.format(project=project) + "?pageSize=100"
    out: list[dict] = []
    while url and len(out) < limit:
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        for d in data.get("documents", []):
            r = parse_full(d.get("fields", {}))
            if r:
                out.append(r)
        pt = data.get("nextPageToken")
        url = (url.split("&pageToken=")[0] + f"&pageToken={pt}") if pt else None
    # 同 slot 取最新一筆
    best: dict[str, dict] = {}
    for r in sorted(out, key=lambda r: r["run_id"]):
        best[f'{r["date"]}{r["slot"]}'] = r
    return sorted(best.values(), key=lambda r: r["run_id"])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="NexTick 快照失敗診斷")
    ap.add_argument("project", help="GCP 專案 ID（如 nextick-517806）")
    ap.add_argument("--days", type=int, default=2, help="往回看幾個交易日（預設 2）")
    ap.add_argument("--all", action="store_true", help="連 ok 輪次也列出")
    args = ap.parse_args(argv)
    try:
        runs = fetch(args.project)
    except Exception as e:
        print(f"✗ 讀取 system_runs 失敗：{e}", file=sys.stderr)
        return 1
    if not runs:
        print("（system_runs 沒有資料）")
        return 0

    dates = sorted({r["date"] for r in runs})[-args.days:]
    runs = [r for r in runs if r["date"] in dates]
    counts: dict[str, int] = {}
    print(f"== {dates[0]}–{dates[-1]} 非 ok 輪次的批次錯誤 ==")
    for r in runs:
        if r["status"] == "ok" and not args.all:
            continue
        wall = f'{r["wall_secs"]:.1f}s' if isinstance(r["wall_secs"], (int, float)) else "-"
        print(f'\n{r["date"]} {r["slot"]} {r["status"]}（wall {wall}）')
        print(f'  各次請求：{timeline(r["batches"])}')
        bad = [b for b in r["batches"] if b.get("error")]
        if not bad and r["status"] != "ok":
            print("  （無批次錯誤紀錄——看 errors 欄位或 Cloud Run log）")
        for b in bad:
            kind = classify(b["error"])
            counts[kind] = counts.get(kind, 0) + 1
            n = b.get("n") or "?"
            print(f'  批次 {n:>3} 檔：{kind}｜{b["error"][:110]}')
        for e in r["errors"]:
            if e and not any(b["error"] == e for b in bad):
                kind = classify(e)
                counts[kind] = counts.get(kind, 0) + 1
                print(f"  其他：{kind}｜{e[:110]}")

    print("\n== 錯誤類型統計 ==")
    for k, v in sorted(counts.items(), key=lambda x: -x[1]):
        print(f"  {k}：{v}")
    if counts:
        top = max(counts, key=counts.get)
        hints = {
            "Timeout": "多為逾時：可考慮拉長單批 timeout 或縮小批次（仍守 ≤40 檔／≥1s 間隔）。",
            "連線重置": "來源端主動重置：維持重試 ≤1 次與退避，觀察是否集中特定時段。",
            "DNS/連線失敗": "Cloud Run 出網路問題：對照該時段 Cloud Run log。",
            "HTTP 5xx": "來源端 5xx：屬來源不穩，保留紀錄即可。",
        }
        print(f"  → 主要類型「{top}」：{hints.get(top, '檢視原始錯誤字串再判斷。')}")
    else:
        print("  （這段期間的非 ok 輪次沒有批次錯誤紀錄）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
