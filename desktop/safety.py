"""Two looks at the PC that keep RioFlow's own engine from getting in its way: how hot the graphics card is, and whether a
full-screen app such as a game is in front. Only for the engine RioFlow runs itself; other model servers are left alone."""
from __future__ import annotations

import ctypes

HOT, COOL = 85, 78                             # degrees C: wait before the next reply from here on, until it is down to this
_nvml = None


def temperature() -> int:
    """Of the hottest NVIDIA card, asked from its driver; 0 when there is none or it doesn't say."""
    global _nvml
    if _nvml is None:
        try:
            lib = ctypes.WinDLL("nvml.dll")
            _nvml = lib if lib.nvmlInit_v2() == 0 else False
        except OSError:
            _nvml = False
    if not _nvml:
        return 0
    count, best = ctypes.c_uint(), 0
    _nvml.nvmlDeviceGetCount_v2(ctypes.byref(count))
    for i in range(count.value):
        card, degrees = ctypes.c_void_p(), ctypes.c_uint()
        if _nvml.nvmlDeviceGetHandleByIndex_v2(i, ctypes.byref(card)) == 0 and _nvml.nvmlDeviceGetTemperature(card, 0, ctypes.byref(degrees)) == 0:
            best = max(best, degrees.value)
    return best


def full_screen() -> bool:
    """A full-screen game or other app is in front, as Windows itself sees it. Browsers and chat apps don't count: they
    are full screen all day and need little of the graphics card."""
    state, name = ctypes.c_int(), ctypes.create_unicode_buffer(64)
    if ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state)) or state.value not in (2, 3):
        return False
    ctypes.windll.user32.GetClassNameW(ctypes.c_void_p(ctypes.windll.user32.GetForegroundWindow()), name, 64)
    return name.value not in ("Chrome_WidgetWin_1", "MozillaWindowClass")
