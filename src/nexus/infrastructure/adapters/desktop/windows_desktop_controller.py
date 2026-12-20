"""A Windows desktop driver built on ctypes.

No new dependency: the mouse and the keyboard go through ``SendInput``, the
screen is captured through GDI, and the PNG is encoded with ``zlib`` from the
standard library.

The adapter is deliberately dumb. It performs exactly the action it is given
and reports what happened - it never decides whether an action is allowed.
That decision belongs to the application gate (approval plus kill switch), so
the safety rules live in one place and cannot be bypassed by a driver bug.

If the host has no interactive desktop (a service session, a container), the
adapter raises :class:`DesktopUnavailableError` rather than pretending to work.
"""

from __future__ import annotations

import ctypes
import logging
import struct
import sys
import zlib
from ctypes import wintypes
from typing import Any

from nexus.domain.ports.desktop_controller import DesktopController, DesktopUnavailableError
from nexus.domain.value_objects.computer_use import ComputerAction, ComputerActionKind

logger = logging.getLogger("nexus.computer_use.windows")

IS_WINDOWS = sys.platform == "win32"

# --------------------------------------------------------------------------- #
#  Win32 constants
# --------------------------------------------------------------------------- #

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_ABSOLUTE = 0x8000
MOOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800

KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

SM_CXSCREEN = 0
SM_CYSCREEN = 1

SRCCOPY = 0x00CC0020
DIB_RGB_COLORS = 0

# Virtual-key codes for the keys a hotkey may name.
VK_CODES: dict[str, int] = {
    "ctrl": 0x11,
    "control": 0x11,
    "alt": 0x12,
    "shift": 0x10,
    "win": 0x5B,
    "windows": 0x5B,
    "super": 0x5B,
    "cmd": 0x5B,
    "enter": 0x0D,
    "return": 0x0D,
    "tab": 0x09,
    "esc": 0x1B,
    "escape": 0x1B,
    "space": 0x20,
    "backspace": 0x08,
    "delete": 0x2E,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "pagedown": 0x22,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    "f1": 0x70,
    "f2": 0x71,
    "f3": 0x72,
    "f4": 0x73,
    "f5": 0x74,
    "f6": 0x75,
    "f7": 0x76,
    "f8": 0x77,
    "f9": 0x78,
    "f10": 0x79,
    "f11": 0x7A,
    "f12": 0x7B,
}

CHARACTER_KEYS = {
    "a": 0x41,
    "b": 0x42,
    "c": 0x43,
    "d": 0x44,
    "e": 0x45,
    "f": 0x46,
    "g": 0x47,
    "h": 0x48,
    "i": 0x49,
    "j": 0x4A,
    "k": 0x4B,
    "l": 0x4C,
    "m": 0x4D,
    "n": 0x4E,
    "o": 0x4F,
    "p": 0x50,
    "q": 0x51,
    "r": 0x52,
    "s": 0x53,
    "t": 0x54,
    "u": 0x55,
    "v": 0x56,
    "w": 0x57,
    "x": 0x58,
    "y": 0x59,
    "z": 0x5A,
    "0": 0x30,
    "1": 0x31,
    "2": 0x32,
    "3": 0x33,
    "4": 0x34,
    "5": 0x35,
    "6": 0x36,
    "7": 0x37,
    "8": 0x38,
    "9": 0x39,
}


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG)),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG)),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT), ("hi", _HARDWAREINPUT)]


class _INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", _BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


def _png_chunk(tag: bytes, payload: bytes) -> bytes:
    return (
        struct.pack(">I", len(payload))
        + tag
        + payload
        + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)
    )


def _encode_png(width: int, height: int, rgb_rows: bytes) -> bytes:
    """Encode raw RGB rows as a PNG (stdlib only)."""
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    body = zlib.compress(rgb_rows, 6)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", header)
        + _png_chunk(b"IDAT", body)
        + _png_chunk(b"IEND", b"")
    )


