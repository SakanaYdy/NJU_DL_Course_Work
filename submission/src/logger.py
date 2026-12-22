"""runs.jsonl / results.jsonl 读写与过程指标计算。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def append_jsonl(path: Path, row: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def compute_metric(metric: str, runs: list[dict[str, Any]], task_id: str, version: str) -> int | None:
    """按题、按版本计算过程指标。

    内置 repeat_reads：位置和哈希均相同的成功 read，从第二次起计为重复。
    """
    scoped = [r for r in runs if r.get("task_id") == task_id and r.get("version") == version]
    if metric == "repeat_reads":
        seen: set[tuple[str, str]] = set()
        repeats = 0
        for r in scoped:
            if r.get("action") == "read" and r.get("result", {}).get("status") == "ok":
                key = (str(r.get("target", "")), str(r["result"].get("hash", "")))
                if key in seen:
                    repeats += 1
                else:
                    seen.add(key)
        return repeats
    return None
