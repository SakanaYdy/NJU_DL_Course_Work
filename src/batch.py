"""批量运行一个批次：逐题准备干净工作区，跳过 results.jsonl 中已有的题。

    python -m src.batch --split dev_round_1 --version V0 \
        --output-dir runs/v0_dev_round_1 --limit 30 --time-budget 900
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .dataset import load_splits_config, make_splits
from .harness import run_task
from .logger import read_jsonl
from .settings import Config, ROOT
from .workspace import Workspace

DEFAULT_SPLITS = ROOT / "splits.json"
DEFAULT_CACHE = ROOT / "datasets" / "repos"


def run_batch(
    split: str,
    version: str,
    output_dir: Path,
    config: Config,
    splits_file: Path = DEFAULT_SPLITS,
    repo_cache: Path = DEFAULT_CACHE,
    limit: int | None = None,
    time_budget: float | None = None,
) -> None:
    cfg = load_splits_config(splits_file)
    tasks = make_splits(cfg["dataset"], cfg["sizes"], seed=cfg.get("seed", 42))[split]
    output_dir.mkdir(parents=True, exist_ok=True)
    done = {(r.get("task_id"), r.get("version")) for r in read_jsonl(output_dir / "results.jsonl")}

    for idx, task in enumerate(tasks, 1):
        tid = task["instance_id"]
        if (tid, version) in done:
            print(f"[{idx}/{len(tasks)}] 跳过已完成 {tid}", flush=True)
            continue
        print(f"[{idx}/{len(tasks)}] 开始 {tid} ({task['repo']})", flush=True)
        try:
            ws = Workspace.prepare(task["repo"], task["base_commit"], repo_cache)
            row = run_task(task, version, config, output_dir, ws, limit=limit, time_budget=time_budget)
            print(f"[{idx}/{len(tasks)}] 完成 {tid}: steps={row['steps']} stop={row['stop']} metric={row['metric']}", flush=True)
        except Exception as exc:
            # 准备阶段失败（如克隆失败）也写一条 error 结果，避免卡住整批
            row = {"task_id": tid, "version": version, "steps": 0, "stop": "error", "metric": None, "patch": ""}
            from .logger import append_jsonl
            append_jsonl(output_dir / "results.jsonl", row)
            print(f"[{idx}/{len(tasks)}] 失败 {tid}: {type(exc).__name__}: {exc}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="批量运行一个批次")
    parser.add_argument("--split", required=True, choices=["dev_round_1", "dev_round_2", "test"])
    parser.add_argument("--version", required=True, choices=["V0", "V1", "V2"])
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--splits", default=str(DEFAULT_SPLITS))
    parser.add_argument("--repo-cache", default=str(DEFAULT_CACHE))
    parser.add_argument("--config", default=None)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--time-budget", type=float, default=None)
    args = parser.parse_args()
    config = Config.from_file(Path(args.config) if args.config else None)
    run_batch(
        split=args.split, version=args.version, output_dir=Path(args.output_dir),
        config=config, splits_file=Path(args.splits), repo_cache=Path(args.repo_cache),
        limit=args.limit, time_budget=args.time_budget,
    )


if __name__ == "__main__":
    main()
