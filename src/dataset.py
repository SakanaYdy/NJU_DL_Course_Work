"""题目加载：支持本地 JSONL 题目文件，以及 HuggingFace SWE-bench 各变体。"""
from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any, Iterable

from .settings import load_env

# 常见 SWE-bench 变体在 HuggingFace 上的数据集名（供后续选题使用，V0 不绑定具体子集）
VARIANTS = {
    "full": "SWE-bench/SWE-bench",
    "lite": "SWE-bench/SWE-bench_Lite",
    "verified": "SWE-bench/SWE-bench_Verified",
    "multilingual": "SWE-bench/SWE-bench_Multilingual",
    "multimodal": "SWE-bench/SWE-bench_Multimodal",
}


def load_instances(source: str | Path, instance_ids: Iterable[str] | None = None) -> list[dict[str, Any]]:
    """加载题目列表。

    source 可以是：
      - 本地 .jsonl / .json 文件路径，每行/每项至少含 instance_id、repo、base_commit、problem_statement；
      - HuggingFace 数据集名（如 SWE-bench/SWE-bench_Lite），此时需要安装 datasets 库。
    instance_ids 给定时只保留这些 instance_id，且保持给定顺序。
    """
    load_env()
    src = str(source)
    if src in VARIANTS:
        rows = _load_from_hf(VARIANTS[src])
    elif Path(src).is_file():
        rows = _load_from_file(Path(src))
    else:
        raise FileNotFoundError(f"找不到题目来源：{src}")

    by_id = {row["instance_id"]: row for row in rows if row.get("instance_id")}
    if instance_ids is None:
        return rows
    return [by_id[i] for i in instance_ids if i in by_id]


def _load_from_file(path: Path) -> list[dict[str, Any]]:
    text = path.read_text(encoding="utf-8").strip()
    if path.suffix.lower() == ".json":
        data = json.loads(text)
        return data if isinstance(data, list) else [data]
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def _load_from_hf(name: str) -> list[dict[str, Any]]:
    try:
        from datasets import load_dataset
    except ImportError as exc:
        raise RuntimeError("加载 HuggingFace 变体需要安装 datasets：pip install datasets") from exc
    ds = load_dataset(name, split="test")
    return [dict(row) for row in ds]


def make_splits(
    source: str | Path,
    sizes: dict[str, int],
    seed: int = 42,
) -> dict[str, list[dict[str, Any]]]:
    """用固定随机种子把题单确定性切成互不重叠的若干批。

    sizes 形如 {"dev_round_1": 30, "dev_round_2": 30, "test": 240}。
    按 instance_id 排序后再 shuffle，保证不同机器、不同运行顺序结果一致。
    """
    rows = load_instances(source)
    rows = sorted(rows, key=lambda r: r["instance_id"])
    random.Random(seed).shuffle(rows)
    total = sum(sizes.values())
    if len(rows) < total:
        raise ValueError(f"题单共 {len(rows)} 题，少于所需 {total} 题")
    splits: dict[str, list[dict[str, Any]]] = {}
    cursor = 0
    for name, count in sizes.items():
        splits[name] = rows[cursor : cursor + count]
        cursor += count
    return splits


def load_splits_config(path: str | Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def get_instance(source: str | Path, instance_id: str) -> dict[str, Any]:
    """按 instance_id 取单题；找不到时报错并列出可选的题号。"""
    rows = load_instances(source)
    for row in rows:
        if row.get("instance_id") == instance_id:
            return row
    sample = [r.get("instance_id") for r in rows[:10]]
    raise KeyError(f"题单中找不到 {instance_id}，前 10 个题号示例：{sample}")
