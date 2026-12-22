"""题单导出与日志/结果合并工具。

    python -m src.pipeline export            # 按 splits.json 导出三批题单
    python -m src.pipeline merge --runs-dir runs --out-dir .   # 合并正式运行日志与结果
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .dataset import load_splits_config, make_splits
from .logger import read_jsonl
from .settings import ROOT

DEFAULT_SPLITS = ROOT / "splits.json"


def export_splits(splits_file: Path = DEFAULT_SPLITS, out_dir: Path | None = None) -> None:
    cfg = load_splits_config(splits_file)
    out_dir = out_dir or (ROOT / "datasets" / "splits")
    out_dir.mkdir(parents=True, exist_ok=True)
    splits = make_splits(cfg["dataset"], cfg["sizes"], seed=cfg.get("seed", 42))
    for name, rows in splits.items():
        path = out_dir / f"{name}.jsonl"
        with path.open("w", encoding="utf-8") as f:
            for row in rows:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        print(f"{name}: {len(rows)} 题 -> {path}")
    total = sum(cfg["sizes"].values())
    print(f"合计 {total} 题，results.jsonl 预期行数 {total + cfg['sizes']['test']}（seed={cfg.get('seed', 42)}）")


def merge_outputs(runs_dir: Path, out_dir: Path) -> None:
    """合并各批次的 runs.jsonl / results.jsonl；同题同版本只保留一条结果。"""
    runs: list[dict] = []
    results: dict[tuple[str, str], dict] = {}
    for path in sorted(runs_dir.rglob("runs.jsonl")):
        runs.extend(read_jsonl(path))
    for path in sorted(runs_dir.rglob("results.jsonl")):
        for row in read_jsonl(path):
            results[(row["task_id"], row["version"])] = row
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "runs.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in runs), encoding="utf-8"
    )
    (out_dir / "results.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in results.values()), encoding="utf-8"
    )
    print(f"合并完成：runs.jsonl {len(runs)} 行，results.jsonl {len(results)} 行")


def main() -> None:
    parser = argparse.ArgumentParser(description="题单导出与结果合并")
    sub = parser.add_subparsers(dest="cmd", required=True)
    exp = sub.add_parser("export", help="导出三批题单")
    exp.add_argument("--splits", default=str(DEFAULT_SPLITS))
    exp.add_argument("--out-dir", default=None)
    mrg = sub.add_parser("merge", help="合并 runs/results")
    mrg.add_argument("--runs-dir", default="E:/code-agent-outputs")
    mrg.add_argument("--out-dir", default=str(ROOT))
    args = parser.parse_args()
    if args.cmd == "export":
        export_splits(Path(args.splits), Path(args.out_dir) if args.out_dir else None)
    else:
        merge_outputs(Path(args.runs_dir), Path(args.out_dir))


if __name__ == "__main__":
    main()
