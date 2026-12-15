"""
win32_utils.py - Cached Assets/Icons, Win32 Taskbar/DWM/DragDrop, Process & Toast Utilities
Part of Disc Ripper Pro
"""

import atexit
import ctypes
import os
import string
import subprocess
import sys
import threading
import time
from typing import Callable, List, Optional

from i18n_manager import TRANSLATIONS, i18n, t
from ui_theme import APP_NAME, APP_USER_MODEL_ID, set_window_dark_mode

# ─────────────────────────────────────────────
#  Asset & Icon Cache (Zero GDI Leaks)
# ─────────────────────────────────────────────
_APP_ICON_PHOTO = None
_APP_ICON_ICO_PATH = None
_HEADER_ICONS = {}
_PIL_COMPACT_DISC_BASE_IMG = None
_CACHED_HICON_SM = None
_CACHED_HICON_BIG = None


def _destroy_cached_hicons() -> None:
    global _CACHED_HICON_SM, _CACHED_HICON_BIG
    if sys.platform != "win32":
        return
    for h in (_CACHED_HICON_SM, _CACHED_HICON_BIG):
        if h:
            try:
                ctypes.windll.user32.DestroyIcon(h)
            except Exception:
                pass
    _CACHED_HICON_SM = None
    _CACHED_HICON_BIG = None


atexit.register(_destroy_cached_hicons)


def _find_asset_path(filename: str) -> Optional[str]:
    """Find path to an asset file in source or frozen PyInstaller environment."""
    candidates = []
    if getattr(sys, "_MEIPASS", None):
        candidates.append(os.path.join(sys._MEIPASS, filename))
    base_dir = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
    exe_dir = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else base_dir
    candidates.append(os.path.join(exe_dir, filename))
    candidates.append(os.path.join(exe_dir, "_internal", filename))
    candidates.append(os.path.join(base_dir, filename))
    candidates.append(os.path.abspath(filename))
    for c in candidates:
        if c and os.path.isfile(c):
            return os.path.abspath(c)
    return None


def _get_base_disc_pil_image():
    """Decode CompactDisc.png at most once into memory."""
    global _PIL_COMPACT_DISC_BASE_IMG
    if _PIL_COMPACT_DISC_BASE_IMG is False:
        return None
    if _PIL_COMPACT_DISC_BASE_IMG is not None:
        return _PIL_COMPACT_DISC_BASE_IMG
    png_path = _find_asset_path("CompactDisc.png")
    if png_path and os.path.isfile(png_path):
        try:
            from PIL import Image
            with Image.open(png_path) as im:
                _PIL_COMPACT_DISC_BASE_IMG = im.convert("RGBA")
            return _PIL_COMPACT_DISC_BASE_IMG
        except Exception:
            pass
    _PIL_COMPACT_DISC_BASE_IMG = False
    return None


def get_header_icon(size: int = 64):
    """Load, resize, and cache CompactDisc.png as an ImageTk.PhotoImage."""
    global _HEADER_ICONS
    size = max(16, int(size))
    if size in _HEADER_ICONS:
        cached = _HEADER_ICONS[size]
        if cached:
            try:
                cached.width()
                return cached
            except Exception:
                _HEADER_ICONS.pop(size, None)
        else:
            return None

    base_img = _get_base_disc_pil_image()
    if base_img is not None:
        try:
            from PIL import Image, ImageTk
            resized = base_img.resize((size, size), Image.Resampling.LANCZOS)
            photo = ImageTk.PhotoImage(resized)
            _HEADER_ICONS[size] = photo
            return photo
        except Exception:
            pass
    _HEADER_ICONS[size] = None
    return None


