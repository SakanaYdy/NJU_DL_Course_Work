"""运行入口：按指定版本运行一道题，并把该题的日志和结果写到指定目录。

示例：
    python run.py --instance-id pvlib__pvlib-python-1764 --version V0 \
        --dataset datasets/tasks.jsonl --output-dir runs/v0_dev
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from src.dataset import get_instance
from src.harness import run_task
from src.settings import Config
from src.workspace import Workspace

DEFAULT_DATASET = "lite"
DEFAULT_CACHE = "datasets/repos"


def main() -> None:
    parser = argparse.ArgumentParser(description="运行代码智能体框架处理单道 SWE-bench 题目")
    parser.add_argument("--instance-id", required=True, help="题单中的 instance_id")
    parser.add_argument("--version", default="V0", choices=["V0", "V1", "V2"], help="框架版本")
    parser.add_argument("--output-dir", default="runs/default", help="日志与结果输出目录")
    parser.add_argument("--dataset", default=DEFAULT_DATASET,
                        help="题目来源：本地 jsonl/json 文件，或 HuggingFace 变体名（lite/verified/full/...）")
    parser.add_argument("--repo-cache", default=DEFAULT_CACHE, help="项目代码缓存目录")
    parser.add_argument("--config", default=None, help="config.json 路径，默认使用项目根目录的 config.json")
    parser.add_argument("--limit", type=int, default=None, help="覆盖每题调用上限")
    parser.add_argument("--time-budget", type=float, default=None, help="单题时间预算（秒）")
    args = parser.parse_args()

    config = Config.from_file(Path(args.config) if args.config else None)
    task = get_instance(args.dataset, args.instance_id)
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
