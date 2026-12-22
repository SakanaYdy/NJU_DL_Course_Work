"""RSI 改进函数：把框架源码、配置与日志交给模型，定位反复出现的问题并生成补丁。

基础版提供完整的调用骨架，实际改进方向由日志决定；生成的补丁应用到框架副本，
由使用者运行与检查后再决定是否采纳。
"""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

from .llm import make_client
from .settings import Config, ROOT, load_env

IMPROVE_PROMPT = """你正在改进一个代码智能体运行框架（Harness）。下面是当前框架的源码、配置以及若干道题的运行日志。

请找出日志中反复出现的问题，定位导致该问题的函数或规则，并给出一个最小的 unified diff 补丁来修复它。
要求：
- 只修改框架源码（src/ 下的 .py 文件），不要改动 config.json 中的模型与调用上限；
- 补丁必须是标准 git diff 格式，能直接通过 git apply 应用；
- 在补丁前用简短文字说明：发现了什么问题、改了哪个函数或规则、预期如何改善下一步行为。

输出格式：先文字说明，再给出 ```diff ... ``` 代码块。
"""


def collect_framework(src_dir: Path) -> str:
    parts = []
    for py in sorted(src_dir.rglob("*.py")):
        parts.append(f"### {py.relative_to(src_dir.parent).as_posix()}\n{py.read_text(encoding='utf-8')}")
    return "\n\n".join(parts)


def collect_logs(runs_path: Path, limit_chars: int = 40000) -> str:
    if not runs_path.exists():
        return "（暂无日志）"
    lines = runs_path.read_text(encoding="utf-8").splitlines()
    text = "\n".join(lines)
    return text[:limit_chars] + ("\n... (日志过长，已截断)" if len(text) > limit_chars else "")


def improve(framework_dir: Path, logs_path: Path, config: Config, copy_dir: Path | None = None) -> str:
    """运行一轮框架改进，返回模型的说明文本；补丁应用到 framework_dir 或 copy_dir。"""
    load_env()
    target = copy_dir or framework_dir
    if copy_dir is not None and copy_dir.exists():
        shutil.rmtree(copy_dir)
    if copy_dir is not None:
        shutil.copytree(framework_dir, copy_dir)

    user_content = (
        "## 当前框架源码\n" + collect_framework(framework_dir / "src") +
        "\n\n## 当前配置\n" + json.dumps(config.raw, ensure_ascii=False, indent=2) +
        "\n\n## 运行日志\n" + collect_logs(logs_path)
    )
    client = make_client()
    model = os.environ.get("IMPROVE_MODEL") or config.model
    resp = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": IMPROVE_PROMPT},
            {"role": "user", "content": user_content},
        ],
        temperature=0.0,
    )
    reply = (resp.choices[0].message.content or "").strip()
    patch = _extract_patch(reply)
    if patch:
        import subprocess
        proc = subprocess.run(
            ["git", "apply", "--check", "-"], cwd=target,
            input=patch, capture_output=True, text=True,
        )
        if proc.returncode == 0:
            subprocess.run(["git", "apply", "-"], cwd=target, input=patch, capture_output=True, text=True)
        else:
            reply += f"\n\n[框架未应用补丁，git apply --check 失败：{proc.stderr.strip()}]"
    else:
        reply += "\n\n[未在模型输出中找到可用的 diff 补丁]"
    return reply


def _extract_patch(text: str) -> str:
    marker = "```diff"
    if marker not in text:
        return ""
    block = text.split(marker, 1)[1]
    if "```" in block:
        block = block.split("```", 1)[0]
    return block.strip() + "\n"
