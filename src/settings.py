"""加载 config.json 与 .env 中的配置。"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

try:
    from dotenv import load_dotenv
except ImportError:  # 未安装 python-dotenv 时退化为手工解析
    load_dotenv = None

ROOT = Path(__file__).resolve().parent.parent


def _parse_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key:
            values[key] = value
    return values


def load_env(env_path: Path | None = None) -> None:
    """从 .env 读取环境变量；PROXY 与 OPENAI_BASE_URL 强制覆盖宿主环境，其余不被覆盖。"""
    path = env_path or (ROOT / ".env")
    values = _parse_env(path)
    for key, value in values.items():
        if key == "PROXY" and value:
            for var in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
                os.environ[var] = value
        elif key == "OPENAI_BASE_URL" and value:
            os.environ[key] = value
        else:
            os.environ.setdefault(key, value)
    # API 接口域名直连，避免被本地代理拦截；从 OPENAI_BASE_URL 动态取 host
    host = urlparse(os.environ.get("OPENAI_BASE_URL", "")).hostname
    if host:
        for var in ("NO_PROXY", "no_proxy"):
            current = os.environ.get(var, "")
            if host not in current:
                os.environ[var] = (current + "," + host).strip(",")


@dataclass
class Config:
    model: str
    params: dict[str, Any]
    limit: int
    metric: str
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_file(cls, path: Path | None = None) -> "Config":
        load_env()
        p = path or (ROOT / "config.json")
        data = json.loads(p.read_text(encoding="utf-8"))
        return cls(
            model=data["model"],
            params=data.get("params", {}),
            limit=int(data["limit"]),
            metric=data.get("metric", "repeat_reads"),
            raw=data,
        )