def set_window_icon(window) -> None:
    """
    Set crisp native application icon on a Tk/Toplevel window using cached
    iconbitmap, 64x64 PhotoImage iconphoto, and cached Win32 HICON handles.
    """
    global _APP_ICON_PHOTO, _APP_ICON_ICO_PATH, _CACHED_HICON_SM, _CACHED_HICON_BIG
    if window is None:
        return

    if _APP_ICON_PHOTO:
        try:
            _APP_ICON_PHOTO.width()
        except Exception:
            _APP_ICON_PHOTO = None

    if _APP_ICON_ICO_PATH is None:
        p = _find_asset_path("CompactDisc.ico")
        _APP_ICON_ICO_PATH = p if p else False

    if _APP_ICON_PHOTO is None:
        # Reuse cached 64px PhotoImage rather than allocating a 1024x1024 bitmap
        photo_64 = get_header_icon(size=64)
        _APP_ICON_PHOTO = photo_64 if photo_64 else False

    if _APP_ICON_ICO_PATH and os.path.isfile(_APP_ICON_ICO_PATH):
        try:
            window.iconbitmap(_APP_ICON_ICO_PATH)
        except Exception:
            pass
        try:
            window.iconbitmap(default=_APP_ICON_ICO_PATH)
        except Exception:
            pass

    if _APP_ICON_PHOTO:
        try:
            window.iconphoto(True, _APP_ICON_PHOTO)
            window._icon_photo_ref = _APP_ICON_PHOTO
        except Exception:
            pass

    if sys.platform == "win32":
        try:
            win_id = window.winfo_id()
            top_hwnd = ctypes.windll.user32.GetAncestor(win_id, 2) or win_id
            set_window_dark_mode(top_hwnd, i18n.get_effective_theme() == "dark")

            if _APP_ICON_ICO_PATH and os.path.isfile(_APP_ICON_ICO_PATH):
                IMAGE_ICON = 1
                LR_LOADFROMFILE = 0x00000010
                LR_DEFAULTSIZE = 0x00000040
                WM_SETICON = 0x0080
                ICON_SMALL = 0
                ICON_BIG = 1
                GCLP_HICON = -14
                GCLP_HICONSM = -34

                if _CACHED_HICON_SM is None:
                    cx_sm = ctypes.windll.user32.GetSystemMetrics(49) or 16
                    cy_sm = ctypes.windll.user32.GetSystemMetrics(50) or 16
                    _CACHED_HICON_SM = ctypes.windll.user32.LoadImageW(
                        None, _APP_ICON_ICO_PATH, IMAGE_ICON, cx_sm, cy_sm, LR_LOADFROMFILE
                    ) or 0
                if _CACHED_HICON_BIG is None:
                    cx_lg = ctypes.windll.user32.GetSystemMetrics(11) or 32
                    cy_lg = ctypes.windll.user32.GetSystemMetrics(12) or 32
                    h_big = ctypes.windll.user32.LoadImageW(
                        None, _APP_ICON_ICO_PATH, IMAGE_ICON, cx_lg, cy_lg, LR_LOADFROMFILE
                    )
                    if not h_big:
                        h_big = ctypes.windll.user32.LoadImageW(
                            None, _APP_ICON_ICO_PATH, IMAGE_ICON, 0, 0, LR_LOADFROMFILE | LR_DEFAULTSIZE
                        )
                    _CACHED_HICON_BIG = h_big or 0

                for h in (top_hwnd, win_id):
                    if not h:
                        continue
                    if _CACHED_HICON_SM:
                        ctypes.windll.user32.SendMessageW(h, WM_SETICON, ICON_SMALL, _CACHED_HICON_SM)
                        try:
                            ctypes.windll.user32.SetClassLongPtrW(h, GCLP_HICONSM, _CACHED_HICON_SM)
                        except Exception:
                            try:
                                ctypes.windll.user32.SetClassLongW(h, GCLP_HICONSM, _CACHED_HICON_SM)
                            except Exception:
                                pass
                    if _CACHED_HICON_BIG:
                        ctypes.windll.user32.SendMessageW(h, WM_SETICON, ICON_BIG, _CACHED_HICON_BIG)
                        try:
                            ctypes.windll.user32.SetClassLongPtrW(h, GCLP_HICON, _CACHED_HICON_BIG)
                        except Exception:
                            try:
                                ctypes.windll.user32.SetClassLongW(h, GCLP_HICON, _CACHED_HICON_BIG)
                            except Exception:
                                pass
        except Exception:
            pass


# ─────────────────────────────────────────────
#  Win32 Notifications
# ─────────────────────────────────────────────
def _register_app_user_model_id(aumid: str, display_name: str, icon_path: Optional[str] = None) -> bool:
    if sys.platform != "win32":
        return False
    try:
        import winreg
        key_path = f"Software\\Classes\\AppUserModelId\\{aumid}"
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, display_name)
            if icon_path and os.path.exists(icon_path):
                winreg.SetValueEx(key, "IconUri", 0, winreg.REG_SZ, os.path.abspath(icon_path))
                winreg.SetValueEx(key, "IconBackgroundColor", 0, winreg.REG_SZ, "0")
        return True
    except Exception:
        return False


