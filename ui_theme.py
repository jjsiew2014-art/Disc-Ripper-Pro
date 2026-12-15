"""
ui_theme.py - Studio-Grade Theme Palettes, Typography, DPI & Scaling System
Part of Disc Ripper Pro
"""

import ctypes
import sys

APP_NAME = "Disc Ripper Pro"
APP_VERSION = "2.0.5"
APP_USER_MODEL_ID = "jjsiew.discripperpro.2.0.5"

# Refined dark studio palette (Obsidian/Slate with crisp contrast & status tokens)
THEME_DARK = {
    "bg_dark":          "#0B0E14",
    "bg_panel":         "#121621",
    "bg_card":          "#191F2E",
    "bg_card_selected": "#1E2540",
    "bg_hover":         "#232A40",
    "bg_input":         "#10141E",
    "accent":           "#6C63FF",
    "accent_hover":     "#847CFF",
    "accent_dim":       "#2D2A62",
    "success":          "#22C55E",
    "success_dim":      "#143824",
    "warning":          "#F59E0B",
    "warning_dim":      "#3A2A10",
    "error":            "#EF4444",
    "error_dim":        "#3C161B",
    "cyan":             "#06B6D4",
    "text_primary":     "#F1F4FF",
    "text_secondary":   "#9AA3BF",
    "text_muted":       "#6D7796",
    "border":           "#262E44",
    "border_accent":    "#574FE6",
    "progress_bg":      "#1D2336",
    "dat_tag":          "#EC4899",
    "mpg_tag":          "#F59E0B",
    "mp4_tag":          "#22C55E",
    "mov_tag":          "#6C63FF",
    "btn_primary_fg":   "#FFFFFF",
    "badge_fg":         "#E4E7FF",
    "rename_btn":       "#38BDF8",
    "rename_btn_hover": "#7DD3FC",
}

# Refined light studio palette (Crisp white/slate with WCAG AA+ button & badge contrast)
THEME_LIGHT = {
    "bg_dark":          "#EFF3F9",
    "bg_panel":         "#FFFFFF",
    "bg_card":          "#F8FAFD",
    "bg_card_selected": "#EEF2FF",
    "bg_hover":         "#E5ECF6",
    "bg_input":         "#F1F5FA",
    "accent":           "#4F46E5",
    "accent_hover":     "#4338CA",
    "accent_dim":       "#E0E7FF",
    "success":          "#16A34A",
    "success_dim":      "#DCFCE7",
    "warning":          "#D97706",
    "warning_dim":      "#FEF3C7",
    "error":            "#DC2626",
    "error_dim":        "#FEE2E2",
    "cyan":             "#0891B2",
    "text_primary":     "#0F172A",
    "text_secondary":   "#475569",
    "text_muted":       "#64748B",
    "border":           "#D8E0EE",
    "border_accent":    "#818CF8",
    "progress_bg":      "#E2E8F0",
    "dat_tag":          "#DB2777",
    "mpg_tag":          "#D97706",
    "mp4_tag":          "#16A34A",
    "mov_tag":          "#4F46E5",
    "btn_primary_fg":   "#FFFFFF",
    "badge_fg":         "#3730A3",
    "rename_btn":       "#0284C7",
    "rename_btn_hover": "#0369A1",
}

COLORS = dict(THEME_DARK)

BASE_FONTS = {
    "title":       ("Segoe UI", 22, "bold"),
    "header":      ("Segoe UI", 15, "bold"),
    "heading":     ("Segoe UI", 15, "bold"),
    "subheading":  ("Segoe UI", 13, "bold"),
    "subhead":     ("Segoe UI", 13, "bold"),
    "body":        ("Segoe UI", 11, "normal"),
    "body_bold":   ("Segoe UI", 11, "bold"),
    "small":       ("Segoe UI", 10, "normal"),
    "small_bold":  ("Segoe UI", 10, "bold"),
    "mono":        ("Consolas", 10, "normal"),
    "mono_bold":   ("Consolas", 10, "bold"),
    "badge":       ("Segoe UI", 9, "bold"),
    "tiny":        ("Segoe UI", 9, "normal"),
    "tiny_bold":   ("Segoe UI", 9, "bold"),
    "rename_btn":  ("Segoe UI", 15, "bold"),
    "emoji_32":    ("Segoe UI Emoji", 28, "normal"),
    "emoji_38":    ("Segoe UI Emoji", 34, "normal"),
    "emoji_64":    ("Segoe UI Emoji", 56, "normal"),
}

FONTS = {k: (spec[0], spec[1], spec[2] if len(spec) > 2 else "normal") for k, spec in BASE_FONTS.items()}

VCD_DAT_PATHS = ["MPEGAV", "MPEG2"]
VCD_MARKER = "VCD"

OUTPUT_FORMATS = {
    "DAT": {
        "ext": ".dat",
        "args": [],
        "desc": "Raw direct copy (VCD only)",
        "color": COLORS["dat_tag"],
    },
    "MPG": {
        "ext": ".mpg",
        "args": ["-c:v", "copy", "-c:a", "copy"],
        "desc": "MPEG-1/2 (native disc stream)",
        "color": COLORS["mpg_tag"],
    },
    "MP4": {
        "ext": ".mp4",
        "args": ["-c:v", "libx264", "-preset", "fast", "-crf", "18", "-c:a", "aac", "-b:a", "192k"],
        "desc": "H.264 + AAC (widely compatible)",
        "color": COLORS["mp4_tag"],
    },
    "MOV": {
        "ext": ".mov",
        "args": ["-c:v", "libx264", "-preset", "fast", "-crf", "18", "-c:a", "aac", "-b:a", "192k"],
        "desc": "QuickTime / Apple compatible",
        "color": COLORS["mov_tag"],
    },
}

