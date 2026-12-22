"""工具执行：框架检查参数、执行操作，并返回日志用 result 与模型用 observation。"""
from __future__ import annotations

import hashlib
import subprocess
from dataclasses import dataclass
from typing import Any

from .llm import Action
from .workspace import Workspace


@dataclass
class ToolOutput:
    result: dict[str, Any]      # 写入 runs.jsonl 的 result 字段
    observation: str            # 返回给模型的信息
    target: str                 # 写入 runs.jsonl 的 target 字段


def signature(action: Action, out: ToolOutput) -> tuple:
    """用于检测重复执行且未获得新信息的情况。

    edit 成功时目标路径相同但补丁内容不同，必须把 diff 内容纳入签名，
    否则同一文件的连续有效修改会被误判为重复。
    """
    diff_sig = ""
    if action.name == "edit":
        diff_sig = hashlib.sha256(str(action.arguments.get("diff", "")).encode("utf-8")).hexdigest()[:10]
    return (action.name, out.target, str(out.result.get("status")), str(out.result.get("hash", "")), diff_sig)


def execute(action: Action, ws: Workspace, command_timeout: int = 120) -> ToolOutput:
    name = action.name
    args = action.arguments

    if name == "search":
        query = args.get("query", "")
        if not isinstance(query, str) or not query.strip():
            return ToolOutput({"status": "error"}, "search 缺少有效参数 query", "")
        obs = ws.search(query)
        return ToolOutput({"status": "ok"}, obs, query)

    if name == "read":
        path = args.get("path", "")
        start, end = args.get("start"), args.get("end")
        target = f"{path}:{start}-{end}"
        if not isinstance(path, str) or not path.strip():
            return ToolOutput({"status": "error"}, "read 缺少有效参数 path", target)
        # V2：容错模型常见的行号错误（缺失/None、start>end），自动纠正并提示
        try:
            start_i, end_i = int(start), int(end)
        except (TypeError, ValueError):
            msg = "read 行号参数无效，请提供整数 start 与 end（从 1 开始）"
            return ToolOutput({"status": "error", "error": msg}, msg, target)
        fixed = ""
        if start_i > end_i:
            start_i, end_i = end_i, start_i
            fixed = "（已自动交换 start/end）"
        target = f"{path}:{start_i}-{end_i}"
        try:
            obs, digest = ws.read(path, start_i, end_i)
        except (TypeError, ValueError, FileNotFoundError) as exc:
            msg = f"read 失败：{exc}"
            return ToolOutput({"status": "error", "error": msg}, msg, target)
        if fixed:
            obs += f"\n{fixed}"
        return ToolOutput({"status": "ok", "hash": digest}, obs, target)

    if name == "edit":
        path = args.get("path", "")
        diff = args.get("diff", "")
        if not isinstance(path, str) or not isinstance(diff, str):
            return ToolOutput({"status": "error", "error": "edit 需要字符串参数 path 和 diff"}, "edit 需要字符串参数 path 和 diff", path)
        try:
            obs = ws.apply_diff(diff)
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            msg = f"edit 失败：{exc}"
            return ToolOutput({"status": "error", "error": msg}, msg, path)
        status = "error" if obs.startswith("补丁") and "失败" in obs else "ok"
        result = {"status": status}
        if status == "error":
            result["error"] = obs[:500]
        return ToolOutput(result, obs, path)

    if name == "run":
        command = args.get("command", "")
        if not isinstance(command, str) or not command.strip():
            return ToolOutput({"status": "error"}, "run 缺少有效参数 command", "")
        code, obs, timed_out = ws.run_command(command, timeout=command_timeout)
        status = "timeout" if timed_out else "ok"
        obs = f"退出码：{code}\n{obs}"
        return ToolOutput({"status": status}, obs, command)

    if name == "finish":
        return ToolOutput({"status": "ok"}, "", "")

    return ToolOutput({"status": "error"}, f"未知工具：{name}", "")