def _show_balloon_fallback(parent_hwnd: int, title: str, text: str, icon_ico: Optional[str] = None):
    if sys.platform != "win32":
        return
    try:
        from ctypes import wintypes
        NIM_ADD = 0x00000000
        NIM_DELETE = 0x00000002
        NIF_ICON = 0x00000002
        NIF_TIP = 0x00000004
        NIF_INFO = 0x00000010
        NIIF_INFO = 0x00000001
        NIIF_USER = 0x00000004
        IMAGE_ICON = 1
        LR_LOADFROMFILE = 0x00000010
        LR_DEFAULTSIZE = 0x00000040

        class NOTIFYICONDATAW(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("hWnd", wintypes.HWND),
                ("uID", wintypes.UINT),
                ("uFlags", wintypes.UINT),
                ("uCallbackMessage", wintypes.UINT),
                ("hIcon", wintypes.HICON),
                ("szTip", wintypes.WCHAR * 128),
                ("dwState", wintypes.DWORD),
                ("dwStateMask", wintypes.DWORD),
                ("szInfo", wintypes.WCHAR * 256),
                ("uTimeoutOrVersion", wintypes.UINT),
                ("szInfoTitle", wintypes.WCHAR * 64),
                ("dwInfoFlags", wintypes.DWORD),
            ]

        h_icon = 0
        if icon_ico and os.path.isfile(icon_ico):
            try:
                h_icon = ctypes.windll.user32.LoadImageW(
                    None, icon_ico, IMAGE_ICON, 0, 0, LR_LOADFROMFILE | LR_DEFAULTSIZE
                )
            except Exception:
                h_icon = 0

        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = parent_hwnd or 0
        nid.uID = 2024
        nid.uFlags = NIF_ICON | NIF_TIP | NIF_INFO
        nid.hIcon = h_icon
        nid.szTip = title[:127]
        nid.szInfo = text[:255]
        nid.szInfoTitle = title[:63]
        nid.dwInfoFlags = NIIF_USER if h_icon else NIIF_INFO
        nid.uTimeoutOrVersion = 5000

        ctypes.windll.shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid))
        time.sleep(6)
        ctypes.windll.shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
        if h_icon:
            ctypes.windll.user32.DestroyIcon(h_icon)
    except Exception:
        pass


