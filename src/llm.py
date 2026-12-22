"""模型调用：OpenAI 兼容接口 + function calling 工具定义。"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any

from openai import OpenAI

from .settings import Config, load_env

TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "search",
            "description": "在项目中搜索关键词或正则表达式，返回文件路径、行号和匹配内容",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string", "description": "搜索关键词或正则"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read",
            "description": "读取指定文件的指定行范围，返回带行号的代码片段",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "相对项目根目录的文件路径"},
                    "start": {"type": "integer", "description": "起始行号（从 1 开始）"},
                    "end": {"type": "integer", "description": "结束行号（含）"},
                },
                "required": ["path", "start", "end"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit",
            "description": "新建文件或应用 unified diff 补丁（git diff 格式）",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "目标文件路径"},
                    "diff": {"type": "string", "description": "标准 unified diff 补丁文本"},
                },
                "required": ["path", "diff"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run",
            "description": "在项目根目录运行示例或测试命令",
            "parameters": {
                "type": "object",
                "properties": {"command": {"type": "string", "description": "shell 命令"}},
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "finish",
            "description": "确认方案已实现并验证后，主动结束本题",
            "parameters": {"type": "object", "properties": {}},
        },
    },
]


@dataclass
class Action:
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)
    text: str = ""  # 模型附带的方法/方案说明


def make_client() -> OpenAI:
    load_env()
    kwargs: dict[str, Any] = {}
    if os.environ.get("OPENAI_API_KEY"):
        kwargs["api_key"] = os.environ["OPENAI_API_KEY"]
    if os.environ.get("OPENAI_BASE_URL"):
        kwargs["base_url"] = os.environ["OPENAI_BASE_URL"]
    return OpenAI(**kwargs)


def call_model(messages: list[dict[str, Any]], config: Config) -> Action:
    """调用模型并返回本步选择的动作；无工具调用时按 finish 处理。"""
    client = make_client()
    resp = client.chat.completions.create(
        model=config.model,
        messages=messages,
        tools=TOOL_SCHEMAS,
        tool_choice="auto",
        **config.params,
    )
    msg = resp.choices[0].message
    text = (msg.content or "").strip()
    calls = getattr(msg, "tool_calls", None)
    if calls:
        call = calls[0]
        try:
            args = json.loads(call.function.arguments or "{}")
        except json.JSONDecodeError:
            args = {}
        return Action(name=call.function.name, arguments=args, text=text)
    # 兜底：部分模型把工具调用写成 JSON 文本
    parsed = _parse_text_action(text)
    if parsed is not None:
        return parsed
    return Action(name="finish", arguments={}, text=text)


def _parse_text_action(text: str) -> Action | None:
    candidate = text
    if "```" in candidate:
        block = candidate.split("```")
        for i in range(1, len(block), 2):
            body = block[i].strip()
            if body.startswith("json"):
                body = body[4:].strip()
            if body.startswith("{"):
                candidate = body
                break
    candidate = candidate.strip()
    if not candidate.startswith("{"):
        return None
    try:
        obj = json.loads(candidate)
    except json.JSONDecodeError:
        return None
    name = obj.get("name") or obj.get("action")
    if name not in {"search", "read", "edit", "run", "finish"}:
        return None
    args = obj.get("arguments") or obj.get("args") or {}
    return Action(name=name, arguments=args if isinstance(args, dict) else {})
