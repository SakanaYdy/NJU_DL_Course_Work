"""V0 主循环：build_context、工具调度、逐步日志与补丁保存。"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from . import logger
from .llm import Action, TOOL_SCHEMAS, call_model
from .settings import Config
from .tools import execute, signature
from .workspace import Workspace

SYSTEM_PROMPT = """你是一个代码智能体，要根据需求设计方案、编写代码并检查运行结果。

工作步骤：
1. 先用 search / read 查阅项目代码，理解现有实现与调用关系；
2. 提出实现方案，明确要新增或修改的函数、输入输出和验证方法；
3. 再用 edit 应用标准 unified diff 补丁（git diff 格式）进行编码；
4. 用 run 运行示例或测试检查改动，根据输出定位问题并修正；
5. 确认完成后调用 finish 主动结束。

要求：
- 每一步只选择一个工具调用；
- edit 的 diff 必须是可用的 unified diff（新建文件用 --- /dev/null 与 +++ b/路径），
  @@ 后的 hunk 行数（旧/新行数）要与补丁内容一致，上下文行以空格开头；
- edit 依赖 path 和 diff 两个字符串参数，缺一不可；edit 返回补丁检查失败时，
  必须依据错误信息修正 hunk 行号或上下文后重试，不要跳过；
- 不要编造路径或函数名，先读取确认再修改；
- 若工具报错，依据返回的具体原因修正参数或方法；
- 确认已至少成功应用一次 edit 且改动符合预期后，再调用 finish；
- 若反复执行同一操作却没有获得新信息，换一种方法。
"""


def build_context(task: dict[str, Any], history: list[tuple[Action, dict[str, Any], str]], tools: Any = None) -> list[dict[str, Any]]:
    """决定每一步给模型看什么：题目、工具说明与压缩后的历史。"""
    problem = task.get("problem_statement", "")
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": (
                f"## 任务\ninstance_id: {task.get('instance_id', '')}\n"
                f"repo: {task.get('repo', '')}\n\n"
                f"## 问题描述\n{problem}\n\n"
                "请先查阅代码并给出实现方案，再逐步编码与验证。"
            ),
        },
    ]
    for idx, (action, result, observation) in enumerate(history, 1):
        call_id = f"call_{idx}"
        messages.append({
            "role": "assistant",
            "content": action.text or None,
            "tool_calls": [{
                "id": call_id,
                "type": "function",
                "function": {"name": action.name, "arguments": json.dumps(action.arguments, ensure_ascii=False)},
            }],
        })
        feedback = observation.strip() if observation.strip() else f"状态：{result.get('status', 'ok')}"
        if len(feedback) > 6000:
            feedback = feedback[:3000] + "\n... (输出过长，仅保留关键行) ...\n" + feedback[-3000:]
        messages.append({"role": "tool", "tool_call_id": call_id, "content": feedback})
    return messages


def run_task(
    task: dict[str, Any],
    version: str,
    config: Config,
    output_dir: Path,
    ws: Workspace,
    limit: int | None = None,
    time_budget: float | None = None,
) -> dict[str, Any]:
    """运行一道题，逐步写 runs.jsonl，结束写 results.jsonl，返回该结果行。"""
    output_dir.mkdir(parents=True, exist_ok=True)
    runs_path = output_dir / "runs.jsonl"
    results_path = output_dir / "results.jsonl"

    limit = limit or config.limit
    task_id = task["instance_id"]
    history: list[tuple[Action, dict[str, Any], str]] = []
    seen_signatures: dict[tuple, int] = {}
    start = time.monotonic()
    step = 0
    stop = "limit"
    finish_blocked = 0  # V2：空补丁时拦截 finish 的次数，防止死循环

    for step in range(1, limit + 1):
        if time_budget is not None and time.monotonic() - start > time_budget:
            stop = "timeout"
            step = max(0, step - 1)
            break
        messages = build_context(task, history, tools=TOOL_SCHEMAS)
        try:
            action = call_model(messages, config)
        except Exception as exc:  # 模型调用出错，保留已有日志
            stop = "error"
            step = max(0, step - 1)
            break

        if action.name == "finish":
            # V2：工作区无任何改动时不允许直接 finish，提示先落实代码修改；
            # 最多拦截 2 次，避免模型固执 finish 导致死循环。
            if not ws.git_diff().strip() and finish_blocked < 2:
                finish_blocked += 1
                result = {"status": "error", "error": "空补丁守卫：工作区无改动，禁止 finish"}
                observation = (
                    "拒绝结束：当前工作区没有任何代码改动，说明尚未用 edit 落实修改。"
                    "请先 read 确认目标代码，用 edit 应用补丁，再用 run 验证后重新 finish。"
                )
                target = ""
            else:
                result = {"status": "ok"}
                observation = ""
                target = ""
        else:
            try:
                out = execute(action, ws)
                result, observation, target = out.result, out.observation, out.target
                if action.name == "run":
                    result["exit_code"] = _extract_exit_code(observation)
                sig = signature(action, out)
                seen_signatures[sig] = seen_signatures.get(sig, 0) + 1
                if seen_signatures[sig] >= 2:
                    observation += "\n[提示] 该操作已重复执行且未获得新信息，请换一种方法。"
            except Exception as exc:
                result = {"status": "error"}
                observation = f"工具执行异常：{exc}"
                target = ""

        logger.append_jsonl(runs_path, {
            "task_id": task_id,
            "version": version,
            "step": step,
            "action": action.name,
            "target": target,
            "result": result,
        })
        if action.name == "finish" and result.get("status") == "ok":
            stop = "finish"
            break
        history.append((action, result, observation))

    patch = ws.git_diff()
    runs = logger.read_jsonl(runs_path)
    metric = logger.compute_metric(config.metric, runs, task_id, version)
    row = {
        "task_id": task_id,
        "version": version,
        "steps": step,
        "stop": stop,
        "metric": metric,
        "patch": patch,
    }
    # 同一题同一版本重跑时替换旧结果行
    kept = [r for r in logger.read_jsonl(results_path) if not (r.get("task_id") == task_id and r.get("version") == version)]
    kept.append(row)
    results_path.write_text("", encoding="utf-8")
    for r in kept:
        logger.append_jsonl(results_path, r)
    return row


def _extract_exit_code(observation: str) -> int | None:
    for line in observation.splitlines():
        if line.startswith("退出码："):
            try:
                return int(line.split("：", 1)[1].strip())
            except ValueError:
                return None
    return None