def _send_windows_rip_notification(
    app_name: str,
    total: int,
    success: int,
    errors: int,
    out_folder: str = "",
    cancelled: bool = False,
    timed_out: bool = False,
    lang: str = "en",
    parent_hwnd: int = 0,
):
    def _worker():
        if sys.platform != "win32":
            return

        icon_ico = _find_asset_path("CompactDisc.ico")
        icon_png = _find_asset_path("CompactDisc.png") or icon_ico
        _register_app_user_model_id(APP_USER_MODEL_ID, app_name, icon_ico)

        target_lang = lang or getattr(i18n, "lang", "en")
        if target_lang in ("zh-CN", "cn", "zh"):
            target_lang = "zh_CN"
        elif target_lang in ("zh-TW", "tw", "hk"):
            target_lang = "zh_TW"

        def _get_notif_text(sub_key, **kwargs):
            val = None
            if target_lang in TRANSLATIONS and "notification" in TRANSLATIONS[target_lang]:
                val = TRANSLATIONS[target_lang]["notification"].get(sub_key)
            if not val and "en" in TRANSLATIONS and "notification" in TRANSLATIONS["en"]:
                val = TRANSLATIONS["en"]["notification"].get(sub_key)
            if not val:
                val = t(f"notification.{sub_key}", **kwargs)
            elif kwargs and isinstance(val, str):
                try:
                    val = val.format(**kwargs)
                except Exception:
                    pass
            return val

        if timed_out:
            status_text = _get_notif_text("rip_timeout")
        elif cancelled:
            status_text = _get_notif_text("rip_stopped")
        elif errors == 0:
            status_text = _get_notif_text("rip_done")
        else:
            status_text = _get_notif_text("rip_done_with_err")

        stats_text = _get_notif_text("rip_stats", success=success, errors=errors, total=total)

        toast_sent = False
        try:
            import base64
            import xml.sax.saxutils as xml_escape

            icon_path_str = os.path.abspath(icon_png).replace("\\", "/") if icon_png else ""
            img_xml = (
                f'<image placement="appLogoOverride" hint-crop="circle" src="{xml_escape.escape(icon_path_str)}"/>'
                if icon_path_str
                else ""
            )
            toast_xml = f'''<toast duration="short">
  <visual>
    <binding template="ToastGeneric">
      {img_xml}
      <text>{xml_escape.escape(app_name)}</text>
      <text>{xml_escape.escape(status_text)}</text>
      <text>{xml_escape.escape(stats_text)}</text>
    </binding>
  </visual>
</toast>'''
            ps_code = f'''
$ProgressPreference = 'SilentlyContinue'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml(@'
{toast_xml}
'@)
$toast = [Windows.UI.Notifications.ToastNotification]::new($xml)
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('{APP_USER_MODEL_ID}').Show($toast)
'''
            encoded = base64.b64encode(ps_code.encode("utf-16le")).decode("ascii")
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startupinfo.wShowWindow = 0
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
                capture_output=True,
                text=True,
                startupinfo=startupinfo,
                creationflags=0x08000000,
                timeout=8,
            )
            if proc.returncode == 0:
                toast_sent = True
        except Exception:
            toast_sent = False

        if not toast_sent:
            try:
                _show_balloon_fallback(
                    parent_hwnd=parent_hwnd,
                    title=f"{app_name} - {status_text}",
                    text=stats_text,
                    icon_ico=icon_ico,
                )
            except Exception:
                pass

    threading.Thread(target=_worker, name="RipNotificationThread", daemon=True).start()


# ─────────────────────────────────────────────
#  Multi-Monitor & Window Positioning Helpers
# ─────────────────────────────────────────────
if sys.platform == "win32":
    try:
        from ctypes import wintypes

        class _RECT(ctypes.Structure):
            _fields_ = [
                ("left", ctypes.c_long),
                ("top", ctypes.c_long),
                ("right", ctypes.c_long),
                ("bottom", ctypes.c_long),
            ]

        class _POINT(ctypes.Structure):
            _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

        class _MONITORINFO(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("rcMonitor", _RECT),
                ("rcWork", _RECT),
                ("dwFlags", wintypes.DWORD),
            ]
    except Exception:
        pass


