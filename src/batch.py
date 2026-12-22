"""并发批量运行一个批次：每题独立 worktree 与独立 results，最后汇总。

    python -m src.batch --split test --version V2 --workers 3 --limit 30 --time-budget 900

每题日志写到 output_dir/tasks/<instance_id>__<version>/，互不干扰；
全部完成后合并为 output_dir/runs.jsonl 与 output_dir/results.jsonl。
默认输出到 E:/code-agent-outputs/<split>_<version小写>/。
"""
from __future__ import annotations

import argparse
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from .dataset import load_splits_config, make_splits
from .harness import run_task
from .logger import append_jsonl, read_jsonl
from .settings import Config, ROOT
from .workspace import Workspace

DEFAULT_SPLITS = ROOT / "splits.json"
DEFAULT_CACHE = ROOT / "datasets" / "repos"
DEFAULT_WORKTREES = ROOT / "datasets" / "worktrees"
# 任务产出默认输出到 E 盘独立文件夹
DEFAULT_OUTPUT_ROOT = Path("E:/code-agent-outputs")
# co.air-outer.com 网关实测并发上限 10，留余量取 8
DEFAULT_WORKERS = 8


def _safe_name(text: str) -> str:
    return "".join(c if c.isalnum() or c in "._-" else "_" for c in text)


def _run_one(
    task: dict, version: str, config: Config, tasks_dir: Path,
    repo_cache: Path, worktree_root: Path, limit: int | None, time_budget: float | None,
) -> dict:
    tid, tag = task["instance_id"], f"{task['instance_id']}__{version}"
    out_dir = tasks_dir / tag
    out_dir.mkdir(parents=True, exist_ok=True)
    res_path = out_dir / "results.jsonl"
    existing = read_jsonl(res_path)
    if any(r.get("task_id") == tid and r.get("version") == version for r in existing):
        return {"task_id": tid, "status": "skip", "step": None}

    ws = None
    try:
        ws = Workspace.prepare(
            task["repo"], task["base_commit"], repo_cache,
            worktree_dir=worktree_root / _safe_name(tag),
        )
        row = run_task(task, version, config, out_dir, ws, limit=limit, time_budget=time_budget)
        return {"task_id": tid, "status": "done", "steps": row["steps"], "stop": row["stop"], "metric": row["metric"]}
    except Exception as exc:
        row = {"task_id": tid, "version": version, "steps": 0, "stop": "error", "metric": None, "patch": ""}
        append_jsonl(res_path, row)
        return {"task_id": tid, "status": "error", "message": f"{type(exc).__name__}: {exc}"}
    finally:
        if ws is not None:
            try:
                ws.cleanup()
            except Exception:
                pass


def run_batch(
    split: str, version: str, output_dir: Path, config: Config,
    splits_file: Path = DEFAULT_SPLITS, repo_cache: Path = DEFAULT_CACHE,
    worktree_root: Path = DEFAULT_WORKTREES, workers: int = DEFAULT_WORKERS,
    limit: int | None = None, time_budget: float | None = None,
) -> None:
    cfg = load_splits_config(splits_file)
    tasks = make_splits(cfg["dataset"], cfg["sizes"], seed=cfg.get("seed", 42))[split]
    tasks_dir = output_dir / "tasks"
    tasks_dir.mkdir(parents=True, exist_ok=True)
    workers = max(1, min(workers, 10))  # 网关并发上限 10
    print(f"批次 {split} / {version}：共 {len(tasks)} 题，并发 {workers}", flush=True)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(_run_one, t, version, config, tasks_dir, repo_cache, worktree_root, limit, time_budget): t
            for t in tasks
        }
        for idx, fut in enumerate(as_completed(futures), 1):
            r = fut.result()
            msg = (f"steps={r['steps']} stop={r['stop']} metric={r['metric']}" if r["status"] == "done"
                   else r.get("message", ""))
            print(f"[{idx}/{len(tasks)}] {r['status'].upper()} {r['task_id']} {msg}", flush=True)

    merge_outputs(tasks_dir, output_dir)


def merge_outputs(tasks_dir: Path, output_dir: Path) -> None:
    """把每题独立日志与结果汇总为 runs.jsonl / results.jsonl。"""
    runs: list[dict] = []
    results: list[dict] = []
    for path in sorted(tasks_dir.rglob("runs.jsonl")):
        runs.extend(read_jsonl(path))
    for path in sorted(tasks_dir.rglob("results.jsonl")):
        results.extend(read_jsonl(path))
    # 按 (task_id, version, step) 稳定排序，保证 runs 顺序可复现
    runs.sort(key=lambda r: (r.get("task_id", ""), r.get("version", ""), int(r.get("step", 0))))
    results.sort(key=lambda r: (r.get("task_id", ""), r.get("version", "")))
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "runs.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in runs), encoding="utf-8"
    )
    (output_dir / "results.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in results), encoding="utf-8"
    )
    print(f"汇总完成：runs.jsonl {len(runs)} 行，results.jsonl {len(results)} 行", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="并发批量运行一个批次")
    parser.add_argument("--split", required=True, choices=["dev_round_1", "dev_round_2", "test"])
    parser.add_argument("--version", required=True, choices=["V0", "V1", "V2"])
    parser.add_argument("--output-dir", default=None,
                        help="输出目录，默认 E:/code-agent-outputs/<split>_<version小写>")
    parser.add_argument("--splits", default=str(DEFAULT_SPLITS))
    parser.add_argument("--repo-cache", default=str(DEFAULT_CACHE))
    parser.add_argument("--worktree-root", default=str(DEFAULT_WORKTREES))
    parser.add_argument("--workers", type=int, default=DEFAULT_WORKERS)
    parser.add_argument("--config", default=None)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--time-budget", type=float, default=None)
    args = parser.parse_args()
    config = Config.from_file(Path(args.config) if args.config else None)
    output_dir = Path(args.output_dir) if args.output_dir else \
        DEFAULT_OUTPUT_ROOT / f"{args.split}_{args.version.lower()}"
    run_batch(
        split=args.split, version=args.version, output_dir=output_dir,
        config=config, splits_file=Path(args.splits), repo_cache=Path(args.repo_cache),
        worktree_root=Path(args.worktree_root), workers=args.workers,
        limit=args.limit, time_budget=args.time_budget,
    )


if __name__ == "__main__":
    main()