class WindowsDesktopController(DesktopController):
    """Drives the Windows desktop through ``SendInput`` and GDI."""

    def __init__(self) -> None:
        # Construction never fails: on a host without an interactive desktop
        # the adapter exists but every call refuses. That way the composition
        # root can wire the gate unconditionally and the failure surfaces at
        # the moment something would actually touch a screen.
        self._available = IS_WINDOWS
        self._user32 = getattr(ctypes, "windll", None)
        self._gdi32 = getattr(ctypes, "windll", None)
        self._kernel32 = getattr(ctypes, "windll", None)
        if self._available:
            self._user32 = ctypes.windll.user32
            self._gdi32 = ctypes.windll.gdi32
            self._kernel32 = ctypes.windll.kernel32
            self._user32.SetProcessDPIAware()

    def _require_available(self) -> None:
        if not self._available:
            raise DesktopUnavailableError("this host has no interactive Windows desktop session")

    # ------------------------------------------------------------------ #
    #  Screen
    # ------------------------------------------------------------------ #

    def screen_size(self) -> tuple[int, int]:
        self._require_available()
        width = int(self._user32.GetSystemMetrics(SM_CXSCREEN))
        height = int(self._user32.GetSystemMetrics(SM_CYSCREEN))
        if width <= 0 or height <= 0:
            raise DesktopUnavailableError("no interactive desktop is available")
        return width, height

    def list_windows(self) -> list[dict[str, Any]]:
        self._require_available()
        windows: list[dict[str, Any]] = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def _collect(hwnd: int, _lparam: int) -> bool:
            if not self._user32.IsWindowVisible(hwnd):
                return True
            length = int(self._user32.GetWindowTextLengthW(hwnd))
            if length <= 0:
                return True
            buffer = ctypes.create_unicode_buffer(length + 1)
            self._user32.GetWindowTextW(hwnd, buffer, length + 1)
            title = buffer.value.strip()
            if not title:
                return True
            rect = wintypes.RECT()
            self._user32.GetWindowRect(hwnd, ctypes.byref(rect))
            windows.append(
                {
                    "handle": int(hwnd),
                    "title": title,
                    "left": int(rect.left),
                    "top": int(rect.top),
                    "width": int(rect.right - rect.left),
                    "height": int(rect.bottom - rect.top),
                }
            )
            return True

        self._user32.EnumWindows(_collect, 0)
        return windows

    def capture_screen(self) -> dict[str, Any]:
        """Grab the primary screen and return it as PNG bytes."""
        self._require_available()
        width, height = self.screen_size()
        window_dc = self._user32.GetDC(0)
        if not window_dc:
            raise DesktopUnavailableError("could not open the screen device context")
        memory_dc = self._gdi32.CreateCompatibleDC(window_dc)
        bitmap = self._gdi32.CreateCompatibleBitmap(window_dc, width, height)
        if not memory_dc or not bitmap:
            self._user32.ReleaseDC(0, window_dc)
            raise DesktopUnavailableError("could not create a screen bitmap")
        try:
            self._gdi32.SelectObject(memory_dc, bitmap)
            if not self._gdi32.BitBlt(memory_dc, 0, 0, width, height, window_dc, 0, 0, SRCCOPY):
                raise DesktopUnavailableError("could not copy the screen")
            info = _BITMAPINFO()
            info.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
            info.bmiHeader.biWidth = width
            info.bmiHeader.biHeight = -height  # negative: top-down rows
            info.bmiHeader.biPlanes = 1
            info.bmiHeader.biBitCount = 32
            info.bmiHeader.biCompression = 0
            buffer = ctypes.create_string_buffer(width * height * 4)
            copied = self._gdi32.GetDIBits(
                memory_dc, bitmap, 0, height, buffer, ctypes.byref(info), DIB_RGB_COLORS
            )
            if not copied:
                raise DesktopUnavailableError("could not read the screen bitmap")
            raw = buffer.raw
            # BGRA -> RGB, one filter byte per row.
            rows = bytearray()
            stride = width * 4
            for row in range(height):
                start = row * stride
                rows.append(0)
                line = raw[start : start + stride]
                for index in range(0, stride, 4):
                    blue, green, red = line[index], line[index + 1], line[index + 2]
                    rows += bytes((red, green, blue))
            png = _encode_png(width, height, bytes(rows))
            return {"width": width, "height": height, "png": png, "size": len(png)}
        finally:
            self._gdi32.DeleteObject(bitmap)
            self._gdi32.DeleteDC(memory_dc)
            self._user32.ReleaseDC(0, window_dc)

    # ------------------------------------------------------------------ #
    #  Input
    # ------------------------------------------------------------------ #

    def _send(self, *inputs: _INPUT) -> int:
        array = (_INPUT * len(inputs))(*inputs)
        sent = self._user32.SendInput(len(inputs), array, ctypes.sizeof(_INPUT))
        return int(sent)

    def _move(self, x: int, y: int) -> None:
        width, height = self.screen_size()
        absolute_x = int(x * 65535 / max(1, width - 1))
        absolute_y = int(y * 65535 / max(1, height - 1))
        self._send(
            _INPUT(
                type=INPUT_MOUSE,
                mi=_MOUSEINPUT(
                    dx=absolute_x,
                    dy=absolute_y,
                    mouseData=0,
                    dwFlags=MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE,
                    time=0,
                    dwExtraInfo=None,
                ),
            )
        )

    def _button(self, button: str, down: int, up: int) -> None:
        flags = {
            "left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
            "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
            "middle": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
        }[button]
        self._send(
            _INPUT(
                type=INPUT_MOUSE,
                mi=_MOUSEINPUT(dx=0, dy=0, mouseData=0, dwFlags=down, time=0, dwExtraInfo=None),
            ),
            _INPUT(
                type=INPUT_MOUSE,
                mi=_MOUSEINPUT(dx=0, dy=0, mouseData=0, dwFlags=up, time=0, dwExtraInfo=None),
            ),
        )
        del flags

    def _scroll(self, amount: int) -> None:
        self._send(
            _INPUT(
                type=INPUT_MOUSE,
                mi=_MOUSEINPUT(
                    dx=0,
                    dy=0,
                    mouseData=ctypes.c_int32(amount * 120).value,
                    dwFlags=MOUSEEVENTF_WHEEL,
                    time=0,
                    dwExtraInfo=None,
                ),
            )
        )

    def _type(self, text: str) -> None:
        for character in text:
            code = ord(character)
            self._send(
                _INPUT(
                    type=INPUT_KEYBOARD,
                    ki=_KEYBDINPUT(
                        wVk=0,
                        wScan=code,
                        dwFlags=KEYEVENTF_UNICODE,
                        time=0,
                        dwExtraInfo=None,
                    ),
                ),
                _INPUT(
                    type=INPUT_KEYBOARD,
                    ki=_KEYBDINPUT(
                        wVk=0,
                        wScan=code,
                        dwFlags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP,
                        time=0,
                        dwExtraInfo=None,
                    ),
                ),
            )

    def _vk(self, key: str) -> int:
        name = key.strip().lower()
        if name in VK_CODES:
            return VK_CODES[name]
        if name in CHARACTER_KEYS:
            return CHARACTER_KEYS[name]
        raise ValueError(f"unknown key: {key!r}")

    def _tap(self, vk: int) -> None:
        self._send(
            _INPUT(
                type=INPUT_KEYBOARD,
                ki=_KEYBDINPUT(wVk=vk, wScan=0, dwFlags=0, time=0, dwExtraInfo=None),
            ),
            _INPUT(
                type=INPUT_KEYBOARD,
                ki=_KEYBDINPUT(
                    wVk=vk,
                    wScan=0,
                    dwFlags=KEYEVENTF_KEYUP,
                    time=0,
                    dwExtraInfo=None,
                ),
            ),
        )

    def _hotkey(self, keys: tuple[str, ...]) -> None:
        codes = [self._vk(key) for key in keys]
        for code in codes:
            self._send(
                _INPUT(
                    type=INPUT_KEYBOARD,
                    ki=_KEYBDINPUT(wVk=code, wScan=0, dwFlags=0, time=0, dwExtraInfo=None),
                )
            )
        for code in reversed(codes):
            self._send(
                _INPUT(
                    type=INPUT_KEYBOARD,
                    ki=_KEYBDINPUT(
                        wVk=code,
                        wScan=0,
                        dwFlags=KEYEVENTF_KEYUP,
                        time=0,
                        dwExtraInfo=None,
                    ),
                )
            )

    def _focus_window(self, title: str) -> dict[str, Any]:
        needle = title.strip().lower()
        for window in self.list_windows():
            if needle in window["title"].lower():
                handle = window["handle"]
                self._user32.SetForegroundWindow(ctypes.c_void_p(handle))
                self._user32.ShowWindow(ctypes.c_void_p(handle), 9)  # SW_RESTORE
                return {"focused": window}
        raise ValueError(f"no window matches {title!r}")

    # ------------------------------------------------------------------ #
    #  Dispatch
    # ------------------------------------------------------------------ #

    def perform(self, action: ComputerAction) -> dict[str, Any]:
        self._require_available()
        kind = action.kind
        if kind is ComputerActionKind.SCREENSHOT:
            shot = self.capture_screen()
            return {"screenshot": shot}
        if kind is ComputerActionKind.LIST_WINDOWS:
            return {"windows": self.list_windows()}
        if kind is ComputerActionKind.WAIT:
            import time as _time

            _time.sleep(min(10.0, max(0.0, float(action.amount) / 1000.0)))
            return {"waited_ms": action.amount}
        if kind is ComputerActionKind.MOVE:
            self._move(action.x, action.y)
            return {"x": action.x, "y": action.y}
        if kind is ComputerActionKind.CLICK:
            self._move(action.x, action.y)
            self._button("left", MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP)
            return {"x": action.x, "y": action.y, "button": "left"}
        if kind is ComputerActionKind.DOUBLE_CLICK:
            self._move(action.x, action.y)
            self._button("left", MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP)
            self._button("left", MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP)
            return {"x": action.x, "y": action.y, "button": "left", "clicks": 2}
        if kind is ComputerActionKind.RIGHT_CLICK:
            self._move(action.x, action.y)
            self._button("right", MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP)
            return {"x": action.x, "y": action.y, "button": "right"}
        if kind is ComputerActionKind.SCROLL:
            self._move(action.x, action.y)
            self._scroll(action.amount)
            return {"x": action.x, "y": action.y, "amount": action.amount}
        if kind is ComputerActionKind.TYPE:
            self._type(action.text)
            return {"typed": len(action.text)}
        if kind is ComputerActionKind.KEY:
            for key in action.keys:
                self._tap(self._vk(key))
            return {"keys": list(action.keys)}
        if kind is ComputerActionKind.HOTKEY:
            self._hotkey(action.keys)
            return {"keys": list(action.keys)}
        if kind is ComputerActionKind.FOCUS_WINDOW:
            return self._focus_window(action.window_title)
        raise ValueError(f"unsupported computer action: {kind}")