def get_monitor_work_area(widget_or_hwnd):
    if sys.platform == "win32":
        try:
            user32 = ctypes.windll.user32
            hwnd = None
            if isinstance(widget_or_hwnd, int):
                hwnd = widget_or_hwnd
            elif hasattr(widget_or_hwnd, "winfo_id"):
                try:
                    win_id = widget_or_hwnd.winfo_id()
                    if win_id:
                        hwnd = user32.GetAncestor(win_id, 2) or win_id
                except Exception:
                    pass

            hmon = None
            if hwnd:
                hmon = user32.MonitorFromWindow(hwnd, 2)

            if not hmon and hasattr(widget_or_hwnd, "winfo_rootx"):
                try:
                    px = widget_or_hwnd.winfo_rootx()
                    py = widget_or_hwnd.winfo_rooty()
                    pw = max(1, widget_or_hwnd.winfo_width())
                    ph = max(1, widget_or_hwnd.winfo_height())
                    pt = _POINT(px + pw // 2, py + ph // 2)
                    hmon = user32.MonitorFromPoint(pt, 2)
                except Exception:
                    pass

            if hmon:
                mi = _MONITORINFO()
                mi.cbSize = ctypes.sizeof(_MONITORINFO)
                if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                    return (mi.rcWork.left, mi.rcWork.top, mi.rcWork.right, mi.rcWork.bottom)
        except Exception:
            pass

    try:
        top = widget_or_hwnd.winfo_toplevel() if hasattr(widget_or_hwnd, "winfo_toplevel") else widget_or_hwnd
        rx = top.winfo_rootx()
        ry = top.winfo_rooty()
        sw = top.winfo_screenwidth()
        sh = top.winfo_screenheight()
        return (rx, ry, rx + sw, ry + sh)
    except Exception:
        return (0, 0, 1920, 1080)


def position_window_on_parent(window, parent=None, width=None, height=None, min_w=None, min_h=None, show=True):
    if window is None:
        return (0, 0, 400, 300)

    if parent is None:
        try:
            parent = window.master
        except Exception:
            pass

    parent_top = None
    if parent:
        try:
            parent_top = parent.winfo_toplevel() if hasattr(parent, "winfo_toplevel") else parent
        except Exception:
            parent_top = parent

    try:
        window.update_idletasks()
    except Exception:
        pass

    try:
        req_w = window.winfo_reqwidth()
        req_h = window.winfo_reqheight()
    except Exception:
        req_w, req_h = 400, 300

    dw = width if width is not None else req_w
    dh = height if height is not None else req_h
    if min_w is not None:
        dw = max(dw, min_w)
    if min_h is not None:
        dh = max(dh, min_h)

    mon_x1, mon_y1, mon_x2, mon_y2 = get_monitor_work_area(parent_top or window)
    mon_w = max(400, mon_x2 - mon_x1)
    mon_h = max(300, mon_y2 - mon_y1)

    dw = min(dw, mon_w - 40)
    dh = min(dh, mon_h - 60)
    if min_w is not None and min_w <= dw:
        dw = max(min_w, dw)
    if min_h is not None and min_h <= dh:
        dh = max(min_h, dh)

    has_parent_coords = False
    if parent_top and hasattr(parent_top, "winfo_rootx"):
        try:
            parent_top.update_idletasks()
            pw = parent_top.winfo_width()
            ph = parent_top.winfo_height()
            px = parent_top.winfo_rootx()
            py = parent_top.winfo_rooty()
            if pw > 100 and ph > 100:
                has_parent_coords = True
                pcx = px + pw // 2
                pcy = py + ph // 2
        except Exception:
            has_parent_coords = False

    if not has_parent_coords:
        pcx = mon_x1 + mon_w // 2
        pcy = mon_y1 + mon_h // 2

    cx = pcx - dw // 2
    cy = pcy - dh // 2

    nx = max(mon_x1, min(mon_x2 - dw, cx))
    ny = max(mon_y1, min(mon_y2 - dh, cy))

    try:
        window.geometry(f"{dw}x{dh}+{nx}+{ny}")
    except Exception:
        pass

    if parent_top and hasattr(window, "transient"):
        try:
            window.transient(parent_top)
        except Exception:
            pass

    if show and hasattr(window, "deiconify"):
        try:
            window.deiconify()
        except Exception:
            pass

    return nx, ny, dw, dh


# ─────────────────────────────────────────────
#  Process Priority & Watchdog / Kill Helpers
# ─────────────────────────────────────────────
BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
IDLE_PRIORITY_CLASS         = 0x00000040
NORMAL_PRIORITY_CLASS       = 0x00000020
ABOVE_NORMAL_PRIORITY_CLASS = 0x00008000
HIGH_PRIORITY_CLASS         = 0x00000080

RIPPING_PRIORITY_MAP = {
    "Low": BELOW_NORMAL_PRIORITY_CLASS,
    "Medium": NORMAL_PRIORITY_CLASS,
    "High": HIGH_PRIORITY_CLASS,
}

DISC_READ_TIMEOUT_SECONDS  = 30.0
GRACEFUL_TERMINATE_TIMEOUT = 3.0


def get_subprocess_kwargs(extra_flags: int = 0) -> dict:
    kwargs = {}
    if sys.platform == "win32":
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        if extra_flags:
            creation_flags |= extra_flags
        kwargs["creationflags"] = creation_flags

        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= getattr(subprocess, "STARTF_USESHOWWINDOW", 0x00000001)
        startupinfo.wShowWindow = 0
        kwargs["startupinfo"] = startupinfo
    return kwargs


def get_priority_creation_flag(priority_level: str = "Low") -> int:
    return RIPPING_PRIORITY_MAP.get(priority_level, BELOW_NORMAL_PRIORITY_CLASS)


def set_process_priority(proc, priority_level: str = "Low", low_io: bool = True) -> None:
    if not proc or not hasattr(proc, "_handle"):
        return
    p_flag = RIPPING_PRIORITY_MAP.get(priority_level, BELOW_NORMAL_PRIORITY_CLASS)
    try:
        ctypes.windll.kernel32.SetPriorityClass(int(proc._handle), p_flag)
    except Exception:
        pass
    try:
        io_val = 1 if (priority_level == "Low" and low_io) else 2
        io_priority = ctypes.c_ulong(io_val)
        ctypes.windll.ntdll.NtSetInformationProcess(
            int(proc._handle), 33, ctypes.byref(io_priority), ctypes.sizeof(io_priority)
        )
    except Exception:
        pass


def set_low_process_priority(proc, low_io: bool = True) -> None:
    set_process_priority(proc, priority_level="Low", low_io=low_io)


def kill_process_tree(proc, force: bool = False) -> None:
    if not proc or proc.poll() is not None:
        return
    pid = getattr(proc, "pid", None)
    if not force:
        try:
            proc.terminate()
        except Exception:
            pass
    else:
        if pid:
            try:
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(pid)],
                    capture_output=True,
                    **get_subprocess_kwargs(),
                )
            except Exception:
                pass
        try:
            proc.kill()
        except Exception:
            pass


