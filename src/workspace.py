"""按 base_commit 准备项目代码，并提供文件读写、补丁应用与 git diff。

并发安全：每个 repo 只克隆一次到 cache_dir，每道题用独立的 git worktree 隔离，
避免并发运行同 repo 的不同题时互相 checkout / clean。
"""
from __future__ import annotations

import hashlib
import re
import subprocess
import threading
from pathlib import Path
from typing import Any

_LOCKS_GUARD = threading.Lock()
_REPO_LOCKS: dict[str, threading.Lock] = {}


def _repo_lock(key: str) -> threading.Lock:
    with _LOCKS_GUARD:
        return _REPO_LOCKS.setdefault(key, threading.Lock())


def _run(
    cmd: list[str], cwd: Path | None = None, timeout: int = 300,
    input_text: str | None = None,
) -> subprocess.CompletedProcess:
    # 有 stdin 输入时用 input 传入；否则显式接 DEVNULL，
    # 避免 git apply - 等命令阻塞等待输入至超时。
    kwargs: dict[str, Any] = {"capture_output": True, "text": True, "errors": "replace", "timeout": timeout}
    if input_text is not None:
        kwargs["input"] = input_text
    else:
        kwargs["stdin"] = subprocess.DEVNULL
    return subprocess.run(cmd, cwd=cwd, **kwargs)


