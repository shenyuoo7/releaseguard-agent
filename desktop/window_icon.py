"""Provide the ReleaseGuard identity for its isolated Chromium window on Windows."""

from contextlib import contextmanager
import ctypes as c
from ctypes import wintypes as W
from pathlib import Path
import subprocess
import sys
import time
from uuid import UUID


ICON_FILE = Path(__file__).resolve().parent / "brand" / "releaseguard.ico"
APP_ID = "ReleaseGuard.Desktop"
WM_SETICON = 0x0080
WM_GETICON = 0x007F
POINTER = c.c_size_t
HRESULT = c.c_long
USER = c.WinDLL("user32", use_last_error=True)
SHELL = c.WinDLL("shell32")
OLE = c.WinDLL("ole32")

USER.LoadImageW.argtypes = [W.HINSTANCE, W.LPCWSTR, W.UINT, c.c_int, c.c_int, W.UINT]
USER.LoadImageW.restype = W.HICON
USER.DestroyIcon.argtypes = [W.HICON]
USER.SendMessageTimeoutW.argtypes = [
    W.HWND, W.UINT, W.WPARAM, W.LPARAM, W.UINT, W.UINT, c.POINTER(POINTER)
]
USER.SendMessageTimeoutW.restype = W.LPARAM
USER.GetWindowThreadProcessId.argtypes = [W.HWND, c.POINTER(W.DWORD)]
USER.IsWindowVisible.argtypes = [W.HWND]
USER.GetWindowTextLengthW.argtypes = [W.HWND]
USER.GetWindowTextW.argtypes = [W.HWND, W.LPWSTR, c.c_int]


class Guid(c.Structure):
    _fields_ = [("a", W.DWORD), ("b", W.WORD), ("d", W.WORD), ("rest", c.c_ubyte * 8)]

    @classmethod
    def parse(cls, value):
        return cls.from_buffer_copy(UUID(value).bytes_le)


class PropertyKey(c.Structure):
    _fields_ = [("fmtid", Guid), ("pid", W.DWORD)]


class PropVariant(c.Structure):
    _fields_ = [("vt", W.WORD), ("reserved", W.WORD * 3),
                ("value", c.c_void_p), ("padding", c.c_void_p)]


SHELL.SHGetPropertyStoreForWindow.argtypes = [W.HWND, c.POINTER(Guid), c.POINTER(c.c_void_p)]
SHELL.SHGetPropertyStoreForWindow.restype = HRESULT
OLE.CoInitializeEx.argtypes = [c.c_void_p, W.DWORD]
OLE.CoInitializeEx.restype = HRESULT


def _set_taskbar_identity(hwnd, relaunch):
    iid = Guid.parse("886d8eeb-8cf2-4446-8d02-cdba1dbdcf99")
    props = Guid.parse("9f4c2855-9f79-4b39-a8d0-e1d42de1d5f3")
    apartment = OLE.CoInitializeEx(None, 2)
    store = c.c_void_p()
    try:
        if SHELL.SHGetPropertyStoreForWindow(hwnd, c.byref(iid), c.byref(store)) < 0:
            return False
        table = c.cast(store, c.POINTER(c.POINTER(c.c_void_p)))[0]
        release = c.WINFUNCTYPE(W.ULONG, c.c_void_p)(table[2])
        set_value = c.WINFUNCTYPE(
            HRESULT, c.c_void_p, c.POINTER(PropertyKey), c.POINTER(PropVariant)
        )(table[6])
        commit = c.WINFUNCTYPE(HRESULT, c.c_void_p)(table[7])
        try:
            for pid, value in [(2, relaunch), (3, f"{ICON_FILE},0"),
                               (4, "ReleaseGuard"), (5, APP_ID)]:
                buffer = c.create_unicode_buffer(value)
                variant = PropVariant()
                variant.vt = 31  # VT_LPWSTR
                variant.value = c.cast(buffer, c.c_void_p).value
                if set_value(store, c.byref(PropertyKey(props, pid)), c.byref(variant)) < 0:
                    return False
            return commit(store) >= 0
        finally:
            release(store)
    finally:
        if apartment >= 0:
            OLE.CoUninitialize()


def _window_for(pid):
    found = []
    callback_type = c.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)

    @callback_type
    def inspect(hwnd, _):
        owner = W.DWORD()
        USER.GetWindowThreadProcessId(hwnd, c.byref(owner))
        if owner.value == pid and USER.IsWindowVisible(hwnd):
            title = c.create_unicode_buffer(USER.GetWindowTextLengthW(hwnd) + 1)
            USER.GetWindowTextW(hwnd, title, len(title))
            if title.value.endswith("ReleaseGuard"):
                found.append(hwnd)
                return False
        return True

    USER.EnumWindows.argtypes = [callback_type, W.LPARAM]
    USER.EnumWindows(inspect, 0)
    return found[0] if found else None


@contextmanager
def window_icons():
    """Hold the native icon handles for at least as long as their window."""
    icons = [
        USER.LoadImageW(None, str(ICON_FILE), 1, size, size, 0x0010)
        for size in (16, 32)
    ]
    try:
        yield icons
    finally:
        for icon in icons:
            if icon:
                USER.DestroyIcon(icon)


def _send_icon(hwnd, msg, kind, icon=0):
    result = POINTER()
    succeeded = USER.SendMessageTimeoutW(hwnd, msg, kind, icon, 2, 2000, c.byref(result))
    return bool(succeeded), result.value


def apply_icons(hwnd, icons, relaunch):
    identity = _set_taskbar_identity(hwnd, relaunch)
    applied = all(
        _send_icon(hwnd, WM_SETICON, kind, icon)[0]
        for kind, icon in enumerate(icons) if icon
    )
    return identity and applied and all(icons)


def brand_browser(process, launcher, icons):
    """Locate only the browser we just started and brand its app window."""
    deadline = time.monotonic() + 15
    while process.poll() is None and time.monotonic() < deadline:
        window = _window_for(process.pid)
        if window:
            executable = Path(sys.executable).with_name("pythonw.exe")
            if not executable.is_file():
                executable = Path(sys.executable)
            command = subprocess.list2cmdline([str(executable), str(launcher)])
            apply_icons(window, icons, command)
            return
        time.sleep(0.2)