def terminate_and_kill(proc, graceful_timeout: float = 3.0) -> None:
    if not proc or proc.poll() is not None:
        return
    try:
        proc.terminate()
    except Exception:
        pass

    deadline = time.time() + graceful_timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            return
        time.sleep(0.1)

    if proc.poll() is None:
        kill_process_tree(proc, force=True)


# ─────────────────────────────────────────────
#  Single-Instance Lock & Window Activation
# ─────────────────────────────────────────────
SINGLE_INSTANCE_MUTEX_NAME = "Global\\Disc_Ripper_Pro_Unique_Mutex_Lock"
_APP_MUTEX_HANDLE = None


def acquire_single_instance_lock(name: str = SINGLE_INSTANCE_MUTEX_NAME) -> bool:
    global _APP_MUTEX_HANDLE
    if sys.platform != "win32":
        return True

    ERROR_ALREADY_EXISTS = 183
    ERROR_ACCESS_DENIED = 5

    try:
        handle = ctypes.windll.kernel32.CreateMutexW(None, True, name)
        err = ctypes.windll.kernel32.GetLastError()
        if not handle and err == ERROR_ACCESS_DENIED:
            fallback_name = "Local\\" + name.replace("Global\\", "")
            handle = ctypes.windll.kernel32.CreateMutexW(None, True, fallback_name)
            err = ctypes.windll.kernel32.GetLastError()

        if err == ERROR_ALREADY_EXISTS:
            if handle:
                ctypes.windll.kernel32.CloseHandle(handle)
            return False

        _APP_MUTEX_HANDLE = handle
        return True
    except Exception:
        return True


def release_single_instance_lock() -> None:
    global _APP_MUTEX_HANDLE
    if _APP_MUTEX_HANDLE:
        try:
            ctypes.windll.kernel32.ReleaseMutex(_APP_MUTEX_HANDLE)
        except Exception:
            pass
        try:
            ctypes.windll.kernel32.CloseHandle(_APP_MUTEX_HANDLE)
        except Exception:
            pass
        _APP_MUTEX_HANDLE = None


atexit.register(release_single_instance_lock)


def find_existing_window():
    if sys.platform != "win32":
        return None

    user32 = ctypes.windll.user32
    found_hwnd = [None]
    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def enum_cb(hwnd, lparam):
        length = user32.GetWindowTextLengthW(hwnd)
        if length > 0:
            buff = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buff, length + 1)
            title = buff.value
            if title.startswith(APP_NAME):
                owner = user32.GetWindow(hwnd, 4)
                if owner == 0 or not user32.IsWindow(owner):
                    found_hwnd[0] = hwnd
                    return False
        return True

    proc = WNDENUMPROC(enum_cb)
    for _ in range(10):
        user32.EnumWindows(proc, 0)
        if found_hwnd[0]:
            break
        time.sleep(0.1)

    return found_hwnd[0]


def activate_existing_window(hwnd=None) -> bool:
    if sys.platform != "win32":
        return False
    if not hwnd:
        hwnd = find_existing_window()
    if not hwnd:
        return False

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32

    SW_SHOWNORMAL = 1
    SW_RESTORE = 9

    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    else:
        user32.ShowWindow(hwnd, SW_SHOWNORMAL)

    try:
        fg_hwnd = user32.GetForegroundWindow()
        fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None) if fg_hwnd else 0
        cur_tid = kernel32.GetCurrentThreadId()
        attached = False
        if fg_tid and fg_tid != cur_tid:
            attached = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        if attached:
            user32.AttachThreadInput(cur_tid, fg_tid, False)
    except Exception:
        try:
            user32.SetForegroundWindow(hwnd)
        except Exception:
            pass
    return True


