"""按 base_commit 准备项目代码，并提供文件读写、补丁应用与 git diff。"""
from __future__ import annotations

import hashlib
import re
import subprocess
from pathlib import Path


def _run(cmd: list[str], cwd: Path | None = None, timeout: int = 300) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, errors="replace", timeout=timeout)


class Workspace:
    def __init__(self, root: Path):
        self.root = root.resolve()

    @classmethod
    def prepare(cls, repo: str, base_commit: str, cache_dir: Path) -> "Workspace":
        """将 repo 克隆（或复用缓存）并 checkout 到 base_commit。"""
        cache_dir.mkdir(parents=True, exist_ok=True)
        slug = repo.replace("/", "__")
        dest = cache_dir / slug
        if not (dest / ".git").exists():
            url = f"https://github.com/{repo}.git"
            proc = _run(["git", "clone", url, str(dest)], timeout=900)
            if proc.returncode != 0:
                raise RuntimeError(f"克隆 {url} 失败：{proc.stderr.strip()}")
        proc = _run(["git", "checkout", "-f", base_commit], cwd=dest)
        if proc.returncode != 0:
            # 提交可能不在本地历史里，尝试拉取后再 checkout
            _run(["git", "fetch", "--all"], cwd=dest, timeout=900)
            proc = _run(["git", "checkout", "-f", base_commit], cwd=dest)
            if proc.returncode != 0:
                raise RuntimeError(f"checkout {base_commit} 失败：{proc.stderr.strip()}")
        # 清空上一轮运行可能残留的改动与未跟踪文件
        _run(["git", "clean", "-fd"], cwd=dest)
        return cls(dest)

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
        if not diff.strip():
            raise ValueError("空的补丁内容")
        check = _run(["git", "apply", "--check", "-"], cwd=self.root, timeout=60)
        if check.returncode != 0:
            return f"补丁检查失败：{check.stderr.strip() or check.stdout.strip()}"
        proc = _run(["git", "apply", "-"], cwd=self.root, timeout=60)
        if proc.returncode != 0:
            return f"补丁应用失败：{proc.stderr.strip() or proc.stdout.strip()}"
        stat = _run(["git", "diff", "--stat"], cwd=self.root)
        return stat.stdout.strip() or "补丁已应用"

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
