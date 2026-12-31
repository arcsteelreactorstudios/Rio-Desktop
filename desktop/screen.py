"""Pictures of a screen (the main one, unless told where), taken, shrunk and compared by Windows itself.

ctypes lets go of Python's lock during each call, so watching the screen doesn't hold up the rest of RioFlow (doing the
same with Pillow made every other request wait seconds).
"""
from __future__ import annotations

import ctypes
import io
from ctypes import wintypes

from PIL import Image

_u32, _gdi, _crt = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32"), ctypes.CDLL("msvcrt")
_H, _I = wintypes.HANDLE, ctypes.c_int
for _f, _res, _args in ((_u32.GetDC, _H, [_H]), (_u32.ReleaseDC, _I, [_H, _H]), (_gdi.CreateCompatibleDC, _H, [_H]),
                        (_gdi.SelectObject, _H, [_H, _H]), (_gdi.DeleteObject, _I, [_H]), (_gdi.DeleteDC, _I, [_H]),
                        (_gdi.SetStretchBltMode, _I, [_H, _I]), (_gdi.SetBrushOrgEx, _I, [_H, _I, _I, ctypes.c_void_p]),
                        (_gdi.BitBlt, _I, [_H, _I, _I, _I, _I, _H, _I, _I, wintypes.DWORD]),
                        (_gdi.StretchBlt, _I, [_H, _I, _I, _I, _I, _H, _I, _I, _I, _I, wintypes.DWORD]),
                        (_gdi.CreateDIBSection, _H, [_H, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p),
                                                     _H, wintypes.DWORD]),
                        (_u32.MonitorFromWindow, _H, [_H, wintypes.DWORD]),
                        (_u32.GetMonitorInfoW, _I, [_H, ctypes.c_void_p]),
                        (_crt.memcmp, _I, [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t])):
    _f.restype, _f.argtypes = _res, _args


_EACH = ctypes.WINFUNCTYPE(_I, _H, _H, ctypes.c_void_p, wintypes.LPARAM)
_u32.EnumDisplayMonitors.argtypes = [_H, ctypes.c_void_p, _EACH, wintypes.LPARAM]


def _area(monitor) -> tuple[int, int, int, int]:
    info = (ctypes.c_int32 * 10)(40)                                                 # MONITORINFO: size, screen, work area, flags
    if not _u32.GetMonitorInfoW(monitor, info):
        return 0, 0, _u32.GetSystemMetrics(0), _u32.GetSystemMetrics(1)
    left, top, right, bottom = info[1:5]
    return left, top, right - left, bottom - top


def screens() -> list[tuple[int, int, int, int]]:
    """left, top, width and height of every screen, from left to right."""
    found = []
    _u32.EnumDisplayMonitors(None, None, _EACH(lambda monitor, *_: found.append(_area(monitor)) or 1), 0)
    return sorted(found)


def screen_of(hwnd: int) -> tuple[int, int, int, int]:
    """The screen that shows most of this window; the main one when the window is gone."""
    return _area(_u32.MonitorFromWindow(hwnd, 1))


class Screen:
    """with Screen(1280) as s: s.shoot() is True when the picture changed since the last one; then s.jpeg()."""

    def __init__(self, width: int, area: tuple[int, int, int, int] | None = None):
        self.x, self.y, self.sw, self.sh = area or (0, 0, _u32.GetSystemMetrics(0), _u32.GetSystemMetrics(1))
        self.w = min(width, self.sw) & ~1
        self.h = max(1, round(self.sh * self.w / self.sw))

    def _bitmap(self, w: int, h: int):
        info = (ctypes.c_uint32 * 11)(40, w, (-h) & 0xFFFFFFFF, 1 | 32 << 16)       # BITMAPINFOHEADER, top row first
        bits = ctypes.c_void_p()
        dc = _gdi.CreateCompatibleDC(None)
        bmp = _gdi.CreateDIBSection(None, info, 0, ctypes.byref(bits), None, 0)
        if not dc or not bmp:
            raise OSError("no memory for a picture of the screen")
        return dc, bmp, _gdi.SelectObject(dc, bmp), bits.value

    def __enter__(self):
        self.parts = [self._bitmap(self.sw, self.sh), self._bitmap(self.w, self.h), self._bitmap(self.w, self.h)]
        self.first = True
        return self

    def __exit__(self, *_):
        for dc, bmp, old, _bits in self.parts:
            _gdi.SelectObject(dc, old)
            _gdi.DeleteObject(bmp)
            _gdi.DeleteDC(dc)

    def shoot(self) -> bool:
        """OSError when Windows won't show the screen (locked, or a security prompt)."""
        self.parts[1], self.parts[2] = self.parts[2], self.parts[1]
        full, new, last = self.parts
        screen = _u32.GetDC(None)
        try:
            if not screen or not _gdi.BitBlt(full[0], 0, 0, self.sw, self.sh, screen, self.x, self.y, 0x00CC0020 | 0x40000000):
                raise OSError("the screen can't be read")                             # SRCCOPY | CAPTUREBLT
        finally:
            _u32.ReleaseDC(None, screen)
        _gdi.SetStretchBltMode(new[0], 4)                                            # HALFTONE: smooth
        _gdi.SetBrushOrgEx(new[0], 0, 0, None)
        _gdi.StretchBlt(new[0], 0, 0, self.w, self.h, full[0], 0, 0, self.sw, self.sh, 0x00CC0020)
        _gdi.GdiFlush()
        changed = self.first or _crt.memcmp(new[3], last[3], self.w * self.h * 4) != 0
        self.first = False
        return changed

    def picture(self) -> Image.Image:
        """It shares the memory of this Screen: use it before that closes."""
        pixels = (ctypes.c_char * (self.w * self.h * 4)).from_address(self.parts[1][3])
        return Image.frombuffer("RGB", (self.w, self.h), pixels, "raw", "BGRX", 0, 1)

    def jpeg(self, quality: int) -> bytes:
        buf = io.BytesIO()
        self.picture().save(buf, "JPEG", quality=quality)
        return buf.getvalue()