# ─────────────────────────────────────────────
#  Taskbar Progress (Deduplicated COM Calls)
# ─────────────────────────────────────────────
class WindowsTaskbarProgress:
    """Controls Windows Taskbar progress via ITaskbarList3 COM interface with deduplication."""
    TBPF_NOPROGRESS    = 0x00000000
    TBPF_INDETERMINATE = 0x00000001
    TBPF_NORMAL        = 0x00000002
    TBPF_ERROR         = 0x00000004
    TBPF_PAUSED        = 0x00000008

    def __init__(self, root_widget):
        self._root = root_widget
        self._taskbar = None
        self._set_progress_val_fn = None
        self._set_progress_state_fn = None
        self._hwnd = None
        self._supported = False
        self._last_state = None
        self._last_val = None
        self._last_total = None
        self._init_taskbar()

    def _init_taskbar(self):
        if sys.platform != "win32":
            return
        try:
            from ctypes import (
                POINTER, Structure, WINFUNCTYPE, c_byte, c_int, c_long,
                c_ulong, c_ulonglong, c_ushort, c_void_p, wintypes,
            )

            class GUID(Structure):
                _fields_ = [
                    ("Data1", c_ulong),
                    ("Data2", c_ushort),
                    ("Data3", c_ushort),
                    ("Data4", c_byte * 8),
                ]

            CLSID_TaskbarList = GUID(
                0x56FDF344, 0xFD6D, 0x11D0,
                (c_byte * 8)(0x95, 0x8A, 0x00, 0x60, 0x97, 0xC9, 0xA0, 0x90),
            )
            IID_ITaskbarList3 = GUID(
                0xEA1AFB91, 0x9E28, 0x4B86,
                (c_byte * 8)(0x90, 0xE9, 0x9E, 0x9F, 0x8A, 0x5E, 0xEF, 0xAF),
            )

            ctypes.windll.ole32.CoInitialize(None)
            taskbar = c_void_p()
            hr = ctypes.windll.ole32.CoCreateInstance(
                ctypes.byref(CLSID_TaskbarList),
                None,
                1,
                ctypes.byref(IID_ITaskbarList3),
                ctypes.byref(taskbar),
            )
            if hr != 0 or not taskbar.value:
                return

            vtable = ctypes.cast(taskbar.value, POINTER(POINTER(c_void_p))).contents
            self._taskbar = taskbar
            self._set_progress_val_fn = WINFUNCTYPE(
                c_long, c_void_p, wintypes.HWND, c_ulonglong, c_ulonglong
            )(vtable[9])
            self._set_progress_state_fn = WINFUNCTYPE(
                c_long, c_void_p, wintypes.HWND, c_int
            )(vtable[10])
            self._supported = True
        except Exception:
            self._supported = False

    def _get_hwnd(self):
        if not self._supported:
            return None
        if self._hwnd:
            return self._hwnd
        try:
            client_hwnd = self._root.winfo_id()
            if client_hwnd:
                hwnd = ctypes.windll.user32.GetAncestor(client_hwnd, 2)
                self._hwnd = hwnd if hwnd else client_hwnd
        except Exception:
            pass
        return self._hwnd

    def set_state(self, state):
        if state == self._last_state:
            return
        hwnd = self._get_hwnd()
        if not hwnd or not self._supported:
            return
        try:
            self._set_progress_state_fn(self._taskbar, hwnd, state)
            self._last_state = state
            if state == self.TBPF_NOPROGRESS:
                self._last_val = None
                self._last_total = None
        except Exception:
            pass

    def set_value(self, completed, total=100):
        if total <= 0:
            total = 100
        completed = max(0, min(int(completed), int(total)))
        total_i = int(total)
        if self._last_state == self.TBPF_NORMAL and self._last_val == completed and self._last_total == total_i:
            return
        hwnd = self._get_hwnd()
        if not hwnd or not self._supported:
            return
        try:
            if self._last_state != self.TBPF_NORMAL:
                self._set_progress_state_fn(self._taskbar, hwnd, self.TBPF_NORMAL)
                self._last_state = self.TBPF_NORMAL
            self._set_progress_val_fn(self._taskbar, hwnd, completed, total_i)
            self._last_val = completed
            self._last_total = total_i
        except Exception:
            pass

    def set_error(self):
        self.set_state(self.TBPF_ERROR)

    def set_paused(self):
        self.set_state(self.TBPF_PAUSED)

    def reset(self):
        self.set_state(self.TBPF_NOPROGRESS)


