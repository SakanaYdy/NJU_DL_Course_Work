"""运行入口：按指定版本运行一道题，并把该题的日志和结果写到指定目录。

示例：
    python run.py --instance-id pvlib__pvlib-python-1764 --version V0 \
        --dataset datasets/tasks.jsonl --output-dir E:/code-agent-outputs/single
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from src.dataset import get_instance, make_splits, load_splits_config
from src.harness import run_task
from src.settings import Config, ROOT
from src.workspace import Workspace

DEFAULT_DATASET = "lite"
DEFAULT_CACHE = "datasets/repos"
DEFAULT_SPLITS = ROOT / "splits.json"
DEFAULT_OUTPUT = "E:/code-agent-outputs/single"


def main() -> None:
    parser = argparse.ArgumentParser(description="运行代码智能体框架处理单道 SWE-bench 题目")
    parser.add_argument("--instance-id", required=True, help="题单中的 instance_id")
    parser.add_argument("--version", default="V0", choices=["V0", "V1", "V2"], help="框架版本")
    parser.add_argument("--output-dir", default=DEFAULT_OUTPUT, help="日志与结果输出目录，默认 E:/code-agent-outputs/single")
    parser.add_argument("--dataset", default=DEFAULT_DATASET,
                        help="题目来源：本地 jsonl/json 文件，或 HuggingFace 变体名（lite/verified/full/...）")
    parser.add_argument("--repo-cache", default=DEFAULT_CACHE, help="项目代码缓存目录")
    parser.add_argument("--config", default=None, help="config.json 路径，默认使用项目根目录的 config.json")
    parser.add_argument("--splits", default=str(DEFAULT_SPLITS), help="题量划分配置 splits.json 路径")
    parser.add_argument("--split", default=None, choices=["dev_round_1", "dev_round_2", "test"],
                        help="指定所属批次，并校验 instance_id 是否在该批中")
    parser.add_argument("--limit", type=int, default=None, help="覆盖每题调用上限")
    parser.add_argument("--time-budget", type=float, default=None, help="单题时间预算（秒）")
    args = parser.parse_args()

    config = Config.from_file(Path(args.config) if args.config else None)
    dataset = args.dataset
    if args.split:
        cfg = load_splits_config(args.splits)
        dataset = cfg.get("dataset", args.dataset)
        splits = make_splits(dataset, cfg["sizes"], seed=cfg.get("seed", 42))
        allowed = {t["instance_id"] for t in splits[args.split]}
        if args.instance_id not in allowed:
            raise ValueError(f"{args.instance_id} 不属于批次 {args.split}（共 {len(allowed)} 题）")
    task = get_instance(dataset, args.instance_id)
    ws = Workspace.prepare(task["repo"], task["base_commit"], Path(args.repo_cache))
    row = run_task(
        task=task,
        version=args.version,
        config=config,
        output_dir=Path(args.output_dir),
        ws=ws,
        limit=args.limit,
        time_budget=args.time_budget,
    )
    print(json.dumps({k: v for k, v in row.items() if k != "patch"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