class Workspace:
    def __init__(self, root: Path, repo_path: Path | None = None):
        self.root = root.resolve()
        self.repo_path = repo_path.resolve() if repo_path else None

    @classmethod
    def prepare(
        cls, repo: str, base_commit: str, cache_dir: Path,
        worktree_dir: Path | None = None,
    ) -> "Workspace":
        """克隆（或复用缓存）repo，并为本题创建独立 worktree 到 base_commit。"""
        cache_dir = cache_dir.resolve()
        cache_dir.mkdir(parents=True, exist_ok=True)
        slug = repo.replace("/", "__")
        repo_path = cache_dir / slug
        lock = _repo_lock(slug)

        with lock:
            if not (repo_path / ".git").exists():
                url = f"https://github.com/{repo}.git"
                proc = _run(["git", "clone", url, str(repo_path)], timeout=1800)
                if proc.returncode != 0:
                    raise RuntimeError(f"克隆 {url} 失败：{proc.stderr.strip()}")
            check = _run(["git", "cat-file", "-e", f"{base_commit}^{{commit}}"], cwd=repo_path)
            if check.returncode != 0:
                proc = _run(["git", "fetch", "--all"], cwd=repo_path, timeout=1800)
                if proc.returncode != 0:
                    raise RuntimeError(f"获取 {base_commit} 失败：{proc.stderr.strip()}")
            if worktree_dir is not None:
                wt_path = worktree_dir.resolve()
            else:
                wt_path = (cache_dir.parent / "worktrees" / slug).resolve()
            wt_path.parent.mkdir(parents=True, exist_ok=True)
            if (wt_path / ".git").exists():
                _run(["git", "worktree", "remove", "--force", str(wt_path)], cwd=repo_path)
            elif wt_path.exists():
                import shutil
                shutil.rmtree(wt_path)
            proc = _run(
                ["git", "worktree", "add", "--detach", str(wt_path), base_commit],
                cwd=repo_path, timeout=600,
            )
            if proc.returncode != 0:
                raise RuntimeError(f"worktree add {base_commit} 失败：{proc.stderr.strip()}")
        return cls(wt_path, repo_path)

    def cleanup(self) -> None:
        """移除本题 worktree，释放磁盘空间。"""
        if self.repo_path is None:
            return
        with _repo_lock(self.repo_path.name):
            _run(["git", "worktree", "remove", "--force", str(self.root)], cwd=self.repo_path)

    def _safe_path(self, rel: str) -> Path:
        p = (self.root / rel).resolve()
        if self.root not in p.parents and p != self.root:
            raise ValueError(f"路径越出项目根目录：{rel}")
        return p

    def search(self, query: str, max_hits: int = 80) -> str:
        try:
            pattern = re.compile(query)
        except re.error:
            pattern = re.compile(re.escape(query))
        skip_dirs = {".git", "__pycache__", ".tox", "node_modules", "build", "dist"}
        hits: list[str] = []
        for path in sorted(self.root.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(self.root)
            if any(part in skip_dirs for part in rel.parts):
                continue
            if path.stat().st_size > 2_000_000:
                continue
            try:
                lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            for lineno, line in enumerate(lines, 1):
                if pattern.search(line):
                    hits.append(f"{rel.as_posix()}:{lineno}:{line.strip()[:300]}")
                    if len(hits) >= max_hits:
                        return "\n".join(hits) + f"\n... (截断，最多 {max_hits} 条)"
        return "\n".join(hits) if hits else "无匹配结果"

    def read(self, path: str, start: int, end: int) -> tuple[str, str]:
        """返回 (带行号的代码片段, 内容哈希)；哈希仅对原始内容计算。"""
        p = self._safe_path(path)
        if not p.is_file():
            raise FileNotFoundError(f"文件不存在：{path}")
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        start = max(1, int(start))
        end = min(len(lines), int(end))
        if start > end:
            raise ValueError(f"行号范围无效：{start}-{end}（文件共 {len(lines)} 行）")
        chunk = "\n".join(lines[start - 1 : end])
        digest = hashlib.sha256(chunk.encode("utf-8")).hexdigest()[:8]
        numbered = "\n".join(f"{i}\t{lines[i - 1]}" for i in range(start, end + 1))
        return numbered, digest

    def apply_diff(self, diff: str) -> str:
        """应用 unified diff 补丁；成功返回改动摘要，失败返回原因。"""
        diff = self._normalize_diff(diff)
        if not diff.strip():
            raise ValueError("空的补丁内容")
        # 通过 stdin 把补丁内容传给 git apply（git apply - 从 stdin 读补丁）。
        # 逐级放宽：严格 → --recount 重算 hunk 行数 → 忽略空白差异 → 允许零上下文。
        for flags in (
            [],
            ["--recount"],
            ["--recount", "--ignore-whitespace"],
            ["--recount", "--unidiff-zero", "--ignore-whitespace"],
        ):
            check = _run(["git", "apply", "--check", *flags, "-"], cwd=self.root, timeout=60, input_text=diff)
            if check.returncode != 0:
                continue
            proc = _run(["git", "apply", *flags, "-"], cwd=self.root, timeout=60, input_text=diff)
            if proc.returncode == 0:
                stat = _run(["git", "diff", "--stat"], cwd=self.root)
                return stat.stdout.strip() or "补丁已应用"
            last_err = proc.stderr.strip() or proc.stdout.strip()
            break
        else:
            last_err = check.stderr.strip() or check.stdout.strip()
        return (
            f"补丁检查失败：{last_err}\n"
            "提示：请先用 read 重新读取目标文件当前的实际上下文行，"
            "保证 @@ 位置与每行的前导空格/增减符号完全对应后再应用。"
        )

    @staticmethod
    def _normalize_diff(diff: str) -> str:
        """修补模型生成补丁的常见格式问题：CRLF、缺失末尾换行、---/+++ 前多余空行。"""
        diff = diff.replace("\r\n", "\n")
        lines = diff.split("\n")
        # 定位第一个 --- / +++ 头，去掉其前的说明性文字
        start = 0
        for i, line in enumerate(lines):
            if line.startswith("--- ") or line.startswith("diff --git "):
                start = i
                break
        diff = "\n".join(lines[start:]).lstrip("\n")
        # git apply 要求补丁以换行结尾
        if diff and not diff.endswith("\n"):
            diff += "\n"
        return diff

    def run_command(self, command: str, timeout: int = 120) -> tuple[int, str, bool]:
        """在项目根目录运行命令，返回 (退出码, 关键输出, 是否超时)。"""
        try:
            proc = subprocess.run(
                command, shell=True, cwd=self.root, capture_output=True,
                text=True, errors="replace", timeout=timeout,
            )
        except subprocess.TimeoutExpired as exc:
            out = (exc.stdout or b"") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            text = out.decode("utf-8", "replace") if isinstance(out, bytes) else out
            return 124, (text[-4000:] + "\n... (命令超时)"), True
        combined = (proc.stdout or "") + (("\n" + proc.stderr) if proc.stderr else "")
        lines = combined.splitlines()
        if len(lines) > 120:
            combined = "\n".join(lines[:60] + ["... (截断) ..."] + lines[-60:])
        return proc.returncode, combined[-8000:], False

    def git_diff(self) -> str:
        """返回相对 base_commit 的完整补丁（含未跟踪新文件）。"""
        _run(["git", "add", "-N", "-A"], cwd=self.root)
        proc = _run(["git", "diff"], cwd=self.root)
        return proc.stdout
