"""Verify an existing, unchanged pytest node against two committed snapshots."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from uuid import uuid4

from releaseguard_agent.services.change_git import ChangeSnapshot


IMAGE = "releaseguard-review-tests:local"
_NODE = re.compile(r"([\w./-]+\.py)(?:::[A-Za-z_]\w*){1,2}\Z")

# The container receives the tar stream on stdin. Test logs stay in its tmpfs.
_CONTAINER_SCRIPT = """
import hashlib
import os
import subprocess
import sys
import tarfile
import xml.etree.ElementTree as ET
from pathlib import Path

os.mkdir("/tmp/source")
with tarfile.open(fileobj=sys.stdin.buffer, mode="r|") as archive:
    archive.extractall("/tmp/source", filter="data")
test_path = Path("/tmp/source", sys.argv[1].split("::", 1)[0])
if test_path.is_symlink() or not test_path.is_file():
    sys.exit(2)
source = test_path.read_bytes()
blob = f"blob {len(source)}\\0".encode() + source
expected = sys.argv[2]
if hashlib.new("sha1" if len(expected) == 40 else "sha256", blob).hexdigest() != expected:
    sys.exit(2)
env = dict(os.environ, PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTHONPATH=".:src")
with open(os.devnull, "wb") as log:
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         "--junitxml=/tmp/results.xml", "--", sys.argv[1]],
        cwd="/tmp/source", env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
    )
try:
    cases = ET.parse("/tmp/results.xml").findall(".//testcase")
except (ET.ParseError, OSError):
    cases = []
outcome = "unavailable"
if len(cases) == 1 and cases[0].find("error") is None and cases[0].find("skipped") is None:
    failed = cases[0].find("failure") is not None
    if result.returncode == 1 and failed:
        outcome = "failed"
    elif result.returncode == 0 and not failed:
        outcome = "passed"
print(outcome)
"""


def run_snapshot_test(snapshot: ChangeSnapshot, node: str) -> dict[str, str]:
    """Run a selected node against the pinned base and head in local containers."""
    unavailable = {"base": "unavailable", "head": "unavailable"}
    match = _NODE.fullmatch(node)
    if not match or any(part in {"", ".", ".."} for part in match[1].split("/")):
        return {**unavailable, "detail": "请选择单个未参数化的 pytest 测试节点。"}
    docker = shutil.which("docker")
    if docker is None:
        return {**unavailable, "detail": "需要启动 Docker 并构建本地测试镜像。"}
    connection = _local_docker(docker)
    if connection is None:
        return {**unavailable, "detail": "请选择使用本机套接字的 Docker 环境。"}
    try:
        path = match[1]
        blob_id = snapshot.blob_id(snapshot.base, path)
        same_test = blob_id == snapshot.blob_id(snapshot.head, path)
    except ValueError:
        same_test = False
    if not same_test:
        return {**unavailable, "detail": "基线与目标提交必须包含完全相同的测试文件。"}
    base = _run_container(connection, snapshot, snapshot.base, node, blob_id)
    head = _run_container(connection, snapshot, snapshot.head, node, blob_id)
    detail = (
        "未得到可比结果。请检查 Docker、测试镜像、依赖及测试是否能独立运行。"
        if "unavailable" in (base, head)
        else "已在两个独立容器中运行同一个测试节点。"
    )
    return {"base": base, "head": head, "detail": detail}


def _local_docker(docker: str) -> tuple[list[str], dict[str, str]] | None:
    host = os.environ.get("DOCKER_HOST") if not os.environ.get("DOCKER_CONTEXT") else None
    if not host:
        try:
            result = subprocess.run(
                [docker, "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
                capture_output=True, timeout=5, check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        if result.returncode != 0:
            return None
        host = result.stdout.decode("utf-8", errors="replace").strip()
    if not host.startswith(("unix:///", "npipe:////./pipe/")):
        return None
    env = {key: value for key, value in os.environ.items()
           if key.upper() not in {"DOCKER_HOST", "DOCKER_CONTEXT"}}
    return [docker, "--host", host], env


def _run_container(
    connection: tuple[list[str], dict[str, str]],
    snapshot: ChangeSnapshot, commit: str, node: str, blob_id: str,
) -> str:
    docker, env = connection
    name = "releaseguard-review-" + uuid4().hex
    command = [
        *docker, "run", "--rm", "-i", "--name", name, "--pull=never",
        "--network=none", "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges",
        "--user=65532:65532", "--pids-limit=64", "--memory=512m", "--cpus=1",
        "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=96m,mode=1777", "--log-driver=none",
        "--env=HOME=/tmp", "--env=PYTHONDONTWRITEBYTECODE=1",
        "--entrypoint=python", IMAGE, "-I", "-B", "-c", _CONTAINER_SCRIPT, node, blob_id,
    ]
    try:
        result = subprocess.run(
            command, input=snapshot.archive(commit), stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, timeout=45, check=False, env=env,
        )
    except subprocess.TimeoutExpired:
        try:
            subprocess.run(
                [*docker, "rm", "-f", name], capture_output=True,
                timeout=5, check=False, env=env,
            )
        except (OSError, subprocess.TimeoutExpired):
            pass
        return "unavailable"
    except (OSError, ValueError):
        return "unavailable"
    outcome = result.stdout.decode("ascii", errors="replace").strip()
    if result.returncode == 0 and outcome in {"passed", "failed"}:
        return outcome
    return "unavailable"