# ─────────────────────────────────────────────
#  Win32 Native Drag & Drop (WM_DROPFILES)
# ─────────────────────────────────────────────
def enable_win32_file_drop(window, callback: Callable[[List[str]], None]):
    """
    Hook WM_DROPFILES on a Tk window via Win32 DragAcceptFiles + SetWindowLongPtrW.
    Returns an unhook callable, or None if unsupported.
    """
    if sys.platform != "win32" or window is None:
        return None
    try:
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        shell32 = ctypes.windll.shell32

        window.update_idletasks()
        win_id = window.winfo_id()
        hwnd = user32.GetAncestor(win_id, 2) or win_id
        if not hwnd:
            return None

        GWL_WNDPROC = -4
        WM_DROPFILES = 0x0233

        is_64 = sys.maxsize > 2**32
        LRESULT = ctypes.c_longlong if is_64 else ctypes.c_long
        WPARAM = ctypes.c_ulonglong if is_64 else ctypes.c_uint
        LPARAM = ctypes.c_longlong if is_64 else ctypes.c_long
        WNDPROC_TYPE = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, WPARAM, LPARAM)

        if is_64:
            set_wnd_proc = user32.SetWindowLongPtrW
            set_wnd_proc.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
            set_wnd_proc.restype = ctypes.c_void_p
            call_wnd_proc = user32.CallWindowProcW
            call_wnd_proc.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, WPARAM, LPARAM]
            call_wnd_proc.restype = LRESULT
        else:
            set_wnd_proc = user32.SetWindowLongW
            set_wnd_proc.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
            set_wnd_proc.restype = ctypes.c_void_p
            call_wnd_proc = user32.CallWindowProcW
            call_wnd_proc.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, WPARAM, LPARAM]
            call_wnd_proc.restype = LRESULT

        shell32.DragAcceptFiles(hwnd, True)
        shell32.DragQueryFileW.argtypes = [ctypes.c_void_p, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT]
        shell32.DragQueryFileW.restype = wintypes.UINT
        shell32.DragFinish.argtypes = [ctypes.c_void_p]

        orig_proc_holder = [None]

        def _wnd_proc(h, msg, wp, lp):
            if msg == WM_DROPFILES:
                hdrop = ctypes.c_void_p(wp)
                paths: List[str] = []
                try:
                    count = shell32.DragQueryFileW(hdrop, 0xFFFFFFFF, None, 0)
                    for idx in range(count):
                        length = shell32.DragQueryFileW(hdrop, idx, None, 0)
                        if length > 0:
                            buf = ctypes.create_unicode_buffer(length + 2)
                            shell32.DragQueryFileW(hdrop, idx, buf, length + 2)
                            if buf.value:
                                paths.append(buf.value)
                finally:
                    shell32.DragFinish(hdrop)
                if paths and callback:
                    try:
                        window.after(0, lambda p=paths: callback(p))
                    except Exception:
                        pass
                return 0
            return call_wnd_proc(orig_proc_holder[0], h, msg, wp, lp)

        cb_ref = WNDPROC_TYPE(_wnd_proc)
        fn_ptr = ctypes.cast(cb_ref, ctypes.c_void_p).value
        orig_proc_holder[0] = set_wnd_proc(hwnd, GWL_WNDPROC, fn_ptr)
        # Keep GC reference alive on the window
        window._win32_drop_proc_ref = cb_ref

        def _unhook():
            try:
                if orig_proc_holder[0]:
                    set_wnd_proc(hwnd, GWL_WNDPROC, orig_proc_holder[0])
                shell32.DragAcceptFiles(hwnd, False)
            except Exception:
                pass
            window._win32_drop_proc_ref = None

        return _unhook
    except Exception:
        return None
