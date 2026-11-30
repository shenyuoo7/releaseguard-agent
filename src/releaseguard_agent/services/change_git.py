"""Read a selected pair of Git commits without checking them out or running project code."""

from __future__ import annotations

import fnmatch
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path


_REF = re.compile(r"[\w][\w.+/-]*(?:[~^]\d*)*\Z")
_SHA = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")
_PRIVATE_NAMES = (
    ".env*", "*.pem", "*.key", "*.p12", "*.pfx", "id_rsa*", "id_ed25519*",
    "credentials*", ".npmrc", ".pypirc", ".netrc", ".git-credentials", "secrets.*",
)
_PRIVATE_DIRS = (".git", ".ssh", ".aws", ".gnupg", ".runtime", ".kube")
_EXCLUSIONS = tuple(
    f":(top,exclude,icase,glob)**/{pattern}"
    for pattern in (*_PRIVATE_NAMES, *(f"{name}/**" for name in _PRIVATE_DIRS))
)
_SECRET = re.compile(
    r"""(?:\b(?:[\w-]*(?:api[_-]?key|password|passwd|secret|token)|authorization)["']?"""
    r"""\s*[:=]\s*["']?[^\s,;]+|\bbearer\s+[^\s"']+|\b(?:gh[pousr]_|github_pat_|sk-)"""
    r"""[A-Za-z0-9_-]{8,}|\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|\beyJ[\w-]+\.[\w-]+\.[\w-]+"""
    r"""|[a-z][a-z0-9+.-]*://[^\s/:@]+:[^\s/@]+@|[A-Za-z0-9+/]{60,}={0,2})""",
    re.IGNORECASE,
)
_OUTPUT_LIMIT = 24_000
_TRUNCATED = "[输出已截断]"


def redact_output(text: str) -> str:
    """Remove common inline credential forms before model or UI consumption."""
    return _SECRET.sub("[REDACTED]", text)


def _allowed_path(path: str) -> bool:
    parts = path.lower().split("/")
    return (
        0 < len(path) <= 1024
        and not any(ord(ch) < 32 or ch in "\\:" for ch in path)
        and not any(part in {"", ".", "..", *_PRIVATE_DIRS} for part in parts)
        and not any(fnmatch.fnmatchcase(parts[-1], glob) for glob in _PRIVATE_NAMES)
    )


def _output(text: str, truncated: bool) -> str:
    safe = redact_output(text)
    if len(safe) > _OUTPUT_LIMIT:
        safe = safe[:_OUTPUT_LIMIT].rpartition("\n")[0]
        truncated = True
    return f"{safe}\n{_TRUNCATED}".lstrip("\n") if truncated else safe


