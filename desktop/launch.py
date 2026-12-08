"""Launch the installed DSH host with ReleaseGuard's private profile and browser window."""

import argparse
from contextlib import contextmanager
import ctypes
import json
import os
from pathlib import Path
import queue
import re
import shutil
import subprocess
import sys
import threading
from urllib.parse import urlsplit


DESKTOP = Path(__file__).resolve().parent
DEFAULT_INSTALL = Path("E:/A_Software/DSH/DSH_local")
DEFAULT_PORT = 38473
DEFAULT_STATE = DESKTOP.parent / ".runtime" / "harness"
SAMPLE_WORKSPACE = DESKTOP.parent / "sample_projects" / "fastapi_bad_project"
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def prepare(state, workspace=None):
    """Compose a JSON-compatible YAML patch for the shipped web profile."""
    state.mkdir(parents=True, exist_ok=True)
    overlay = state / "releaseguard.patch.yml"
    directory = (workspace or SAMPLE_WORKSPACE).resolve()
    if not directory.is_dir():
        raise RuntimeError(f"工作区目录不存在：{directory}")
    disabled = (
        "preset-ptc", "preset-minimal", "preset-cordis", "tool-working-directory",
        "ui-sidebar-terminal", "terminal-controller", "ui-brand-official",
        "ui-permission", "ui-agent-preset", "ui-plugin-manager", "ui-settings-plugins",
    )
    rows = [{"id": name, "disabled": True} for name in disabled]
    rows.extend([
        {"id": "approval", "config": {"policy": "ask"}},
        {"id": "preset-standard", "config": {
            "id": "standard", "name": "ReleaseGuard", "order": 1,
            "description": "发布前审查、验证与报告",
            "plugins": [
                {"id": "persona", "name": "@deepseek-ai/dsh-persona",
                 "config": {"prefix": "You are ReleaseGuard, a release review assistant."}},
                {"id": "releaseguard-review", "name": (DESKTOP / "plugin.cjs").as_uri()},
            ],
        }},
        {"insert": [{"id": "releaseguard-brand",
                     "name": (DESKTOP / "brand" / "host.cjs").as_uri(),
                     "config": {"workspace": str(directory), "explicitWorkspace": workspace is not None}}]},
    ])
    contents = json.dumps(rows, ensure_ascii=False, indent=2) + "\n"
    if not overlay.exists() or overlay.read_text(encoding="utf-8") != contents:
        draft = overlay.with_suffix(f".{os.getpid()}.tmp")
        draft.write_text(contents, encoding="utf-8")
        draft.replace(overlay)
    return overlay


def locate_host():
    configured = os.environ.get("RELEASEGUARD_DSH_DIR")
    candidates = [Path(configured)] if configured else [DEFAULT_INSTALL]
    if not configured and (shim := shutil.which("dsh.cmd")):
        candidates.append(Path(shim).resolve().parents[4])
    for root in candidates:
        exe = root / "DeepSeek Harness.exe"
        shim = root / "resources/runtime/cli/bin/dsh.cmd"
        if exe.is_file() and shim.is_file():
            # Same entry as dsh.cmd. Spawn Electron directly to retain ownership of
            # the host PID and pass Unicode paths without going through cmd.exe.
            entry = root / "resources/app.asar/dsh/node_modules/@deepseek-ai/dsh-desktop-host/lib/cli.js"
            return [str(exe), "--expose-internals", str(entry)]
    raise RuntimeError("未找到 DeepSeek Harness。请将 RELEASEGUARD_DSH_DIR 设为其安装目录。")


def locate_browser():
    for product, binary in [
        ("Google/Chrome/Application", "chrome.exe"),
        ("Microsoft/Edge/Application", "msedge.exe"),
    ]:
        for variable in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
            directory = os.environ.get(variable)
            if directory and (candidate := Path(directory) / product / binary).is_file():
                return str(candidate)
    raise RuntimeError("打开独立窗口需要 Microsoft Edge 或 Google Chrome。")


def _read_ready(output, messages):
    # DSH prints a one-use invitation on stdout. Keep it only in memory and keep
    # draining the pipe after startup, so later session output cannot block DSH.
    cause = None
    for line in output:
        if line.startswith("dsh web: http://127.0.0.1:"):
            entry = line[len("dsh web: "):].strip()
            address = urlsplit(entry)
            if address.hostname == "127.0.0.1" and address.port:
                messages.put((entry, None))
        if "EADDRINUSE" in line:
            cause = "监听端口已占用。"
        elif "ERR_MODULE_NOT_FOUND" in line:
            cause = "加载 DSH 插件失败。"
        elif re.search(r"\b(?:fatal|error):", line, re.I) and not cause:
            cause = "DSH 启动时返回错误。"
    messages.put((None, cause or "DSH 在初始化期间退出。"))