AUDIO_FORMATS = {
    "WAV": {
        "ext": ".wav",
        "args": ["-vn", "-acodec", "pcm_s16le", "-ar", "44100"],
        "desc": "Lossless PCM audio",
        "color": COLORS["success"],
    },
    "MP3": {
        "ext": ".mp3",
        "args": ["-vn", "-acodec", "libmp3lame", "-q:a", "2"],
        "desc": "High quality compressed audio",
        "color": COLORS["warning"],
    },
}

_DPI_ENABLED = False
_SYSTEM_DPI_SCALE = None


def enable_dpi_awareness() -> None:
    """
    Configure Windows DPI awareness BEFORE creating the Tk root window so
    Tkinter metrics stay crisp without double-scaling blur.
    """
    global _DPI_ENABLED
    if _DPI_ENABLED or sys.platform != "win32":
        return
    _DPI_ENABLED = True
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def get_system_dpi_scale() -> float:
    """Return Windows system DPI scale factor (e.g. 1.5 at 144 DPI), cached."""
    global _SYSTEM_DPI_SCALE
    if _SYSTEM_DPI_SCALE is not None:
        return _SYSTEM_DPI_SCALE
    if sys.platform != "win32":
        _SYSTEM_DPI_SCALE = 1.0
        return 1.0
    if not _DPI_ENABLED:
        enable_dpi_awareness()
    try:
        dpi = 0
        try:
            dpi = int(ctypes.windll.user32.GetDpiForSystem())
        except Exception:
            dpi = 0
        if dpi <= 0:
            hdc = ctypes.windll.user32.GetDC(0)
            if hdc:
                try:
                    dpi = int(ctypes.windll.gdi32.GetDeviceCaps(hdc, 88))
                finally:
                    ctypes.windll.user32.ReleaseDC(0, hdc)
        scale = float(dpi) / 96.0 if dpi > 0 else 1.0
        _SYSTEM_DPI_SCALE = max(1.0, min(3.0, scale))
    except Exception:
        _SYSTEM_DPI_SCALE = 1.0
    return _SYSTEM_DPI_SCALE


def get_windows_theme() -> str:
    """Detect whether Windows app theme is light or dark via registry."""
    if sys.platform != "win32":
        return "dark"
    try:
        import winreg
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        )
        val, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
        winreg.CloseKey(key)
        return "light" if val == 1 else "dark"
    except Exception:
        return "dark"


def set_window_dark_mode(hwnd, dark=True) -> bool:
    """Set Windows DWM immersive dark mode on the window title bar."""
    if sys.platform != "win32" or not hwnd:
        return False
    try:
        DWMWA_USE_IMMERSIVE_DARK_MODE = 20
        val = ctypes.c_int(1 if dark else 0)
        res = ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, ctypes.byref(val), ctypes.sizeof(val)
        )
        if res != 0:
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, 19, ctypes.byref(val), ctypes.sizeof(val)
            )
        return True
    except Exception:
        return False


def apply_theme_palette(theme_name: str) -> None:
    palette = THEME_LIGHT if theme_name == "light" else THEME_DARK
    COLORS.update(palette)
    for fmt, key in (("DAT", "dat_tag"), ("MPG", "mpg_tag"), ("MP4", "mp4_tag"), ("MOV", "mov_tag")):
        if fmt in OUTPUT_FORMATS:
            OUTPUT_FORMATS[fmt]["color"] = COLORS[key]
    if "WAV" in AUDIO_FORMATS:
        AUDIO_FORMATS["WAV"]["color"] = COLORS["success"]
    if "MP3" in AUDIO_FORMATS:
        AUDIO_FORMATS["MP3"]["color"] = COLORS["warning"]


_scale_provider = None


def set_scale_provider(fn) -> None:
    global _scale_provider
    _scale_provider = fn


def scale_val(val: int, scale=None) -> int:
    if scale is None:
        if _scale_provider is not None:
            try:
                user_scale = float(_scale_provider())
            except Exception:
                user_scale = 1.0
        else:
            user_scale = 1.0
        eff_scale = get_system_dpi_scale() * user_scale
    else:
        eff_scale = float(scale)
    return max(1, int(round(val * eff_scale)))


def apply_font_scale(root, scale: float = 1.0) -> None:
    import tkinter.font as tkFont
    for k, spec in BASE_FONTS.items():
        fam, size = spec[0], spec[1]
        weight = spec[2] if len(spec) > 2 else "normal"
        scaled_size = max(8, int(round(size * scale)))
        configured = False
        if k in FONTS and isinstance(FONTS[k], tkFont.Font):
            try:
                FONTS[k].configure(size=scaled_size)
                configured = True
            except Exception:
                configured = False
        if not configured:
            try:
                FONTS[k] = tkFont.Font(root, family=fam, size=scaled_size, weight=weight)
            except Exception:
                FONTS[k] = (fam, scaled_size, weight)


def font_point_size(font_obj_or_tuple, default: int = 10) -> int:
    """Safely read point size from either a tkFont.Font instance or tuple."""
    try:
        if hasattr(font_obj_or_tuple, "cget"):
            return abs(int(font_obj_or_tuple.cget("size")))
        if isinstance(font_obj_or_tuple, (tuple, list)) and len(font_obj_or_tuple) >= 2:
            return abs(int(font_obj_or_tuple[1]))
    except Exception:
        pass
    return default