class ChangeSnapshot:
    def __init__(self, root: Path, base_ref: str, head_ref: str) -> None:
        self.root = Path(root).resolve()
        self._git = shutil.which("git") or ""
        if not self._git or not self.root.is_dir():
            raise ValueError("需要本地 Git 和有效的仓库目录。")
        directory, _ = self._run(["rev-parse", "--show-toplevel"])
        if Path(os.fsdecode(directory).rstrip("\r\n")).resolve() != self.root:
            raise ValueError("请选择 Git 仓库的根目录。")
        self.base = self._resolve(base_ref)
        self.head = self._resolve(head_ref)

    def _resolve(self, ref: str) -> str:
        if not isinstance(ref, str) or len(ref) > 200 or not _REF.fullmatch(ref) or ".." in ref:
            raise ValueError("请使用有效的分支名、提交 SHA 或 HEAD~1。")
        data, _ = self._run(["rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}"])
        sha = data.decode("ascii", errors="replace").strip()
        if not _SHA.fullmatch(sha):
            raise ValueError("找不到指定的 Git 提交。")
        return sha

    def _run(
        self, args: list[str], *, limit: int = 256_000, allow_no_matches: bool = False,
        separator: bytes = b"\n",
    ) -> tuple[bytes, bool]:
        env = {key: val for key, val in os.environ.items() if not key.upper().startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                   GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="", GIT_TERMINAL_PROMPT="0",
                   GIT_OPTIONAL_LOCKS="0", LC_ALL="C")
        argv = [self._git, "--no-pager", "--no-replace-objects", "-C", str(self.root),
                "-c", "core.fsmonitor=false", "-c", "core.quotePath=false",
                "-c", "color.ui=false", *args]
        try:
            with subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, env=env) as process:
                expired = threading.Event()

                def stop() -> None:
                    expired.set()
                    process.kill()

                timer = threading.Timer(10, stop)
                timer.daemon = True
                timer.start()
                try:
                    assert process.stdout is not None
                    data = process.stdout.read(limit + 1)
                    truncated = len(data) > limit
                    if truncated:
                        process.kill()
                    status = process.wait()
                finally:
                    timer.cancel()
                    timer.join()
        except OSError as exc:
            raise ValueError("无法读取本地 Git 仓库。") from exc
        if expired.is_set():
            raise ValueError("Git 调查命令超时。")
        if not truncated and status != 0 and not (allow_no_matches and status == 1):
            raise ValueError("Git 无法读取指定仓库、提交或文件。")
        # Never forward half of a search record, line of source or credential.
        if truncated:
            records, delimiter, _ = data[:limit].rpartition(separator)
            return records + delimiter, True
        return data, False

    def diff(self, path: str | None = None) -> str:
        if path is not None and not _allowed_path(path):
            raise ValueError("只能查看仓库中允许读取的文件差异。")
        selection = "." if path is None else f":(top,literal){path}"
        data, capped = self._run([
            "diff", "--no-ext-diff", "--no-textconv", "--no-renames", "--no-color",
            "--ignore-submodules=all", "--diff-algorithm=myers", "--src-prefix=a/",
            "--dst-prefix=b/", "--unified=3", self.base, self.head, "--", selection, *_EXCLUSIONS,
        ])
        return _output(data.decode("utf-8", errors="replace").rstrip("\n"), capped)

    def changed_paths(self) -> str:
        data, capped = self._run([
            "diff", "--name-only", "-z", "--no-ext-diff", "--no-textconv", "--no-renames",
            "--ignore-submodules=all", self.base, self.head, "--", ".", *_EXCLUSIONS,
        ], separator=b"\0")
        paths = data.decode("utf-8", errors="replace").split("\0")
        return _output("\n".join(path for path in paths[:-1] if _allowed_path(path)), capped)

    def archive(self, commit: str) -> bytes:
        if commit not in {self.base, self.head}:
            raise ValueError("只能归档本次审查的提交。")
        data, capped = self._run(["archive", "--format=tar", commit], limit=32 * 1024**2)
        if capped:
            raise ValueError("提交归档超过 32 MiB，无法运行隔离测试。")
        return data

    def blob_id(self, commit: str, path: str) -> str:
        if commit not in {self.base, self.head} or not _allowed_path(path):
            raise ValueError("无效的测试文件。")
        data, _ = self._run(["rev-parse", "--verify", "--end-of-options", f"{commit}:{path}"])
        return data.decode("ascii").strip()

    def search(self, query: str) -> str:
        if not isinstance(query, str) or not query.strip() or len(query) > 240 or any(ord(c) < 32 for c in query):
            raise ValueError("搜索词必须是单行文字（最多 240 个字符）。")
        data, capped = self._run([
            "grep", "--no-textconv", "--no-color", "--full-name", "-n", "-z", "-I", "-F",
            "-e", query, self.head, "--", ".", *_EXCLUSIONS,
        ], allow_no_matches=True)
        lines = []
        for record in data.decode("utf-8", errors="replace").split("\n"):
            fields = record.split("\0", 2)
            if len(fields) != 3 or not fields[0].startswith(self.head + ":"):
                continue
            path = fields[0][len(self.head) + 1:]
            if _allowed_path(path) and fields[1].isdigit():
                lines.append(f"{path}:{fields[1]}:{fields[2].rstrip(chr(13))}")
        return _output("\n".join(lines), capped)

    def read(self, path: str, start: int = 1, count: int = 50) -> str:
        if not isinstance(path, str) or not _allowed_path(path):
            raise ValueError("只能读取仓库中允许查看的相对文件路径。")
        if type(start) is not int or type(count) is not int or start < 1 or not 1 <= count <= 200:
            raise ValueError("起始行必须为正数，每次可读取 1 至 200 行。")
        data, capped = self._run(["cat-file", "blob", f"{self.head}:{path}"], limit=1_000_000)
        if b"\x00" in data:
            raise ValueError("不支持读取二进制文件。")
        lines = data.decode("utf-8", errors="replace").split("\n")
        if data.endswith(b"\n") or not data:
            lines.pop()
        numbered = (f"{path}:{n}:{line.rstrip(chr(13))}" for n, line in
                    enumerate(lines[start - 1:start - 1 + count], start))
        return _output("\n".join(numbered), capped and start + count - 1 > len(lines))