@contextmanager
def host_process(state, port, workspace=None):
    overlay = prepare(state, workspace)
    env = dict(os.environ, DSH_HOME=str(state / "dsh"), ELECTRON_RUN_AS_NODE="1",
               DSH_PERMISSION_MODE="read-only", RG_DESKTOP_STATE_DIR=str(state / "reviews"))
    args = locate_host() + ["web", "--patch", str(overlay), "--no-open",
                            "--host", "127.0.0.1", "--port", str(port)]
    process = subprocess.Popen(
        args, cwd=state, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
        creationflags=HIDDEN,
    )
    messages = queue.Queue()
    reader = threading.Thread(target=_read_ready, args=(process.stdout, messages), daemon=True)
    reader.start()
    try:
        try:
            entry, error = messages.get(timeout=60)
        except queue.Empty as exc:
            raise RuntimeError("DSH 未在 60 秒内就绪，请检查安装目录、插件及监听端口。") from exc
        if error:
            raise RuntimeError(error)
        yield process, entry
    finally:
        if process.poll() is None:
            process.terminate()
        process.wait()
        reader.join(timeout=2)
        process.stdout.close()


@contextmanager
def running_host(state, port, workspace=None):
    """Give an in-process UI test the authenticated entry without writing it to disk."""
    with host_process(state, port, workspace) as (_, entry):
        yield entry


@contextmanager
def window_lock(state):
    import msvcrt
    with (state / "window.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise RuntimeError("ReleaseGuard 审查窗口已打开。") from exc
        try:
            yield
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", "--state-dir", dest="state_dir", type=Path)
    parser.add_argument("--workspace", type=Path)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--no-window", action="store_true",
                        help="Keep the host running; retrieve its invitation from this state's entry.url.")
    args = parser.parse_args()
    state = (args.state_dir or DEFAULT_STATE).resolve()
    if args.prepare_only:
        prepare(state, args.workspace)
        return
    if not 0 <= args.port <= 65535:
        parser.error("--port must be between 0 and 65535")
    state.mkdir(parents=True, exist_ok=True)
    with window_lock(state):
        handoff = state / "entry.url"
        handoff.unlink(missing_ok=True)
        browser = None if args.no_window else locate_browser()
        browser_env = os.environ.copy()
        browser_env.pop("DEEPSEEK_API_KEY", None)
        with host_process(state, args.port, args.workspace) as (host, entry):
            if args.no_window:
                with open(os.open(handoff, os.O_WRONLY | os.O_TRUNC | os.O_CREAT, 0o600),
                          "w", encoding="utf-8") as stream:
                    stream.write(entry)
                try:
                    print("ReleaseGuard 已就绪。", flush=True)
                    # Timed waits let Python deliver Windows console interrupts.
                    while host.poll() is None:
                        try:
                            host.wait(timeout=1)
                        except subprocess.TimeoutExpired:
                            continue
                    if host.returncode:
                        raise RuntimeError(f"DSH 已退出（{host.returncode}）。")
                except KeyboardInterrupt:
                    pass
                finally:
                    handoff.unlink(missing_ok=True)
                return
            browser_args = [
                browser, "--user-data-dir=" + str(state / "browser"), "--app=" + entry,
                "--no-first-run", "--no-default-browser-check", "--disable-background-mode",
                "--disable-extensions", "--disable-features=msEdgeStartupBoost,msEdgeFirstRunExperience",
            ]
            from window_icon import brand_browser, window_icons

            with window_icons() as icons, subprocess.Popen(browser_args, env=browser_env) as app:
                brand_browser(app, Path(__file__).resolve(), icons)
                result = app.wait()
                if result:
                    raise subprocess.CalledProcessError(result, browser_args)


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        message = str(error) if not isinstance(error, subprocess.SubprocessError) else "审查窗口意外退出。"
        if sys.stderr is None:
            ctypes.windll.user32.MessageBoxW(None, message, "ReleaseGuard", 0x10)
        else:
            print(message, file=sys.stderr)
        sys.exit(1)
