"""
Disc Ripper Pro - Studio-grade VCD & DVD-Video Extractor
A clean, modern desktop GUI tool to browse, select, and convert VCD (.DAT)
and unencrypted DVD-Video (VIDEO_TS / ISO / folder) content to MP4/MOV/MPG/WAV/MP3.
"""

import atexit
import collections
import ctypes
from datetime import datetime
import json
import os
from pathlib import Path
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Any, Dict, List, Optional, Tuple

import disc_detector
from disc_detector import DiscCheckResult, flush_optical_drive_cache
import dvd_diagnostics
import dvd_engine
import iso_handler

# Re-exported extracted modules for backward compatibility across callers and tests
from i18n_manager import I18n, TRANSLATIONS, i18n, t
from rip_pipeline import (
    FFmpegProgress,
    HandBrakeProgress,
    UIEventQueue,
    format_eta,
    format_hb_eta,
    parse_ffmpeg_progress,
    parse_handbrake_progress,
)
from ui_dialogs import (
    BatchRenameDialog,
    DiscHealthModeDialog,
    DiscHealthProgressDialog,
    DiscHealthResultDialog,
    SettingsDialog,
    open_batch_rename_dialog,
    open_settings_dialog,
)
from ui_theme import (
    APP_NAME,
    APP_USER_MODEL_ID,
    APP_VERSION,
    AUDIO_FORMATS,
    BASE_FONTS,
    COLORS,
    FONTS,
    OUTPUT_FORMATS,
    THEME_DARK,
    THEME_LIGHT,
    VCD_DAT_PATHS,
    VCD_MARKER,
    apply_font_scale,
    apply_theme_palette,
    enable_dpi_awareness,
    font_point_size,
    get_windows_theme,
    scale_val,
    set_scale_provider,
    set_window_dark_mode,
)
from ui_widgets import AutoHideScrollbar, FlatButton, LogConsole, Tooltip, VideoCard
from win32_utils import (
    ABOVE_NORMAL_PRIORITY_CLASS,
    BELOW_NORMAL_PRIORITY_CLASS,
    DISC_READ_TIMEOUT_SECONDS,
    GRACEFUL_TERMINATE_TIMEOUT,
    HIGH_PRIORITY_CLASS,
    IDLE_PRIORITY_CLASS,
    NORMAL_PRIORITY_CLASS,
    RIPPING_PRIORITY_MAP,
    WindowsTaskbarProgress,
    _find_asset_path,
    _register_app_user_model_id,
    _send_windows_rip_notification,
    _show_balloon_fallback,
    acquire_single_instance_lock,
    activate_existing_window,
    enable_win32_file_drop,
    find_existing_window,
    get_header_icon,
    get_monitor_work_area,
    get_priority_creation_flag,
    get_subprocess_kwargs,
    kill_process_tree,
    position_window_on_parent,
    release_single_instance_lock,
    set_low_process_priority,
    set_process_priority,
    set_window_icon,
    terminate_and_kill,
)


# ─────────────────────────────────────────────
#  Environment, Drive & Media Helper Wrappers
# ─────────────────────────────────────────────
def get_cd_drives():
    """Return list of optical drive letters on Windows."""
    return disc_detector.get_optical_drives()


def detect_disc(path_or_drive):
    """Inspect optical drive or folder and determine media type (VCD, DVD-Video, etc.)."""
    return disc_detector.detect_disc(path_or_drive)


def is_vcd_disc(drive_path):
    """Robust check if the given path/drive contains a valid VCD or DVD disc."""
    return disc_detector.detect_disc(drive_path)


def is_vcd_folder(path):
    """Return True if the given path looks like a VCD structure."""
    return disc_detector.detect_disc(path).is_vcd


def is_dvd_folder(path):
    """Return True if the given path looks like a DVD-Video structure."""
    return disc_detector.detect_disc(path).is_dvd


def find_dat_files(base_path):
    """Return list of unique .DAT file paths from a VCD directory."""
    base = Path(base_path)
    seen = set()
    found = []

    def add_file(p):
        try:
            real_p = p.resolve()
            key = str(real_p).lower()
            if key not in seen and real_p.is_file():
                seen.add(key)
                found.append(str(real_p))
        except Exception:
            pass

    for sub in VCD_DAT_PATHS:
        sub_path = base / sub
        if sub_path.is_dir():
            for p in sorted(sub_path.glob("*.[dD][aA][tT]")):
                add_file(p)
            for p in sorted(sub_path.glob("*.DAT")):
                add_file(p)

    if not found:
        for p in sorted(base.glob("*.[dD][aA][tT]")):
            add_file(p)
        for p in sorted(base.glob("*.DAT")):
            add_file(p)

    return found


def get_subprocess_env():
    """Return a copy of os.environ with UTF-8 encoding configured for child processes."""
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    return env


def sanitize_filename(name: str, fallback: str = "track") -> str:
    return dvd_engine.sanitize_filename(name, fallback=fallback)


def sanitize_path(path_str: str) -> str:
    """Sanitize a full file path by normalizing directory and sanitizing filename."""
    if not path_str:
        return ""
    try:
        p = Path(path_str)
        safe_name = sanitize_filename(p.name)
        if p.parent and str(p.parent) != ".":
            return str(p.parent / safe_name)
        return safe_name
    except Exception:
        return path_str


def get_volume_label(path: str) -> str:
    """Return the sanitized volume label of a drive or directory on Windows, or empty string."""
    with disc_detector.suppress_windows_error_dialogs():
        try:
            drive = os.path.splitdrive(os.path.abspath(path))[0]
            if drive:
                if not drive.endswith("\\"):
                    drive += "\\"
                vol_buf = ctypes.create_unicode_buffer(261)
                ok = ctypes.windll.kernel32.GetVolumeInformationW(
                    ctypes.c_wchar_p(drive), vol_buf, len(vol_buf), None, None, None, None, 0
                )
                if not ok and ctypes.windll.kernel32.GetLastError() == 1110:
                    ok = ctypes.windll.kernel32.GetVolumeInformationW(
                        ctypes.c_wchar_p(drive), vol_buf, len(vol_buf), None, None, None, None, 0
                    )
                if ok and vol_buf.value:
                    return sanitize_filename(vol_buf.value.strip())
        except Exception:
            pass
    return ""


def find_ffmpeg():
    """Return paths to ffmpeg and ffprobe, prioritizing bundled binaries over system PATH."""
    return dvd_engine.find_ffmpeg_tools()


def probe_video(ffprobe_path, file_path):
    """Use ffprobe to get video metadata. Returns dict or fallback metadata."""
    try:
        cmd = [
            ffprobe_path, "-v", "quiet", "-print_format", "json",
            "-show_streams", "-show_format", file_path,
        ]
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=get_subprocess_env(),
            timeout=15,
            **get_subprocess_kwargs(extra_flags=BELOW_NORMAL_PRIORITY_CLASS),
        )
        data = json.loads(result.stdout) if (result.stdout and result.stdout.strip()) else {}
        clean_filename = sanitize_filename(Path(file_path).name, fallback="track")
        info = {
            "path": file_path,
            "filename": clean_filename,
            "size_mb": round(os.path.getsize(file_path) / 1024**2, 1),
            "duration": 0,
            "width": 0,
            "height": 0,
            "codec": "unknown",
            "fps": "?",
            "bitrate": "?",
        }
        fmt = data.get("format", {})
        if "duration" in fmt:
            try:
                info["duration"] = float(fmt["duration"])
            except (ValueError, TypeError):
                info["duration"] = 0
        if "bit_rate" in fmt:
            try:
                br = int(fmt["bit_rate"])
                info["bitrate"] = f"{br // 1000} kbps"
            except (ValueError, TypeError):
                pass

        tags = fmt.get("tags", {}) if isinstance(fmt, dict) else {}
        for k in ("title", "TITLE", "Title"):
            if k in tags and tags[k]:
                clean_title = sanitize_filename(str(tags[k]).strip())
                if clean_title:
                    info["title"] = clean_title
                    break

        for stream in data.get("streams", []):
            if stream.get("codec_type") == "video":
                info["codec"] = stream.get("codec_name", "unknown").upper()
                info["width"] = stream.get("width", 0)
                info["height"] = stream.get("height", 0)
                fps_str = stream.get("r_frame_rate", "0/1")
                try:
                    n, d = fps_str.split("/")
                    info["fps"] = f"{int(n)//int(d)} fps" if int(d) else "?"
                except Exception:
                    info["fps"] = "?"
                break
        return info
    except Exception:
        safe_name = sanitize_filename(Path(file_path).name, fallback="track")
        size = 0.0
        try:
            size = round(os.path.getsize(file_path) / 1024**2, 1)
        except Exception:
            pass
        return {
            "path": file_path,
            "filename": safe_name,
            "size_mb": size,
            "duration": 0,
            "width": 0,
            "height": 0,
            "codec": "VCD",
            "fps": "29 fps",
            "bitrate": "~1150 kbps",
        }


def format_duration(seconds):
    if not seconds:
        return "--:--"
    s = int(seconds)
    m, s = divmod(s, 60)
    h, m = divmod(m, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


# ─────────────────────────────────────────────
#  Lazy Console Proxy (Zero Startup Overhead)
# ─────────────────────────────────────────────
class _DeferredLogConsole:
    """Buffers log messages in memory until the Console Log window is opened."""

    def __init__(self, max_lines: int = 2000):
        self._buffer: "collections.deque[Tuple[str, str]]" = collections.deque(maxlen=max_lines)
        self._widget: Optional[LogConsole] = None
        self._lock = threading.Lock()

    def bind_console(self, console: LogConsole) -> None:
        with self._lock:
            self._widget = console
            pending = list(self._buffer)
        if pending:
            console.log_batch(pending)

    def unbind_console(self) -> None:
        with self._lock:
            self._widget = None

    def log(self, message, level: str = "info") -> None:
        with self._lock:
            self._buffer.append((str(message), level))
            widget = self._widget
        if widget is not None:
            widget.log(message, level)

    def log_batch(self, entries) -> None:
        items = [(str(m), l) for m, l in entries]
        if not items:
            return
        with self._lock:
            self._buffer.extend(items)
            widget = self._widget
        if widget is not None:
            widget.log_batch(items)

    def clear(self) -> None:
        with self._lock:
            self._buffer.clear()
            widget = self._widget
        if widget is not None:
            widget.clear()

    def apply_theme(self) -> None:
        widget = self._widget
        if widget is not None:
            widget.apply_theme()


# ─────────────────────────────────────────────
#  Main Application Window
# ─────────────────────────────────────────────
class VCDRipperApp(tk.Tk):
    def __getattr__(self, attr):
        if "tk" not in self.__dict__:
            raise AttributeError(attr)
        return super().__getattr__(attr)

    def __init__(self):
        enable_dpi_awareness()
        super().__init__()
        self.i18n = i18n
        self.title(t("header.title"))
        self.configure(bg=COLORS["bg_dark"])

        if sys.platform == "win32":
            try:
                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
                _register_app_user_model_id(APP_USER_MODEL_ID, APP_NAME, _find_asset_path("CompactDisc.ico"))
            except Exception:
                pass

        apply_font_scale(self, i18n.get_scale_factor())
        self._apply_window_scale(restore_saved=True)

        # Workspace state restored from config.json
        self._source_type = "NONE"
        self._source_disc_type = ""
        self._videos: List[dict] = []
        self._cards: List[VideoCard] = []
        self._selected_indices: set[int] = set()
        self._selected_chapters: set[Tuple[int, int]] = set()
        self._last_clicked_card_idx: Optional[int] = None
        self._last_clicked_chapter: Optional[Tuple[int, int]] = None

        self._dvd_rip_mode = tk.StringVar(value="title")
        self._output_folder = tk.StringVar(value=getattr(i18n, "output_folder", "") or "")
        saved_fmt = getattr(i18n, "output_format", "MP4")
        self._output_format = tk.StringVar(value=saved_fmt if saved_fmt in OUTPUT_FORMATS else "MP4")
        saved_mode = getattr(i18n, "output_mode", "video")
        self._output_mode = tk.StringVar(value=saved_mode if saved_mode in ("video", "audio", "both") else "video")
        saved_afmt = getattr(i18n, "audio_format", "WAV")
        self._audio_format = tk.StringVar(value=saved_afmt if saved_afmt in AUDIO_FORMATS else "WAV")
        self._vcd_path = tk.StringVar(value="")
        self._dat_rename_mp4 = tk.BooleanVar(value=bool(getattr(i18n, "dat_rename_mp4", True)))
        self._use_1080p = tk.BooleanVar(value=bool(getattr(i18n, "use_1080p", False)))
        self._auto_open_folder = tk.BooleanVar(value=bool(getattr(i18n, "auto_open_folder", True)))
        self._dvd_title_folder_var = tk.BooleanVar(value=bool(getattr(i18n, "dvd_title_folder", False)))
        self._dvd_timeline_var = tk.BooleanVar(value=bool(getattr(i18n, "dvd_timeline", False)))

        self._dvd_selected_audio_tracks: Dict[int, str] = {}
        self._dvd_selected_subtitles: Dict[int, Optional[dict]] = {}
        self._active_dvd_title_idx: int = 0
        self._audio_track_var = tk.StringVar(value="")
        self._target_title_var = tk.StringVar(value="")
        self._subtitle_mode = tk.StringVar(value="none")
        self._subtitle_var = tk.StringVar(value="")
        self._search_var = tk.StringVar(value="")

        self._ripping = False
        self._scanning = False
        self._pause_drive_poll = False
        self._cancel_requested = False
        self._current_proc = None
        self._poll_job = None
        self._poll_stop_event = threading.Event()
        self._ui_drain_job = None
        self._stale_check_job = None
        self._rebuild_ui_job = None
        self._rip_start_ts: float = 0.0
        self._drop_unhook = None

        # Batch rename session memory
        self._batch_seq_enabled = False
        self._batch_base_name = "Track"
        self._batch_start_index = "1"

        # Asynchronous tool discovery initial values
        self._ffmpeg: Optional[str] = None
        self._ffprobe: Optional[str] = None
        self._handbrake: Optional[str] = None
        self._handbrake_version: Optional[str] = None
        self._available_hw_encoders: Dict[str, bool] = {}
        self._tools_ready = False

        # Subsystems
        self._ui_queue = UIEventQueue(max_errors_per_sec=5)
        self._log = _DeferredLogConsole(max_lines=2000)
        self._log_window: Optional[tk.Toplevel] = None
        self._log_window_positioned = False
        self._about_dialog = None
        self._batch_rename_dialog = None
        self._last_non_vcd_drive = None
        self._last_disc_vol_name = None
        self._unsupported_dlg_open = False
        self._iso_manager = iso_handler.IsoManager()
        self._active_iso_info = None
        atexit.register(self._iso_manager.dismount_all)

        self._taskbar_progress = WindowsTaskbarProgress(self)
        i18n.set_refresh_callback(self._refresh_ui)
        i18n.set_theme_callback(self._on_theme_changed)
        i18n.set_scale_callback(self._on_scale_changed)

        self._build_ui()
        self._apply_ttk_styles()
        self._wire_workspace_var_traces()
        self._bind_shortcuts()

        self._set_window_icon(self)
        self.after(120, lambda: self._set_window_icon(self) if self.winfo_exists() else None)
        self.bind_all("<MouseWheel>", self._on_global_mousewheel)
        self._drop_unhook = None

        self._discover_tools_async()
        self._start_drive_poll()
        self._stale_check_job = self.after(600, self._check_stale_dvd_scan_session)

    # ── Async Tool Discovery & Workspace Persistence ──
    def _discover_tools_async(self):
        def _worker():
            ff, fp = find_ffmpeg()
            hb = dvd_engine.find_handbrake()
            hb_ver = dvd_engine.get_handbrake_version(hb) if hb else None
            hw_avail = dvd_engine.detect_available_hw_encoders(ffmpeg_path=ff, handbrake_path=hb)

            def _apply():
                if not self.winfo_exists():
                    return
                self._ffmpeg = ff
                self._ffprobe = fp
                self._handbrake = hb
                self._handbrake_version = hb_ver
                self._available_hw_encoders = hw_avail
                self._tools_ready = True

                if hb:
                    self._log.log(f"HandBrakeCLI detected: {hb_ver or hb}", "success")
                else:
                    self._log.log("HandBrakeCLI not detected. DVD pipeline will use FFmpeg / IFO backend.", "info")

                enabled_hw = [k for k in ("nvenc", "qsv", "amf") if hw_avail.get(k)]
                if enabled_hw:
                    self._log.log(f"Hardware encoders detected: {', '.join(h.upper() for h in enabled_hw)}", "info")

                if not ff:
                    self._show_ffmpeg_warning()

                if hasattr(self, "_about_dialog") and self._about_dialog and self._about_dialog.winfo_exists():
                    try:
                        self._about_dialog.update_lang()
                    except Exception:
                        pass

            try:
                self.after(0, _apply)
            except Exception:
                pass

        threading.Thread(target=_worker, name="ToolDiscoveryThread", daemon=True).start()

    def _wire_workspace_var_traces(self):
        def _save_pref(key: str, var: tk.Variable):
            try:
                i18n.update_workspace_prefs(save=True, **{key: var.get()})
            except Exception:
                pass

        self._output_folder.trace_add("write", lambda *_: _save_pref("output_folder", self._output_folder))
        self._output_format.trace_add("write", lambda *_: _save_pref("output_format", self._output_format))
        self._output_mode.trace_add("write", lambda *_: _save_pref("output_mode", self._output_mode))
        self._audio_format.trace_add("write", lambda *_: _save_pref("audio_format", self._audio_format))
        self._dat_rename_mp4.trace_add("write", lambda *_: _save_pref("dat_rename_mp4", self._dat_rename_mp4))
        self._use_1080p.trace_add("write", lambda *_: _save_pref("use_1080p", self._use_1080p))
        self._auto_open_folder.trace_add("write", lambda *_: _save_pref("auto_open_folder", self._auto_open_folder))
        self._dvd_title_folder_var.trace_add("write", lambda *_: _save_pref("dvd_title_folder", self._dvd_title_folder_var))
        self._dvd_timeline_var.trace_add("write", lambda *_: _save_pref("dvd_timeline", self._dvd_timeline_var))
        self._search_var.trace_add("write", lambda *_: self._apply_search_filter())

    def _bind_shortcuts(self):
        def _in_text_input() -> bool:
            try:
                w = self.focus_get()
                return isinstance(w, (tk.Entry, tk.Text, ttk.Entry, ttk.Combobox))
            except Exception:
                return False

        self.bind_all("<Control-o>", lambda _e: self._browse_source())
        self.bind_all("<Control-O>", lambda _e: self._browse_iso())
        self.bind_all("<F5>", lambda _e: self._scan_disc())
        self.bind_all("<Control-r>", lambda _e: self._batch_rename())
        self.bind_all("<Control-l>", lambda _e: self._toggle_console())
        self.bind_all("<Control-comma>", lambda _e: self._show_about())
        self.bind_all("<Control-Return>", lambda _e: self._start_rip())
        self.bind_all("<Escape>", lambda _e: self._stop_rip() if self._ripping else None)
        self.bind_all("<Control-v>", self._on_paste_path)
        self.bind_all(
            "<Control-a>",
            lambda _e: (None if _in_text_input() else (self._select_all(), "break")[-1]),
        )

    def _on_paste_path(self, _event=None):
        try:
            w = self.focus_get()
            if isinstance(w, (tk.Entry, tk.Text, ttk.Entry, ttk.Combobox)):
                return None
        except Exception:
            pass
        try:
            clip = (self.clipboard_get() or "").strip()
        except Exception:
            return None
        if not clip:
            return None
        candidates = []
        for line in clip.splitlines():
            p = line.strip().strip('"').strip("'")
            if p and (os.path.isdir(p) or iso_handler.is_iso_file(p)):
                candidates.append(p)
        if candidates:
            self._on_files_dropped(candidates)
            return "break"
        return None

    def _on_files_dropped(self, paths: List[str]):
        if not paths or self._ripping or self._scanning:
            return
        for raw_p in paths:
            p = (raw_p or "").strip()
            if not p:
                continue
            if iso_handler.is_iso_file(p):
                self._load_iso_file(p)
                return
            if os.path.isdir(p):
                self._detect_label.configure(text=t("drive.detecting"), fg=COLORS["accent"])
                def _check_bg(folder=p):
                    chk = detect_disc(folder)
                    isos = [] if (chk.is_dvd or chk.is_vcd) else iso_handler.find_iso_files_in_dir(folder)
                    self.after(0, lambda: self._apply_browse_check(folder, chk, iso_files=isos))
                threading.Thread(target=_check_bg, daemon=True).start()
                return

    # ── Coalesced On-Demand 33ms UI Event Queue Loop ──
    def _schedule_ui_drain(self, delay_ms: int = 0):
        if getattr(self, "_ui_drain_job", None) is not None:
            return
        try:
            if self.winfo_exists():
                self._ui_drain_job = self.after(delay_ms, self._drain_ui_queue)
        except Exception:
            pass

    def _drain_ui_queue(self):
        self._ui_drain_job = None
        if hasattr(self, "_ui_queue") and self._ui_queue is not None:
            self._ui_queue.drain(
                on_logs=self._on_queued_logs,
                on_progress=self._on_queued_progress,
                on_card_status=self._on_queued_card_status,
            )
        has_pending = bool(
            hasattr(self, "_ui_queue") and self._ui_queue is not None and not self._ui_queue._q.empty()
        )
        if getattr(self, "_ripping", False) or getattr(self, "_scanning", False) or has_pending:
            try:
                if self.winfo_exists():
                    self._ui_drain_job = self.after(33, self._drain_ui_queue)
            except Exception:
                pass

    def _on_queued_logs(self, entries: List[Tuple[str, str]]):
        if hasattr(self, "_log") and self._log is not None:
            self._log.log_batch(entries)

    def _on_queued_progress(self, payload: Dict[str, Any]):
        pct = payload.get("pct")
        status_text = payload.get("status_text")
        meta_text = payload.get("meta_text")
        if pct is not None and hasattr(self, "_progress_var"):
            self._progress_var.set(pct)
            if hasattr(self, "_progress_pct"):
                self._progress_pct.configure(text=f"{int(pct)}%")
            if hasattr(self, "_taskbar_progress"):
                self._taskbar_progress.set_value(int(pct), 100)
        if status_text is not None and hasattr(self, "_progress_lbl"):
            self._progress_lbl.configure(text=status_text)
        if meta_text is not None and hasattr(self, "_progress_meta_lbl"):
            self._progress_meta_lbl.configure(text=meta_text)

    def _on_queued_card_status(self, card_idx: int, chapter_num: Optional[int], status: str, detail: str, output_path: Optional[str]):
        if 0 <= card_idx < len(getattr(self, "_cards", [])):
            card = self._cards[card_idx]
            try:
                if chapter_num is not None:
                    card.set_chapter_status(chapter_num, status, detail, output_path)
                else:
                    card.set_status(status, detail, output_path)
            except Exception:
                pass

    # ── Scale & Theme Handling ──
    def _apply_window_scale(self, restore_saved: bool = False):
        screen_w = self.winfo_screenwidth()
        screen_h = self.winfo_screenheight()
        target_w = min(scale_val(1360), screen_w - 40)
        target_h = min(scale_val(900), screen_h - 80)
        min_w = min(scale_val(1080), screen_w - 60)
        min_h = min(scale_val(700), screen_h - 100)
        self.minsize(min_w, min_h)

        if restore_saved:
            saved_geom = getattr(i18n, "window_geometry", "") or ""
            saved_max = bool(getattr(i18n, "window_maximized", False))
            if saved_geom:
                try:
                    self.geometry(saved_geom)
                    if saved_max:
                        self.state("zoomed")
                    return
                except Exception:
                    pass
        if self.state() != "zoomed":
            self.geometry(f"{target_w}x{target_h}")

    def _schedule_rebuild_ui(self, delay_ms=120):
        if getattr(self, "_rebuild_ui_job", None):
            try:
                self.after_cancel(self._rebuild_ui_job)
            except Exception:
                pass
            self._rebuild_ui_job = None

        def _do_rebuild():
            self._rebuild_ui_job = None
            if self.winfo_exists():
                self._rebuild_ui()
                self._set_window_icon(self)
                self.after(50, lambda: self._set_window_icon(self) if self.winfo_exists() else None)
                self.bind_all("<MouseWheel>", self._on_global_mousewheel)
                if self._tools_ready and not self._ffmpeg:
                    self._show_ffmpeg_warning()

        if delay_ms > 0:
            self._rebuild_ui_job = self.after(delay_ms, _do_rebuild)
        else:
            self.after_idle(_do_rebuild)

    def _on_scale_changed(self, scale_factor):
        apply_font_scale(self, scale_factor)
        self._apply_window_scale(restore_saved=False)
        has_dialog = bool(getattr(self, "_about_dialog", None) and self._about_dialog.winfo_exists())
        if has_dialog:
            if hasattr(self._about_dialog, "update_scale"):
                try:
                    self._about_dialog.update_scale()
                except Exception:
                    pass
            self._schedule_rebuild_ui(delay_ms=120)
        else:
            self._rebuild_ui()
            self._set_window_icon(self)
            self.bind_all("<MouseWheel>", self._on_global_mousewheel)

    def _on_theme_changed(self):
        """Instant in-place recoloring without tearing down widgets or track cards."""
        self._apply_theme()

    def _apply_theme(self):
        self.configure(bg=COLORS["bg_dark"])
        if sys.platform == "win32":
            try:
                hwnd = ctypes.windll.user32.GetAncestor(self.winfo_id(), 2) or self.winfo_id()
                set_window_dark_mode(hwnd, i18n.get_effective_theme() == "dark")
            except Exception:
                pass

        self._apply_ttk_styles()

        for attr, bg_k, fg_k in (
            ("_header", "bg_panel", None),
            ("_logo_lbl", "bg_panel", None),
            ("_title_lbl", "bg_panel", "text_primary"),
            ("_version_lbl", "bg_panel", "text_muted"),
            ("_top_frame", "bg_dark", None),
            ("_left_sidebar", "bg_panel", None),
            ("_left_scroll_area", "bg_panel", None),
            ("_left_canvas", "bg_panel", None),
            ("_left_content", "bg_panel", None),
            ("_source_section_lbl", "bg_panel", "accent"),
            ("_detect_icon", "bg_card", None),
            ("_detected_drive_lbl", "bg_card", "accent"),
            ("_path_lbl", "bg_panel", "text_muted"),
            ("_left_sep", "border", None),
            ("_sel_section_lbl", "bg_panel", "accent"),
            ("_sel_row", "bg_panel", None),
            ("_sel_count_lbl", "bg_panel", "text_muted"),
            ("_right_sidebar", "bg_panel", None),
            ("_right_bottom_frame", "bg_panel", None),
            ("_right_scroll_area", "bg_panel", None),
            ("_right_canvas", "bg_panel", None),
            ("_right_content", "bg_panel", None),
            ("_format_section_lbl", "bg_panel", "accent"),
            ("_fmt_container", "bg_panel", None),
            ("_video_panel", "bg_panel", None),
            ("_video_fmt_lbl", "bg_panel", "text_secondary"),
            ("_dat_mode_lbl", "bg_card", "text_secondary"),
            ("_rb_row", "bg_card", None),
            ("_res_title_lbl", "bg_card", "text_secondary"),
            ("_res_rb_row", "bg_card", None),
            ("_audio_track_panel", "bg_panel", None),
            ("_audio_track_lbl", "bg_panel", "text_secondary"),
            ("_audio_track_title_frame", "bg_card", None),
            ("_target_title_lbl", "bg_card", "text_secondary"),
            ("_audio_track_cb_frame", "bg_card", None),
            ("_audio_track_detail_lbl", "bg_card", "text_secondary"),
            ("_subtitle_panel", "bg_panel", None),
            ("_subtitle_lbl", "bg_panel", "text_secondary"),
            ("_subtitle_mode_row", "bg_card", None),
            ("_subtitle_cb_frame", "bg_card", None),
            ("_audio_panel", "bg_panel", None),
            ("_audio_fmt_lbl", "bg_panel", "text_secondary"),
            ("_right_sep", "border", None),
            ("_output_section_lbl", "bg_panel", "accent"),
            ("_out_action_row", "bg_panel", None),
            ("_out_lbl", "bg_panel", "text_muted"),
            ("_content_container", "bg_dark", None),
            ("_content_title_bar", "bg_dark", None),
            ("_content_title", "bg_dark", "text_primary"),
            ("_list_container", "bg_dark", None),
            ("_canvas", "bg_dark", None),
            ("_list_frame", "bg_dark", None),
            ("_empty_frame", "bg_dark", None),
            ("_empty_icon_lbl", "bg_dark", None),
            ("_empty_title_lbl", "bg_dark", "text_secondary"),
            ("_empty_sub_lbl", "bg_dark", "text_muted"),
            ("_scan_progress_frame", "bg_dark", None),
            ("_scan_progress_lbl", "bg_dark", "text_secondary"),
            ("_scan_progress_pct", "bg_dark", "cyan"),
            ("_progress_frame", "bg_dark", None),
            ("_progress_lbl", "bg_dark", "text_secondary"),
            ("_progress_meta_lbl", "bg_dark", "text_muted"),
            ("_progress_pct", "bg_dark", "accent"),
        ):
            w = getattr(self, attr, None)
            if w is not None:
                try:
                    kw = {"bg": COLORS[bg_k]}
                    if fg_k:
                        kw["fg"] = COLORS[fg_k]
                    w.configure(**kw)
                except Exception:
                    pass

        for card_attr in ("_detect_card", "_mode_card", "_fmt_card", "_dat_suboption_frame", "_res_suboption_frame", "_audio_track_card", "_subtitle_card", "_audio_fmt_card"):
            w = getattr(self, card_attr, None)
            if w is not None:
                try:
                    w.configure(bg=COLORS["bg_card"], highlightbackground=COLORS["border"])
                except Exception:
                    pass

        for btn_attr in ("_browse_btn", "_browse_iso_btn", "_scan_btn", "_sel_all_btn", "_sel_none_btn", "_sel_inv_btn", "_choose_folder_btn", "_open_out_btn", "_rip_btn", "_stop_btn"):
            w = getattr(self, btn_attr, None)
            if w is not None:
                try:
                    w.apply_theme()
                except Exception:
                    pass

        for hdr_btn, fg_key, afg_key in (
            ("_clear_all_btn", "text_secondary", "accent"),
            ("_console_btn", "text_secondary", "accent"),
            ("_about_btn", "text_secondary", "accent"),
            ("_batch_rename_btn", "accent", "accent_hover"),
            ("_eject_btn", "warning", "warning"),
        ):
            w = getattr(self, hdr_btn, None)
            if w is not None:
                try:
                    w.configure(
                        bg=COLORS["bg_card"],
                        fg=COLORS["text_muted"] if (hdr_btn == "_clear_all_btn" and self._ripping) else COLORS[fg_key],
                        activebackground=COLORS["bg_hover"],
                        activeforeground=COLORS[afg_key],
                    )
                except Exception:
                    pass

        if hasattr(self, "_video_count_badge"):
            self._video_count_badge.configure(
                bg=COLORS["accent_dim"], fg=COLORS.get("badge_fg", COLORS["text_primary"])
            )
        if hasattr(self, "_search_box"):
            self._search_box.configure(bg=COLORS.get("bg_input", COLORS["bg_card"]), highlightbackground=COLORS["border"])
        if hasattr(self, "_search_entry"):
            self._search_entry.configure(
                bg=COLORS.get("bg_input", COLORS["bg_card"]), fg=COLORS["text_primary"], insertbackground=COLORS["accent"]
            )
        if hasattr(self, "_search_clear_btn"):
            self._search_clear_btn.configure(bg=COLORS.get("bg_input", COLORS["bg_card"]), fg=COLORS["text_muted"])

        for rb_attr, fg_k in (
            ("_video_mode_rb", "accent"),
            ("_audio_mode_rb", "success"),
            ("_both_mode_rb", "warning"),
        ):
            w = getattr(self, rb_attr, None)
            if w is not None:
                w.configure(
                    bg=COLORS["bg_card"], fg=COLORS[fg_k], selectcolor=COLORS["bg_dark"],
                    activebackground=COLORS["bg_card"], activeforeground=COLORS[fg_k],
                )

        for rb_attr in ("_dat_raw_rb", "_dat_mp4_rb", "_res_orig_rb", "_res_1080p_rb", "_sub_none_rb", "_sub_soft_rb", "_sub_burn_rb"):
            w = getattr(self, rb_attr, None)
            if w is not None:
                w.configure(
                    bg=COLORS["bg_card"], fg=COLORS["text_primary"],
                    selectcolor=COLORS["bg_panel"], activebackground=COLORS["bg_card"],
                )

        for item in (*getattr(self, "_fmt_items", []), *getattr(self, "_audio_items", [])):
            item["frame"].configure(bg=COLORS["bg_card"])
            item["rb"].configure(bg=COLORS["bg_card"], selectcolor=COLORS["bg_panel"], activebackground=COLORS["bg_card"])
            item["lbl"].configure(bg=COLORS["bg_card"], fg=COLORS["text_secondary"])

        for chk_attr in ("_dvd_title_folder_chk", "_auto_open_chk", "_dvd_timeline_chk"):
            w = getattr(self, chk_attr, None)
            if w is not None:
                w.configure(bg=COLORS["bg_panel"], fg=COLORS["text_primary"], selectcolor=COLORS["bg_dark"], activebackground=COLORS["bg_panel"])

        self._update_format_greyout()
        self._update_sel_count()

        for card in self._cards:
            card.apply_theme()

        if self._log_window and self._log_window.winfo_exists():
            self._log_window.configure(bg=COLORS["bg_dark"])
            self._log_header.configure(bg=COLORS["bg_panel"])
            self._console_title_lbl.configure(bg=COLORS["bg_panel"], fg=COLORS["text_secondary"])
            self._console_clear_btn.configure(bg=COLORS["bg_panel"], fg=COLORS["text_muted"], activebackground=COLORS["bg_panel"])
            _set_log_dm = ctypes.windll.user32.GetAncestor(self._log_window.winfo_id(), 2) or self._log_window.winfo_id()
            try:
                set_window_dark_mode(_set_log_dm, i18n.get_effective_theme() == "dark")
            except Exception:
                pass
            self._log.apply_theme()

        if getattr(self, "_about_dialog", None) and self._about_dialog.winfo_exists():
            if hasattr(self._about_dialog, "update_theme"):
                self._about_dialog.update_theme()

    def _rebuild_ui(self):
        for job_attr in ("_canvas_resize_job", "_list_cfg_job", "_left_content_job", "_right_content_job", "_rebuild_ui_job"):
            job = getattr(self, job_attr, None)
            if job:
                try:
                    self.after_cancel(job)
                except Exception:
                    pass
                setattr(self, job_attr, None)

        self._last_canvas_width = None
        self._last_left_canvas_w = None
        self._last_right_canvas_w = None

        log_shown = False
        if self._log_window and self._log_window.winfo_exists():
            log_shown = self._log_window.state() not in ("withdrawn", "iconic")
            self._log.unbind_console()
            self._log_window.destroy()
            self._log_window = None

        for child in list(self.winfo_children()):
            if getattr(self, "_about_dialog", None) and child == self._about_dialog:
                continue
            try:
                child.destroy()
            except Exception:
                pass

        self.configure(bg=COLORS["bg_dark"])
        if sys.platform == "win32":
            try:
                hwnd = ctypes.windll.user32.GetAncestor(self.winfo_id(), 2) or self.winfo_id()
                set_window_dark_mode(hwnd, i18n.get_effective_theme() == "dark")
            except Exception:
                pass

        self._build_ui()
        self._apply_ttk_styles()

        if log_shown:
            self._toggle_console()

        if self._videos:
            saved_selected = set(self._selected_indices)
            saved_chapters = set(self._selected_chapters)
            self._cards.clear()
            self._selected_indices.clear()
            self._selected_chapters.clear()
            self._clear_list()
            if hasattr(self, "_empty_frame") and self._empty_frame.winfo_exists():
                self._empty_frame.pack_forget()

            for i, info in enumerate(self._videos):
                card = VideoCard(
                    self._list_frame, info, i,
                    on_toggle=self._on_card_toggle,
                    on_chapter_toggle=self._on_chapter_toggle,
                    on_shift_toggle=self._on_shift_card_toggle,
                    on_shift_chapter_toggle=self._on_shift_chapter_toggle,
                )
                card.pack(fill="x", padx=4, pady=3)
                self._cards.append(card)

            for idx in saved_selected:
                if idx < len(self._cards):
                    self._cards[idx].set_selected(True)
                    self._selected_indices.add(idx)

            for c_idx, c_num in saved_chapters:
                if c_idx < len(self._cards):
                    self._cards[c_idx].set_chapter_selected(c_num, True)
                    self._selected_chapters.add((c_idx, c_num))

            self._update_sel_count()
            self._update_format_visibility_for_source()
            self._update_audio_track_selector()
            self._update_subtitle_selector()
            self._apply_search_filter()
        else:
            self._clear_list()
            if hasattr(self, "_empty_frame") and self._empty_frame.winfo_exists():
                self._empty_frame.pack(fill="both", expand=True, pady=100)

        self._refresh_ui()
        if getattr(self, "_about_dialog", None) and self._about_dialog.winfo_exists():
            try:
                self._about_dialog.update_theme()
                self._about_dialog.lift()
            except Exception:
                pass

    # ── UI Construction (3-Column Balanced Studio Layout) ──
    def _build_ui(self):
        self._last_canvas_width = None
        self._last_left_canvas_w = None
        self._last_right_canvas_w = None
        self._last_left_sr = None
        self._last_right_sr = None
        self._last_list_sr = None

        # Header bar
        self._header = tk.Frame(self, bg=COLORS["bg_panel"], height=scale_val(68))
        self._header.pack(fill="x", side="top")
        self._header.pack_propagate(False)
        header = self._header

        header_icon = get_header_icon(scale_val(32))
        if header_icon:
            self._logo_lbl = tk.Label(header, image=header_icon, bg=COLORS["bg_panel"])
            self._logo_lbl.image = header_icon
            self._logo_lbl.pack(side="left", padx=(scale_val(20), scale_val(10)))
            self._title_lbl = tk.Label(
                header, text=t("header.title"), font=FONTS["title"], bg=COLORS["bg_panel"], fg=COLORS["text_primary"]
            )
            self._title_lbl.pack(side="left", padx=(0, scale_val(10)))
        else:
            self._logo_lbl = None
            self._title_lbl = tk.Label(
                header, text=t("header.title"), font=FONTS["title"], bg=COLORS["bg_panel"], fg=COLORS["text_primary"]
            )
            self._title_lbl.pack(side="left", padx=scale_val(24))

        self._version_lbl = tk.Label(
            header, text=f"v{APP_VERSION}", font=FONTS["body"], bg=COLORS["bg_panel"], fg=COLORS["text_muted"]
        )
        self._version_lbl.pack(side="left", pady=(scale_val(12), 0))

        self._clear_all_btn = tk.Button(
            header, text=t("header.clear_all"), font=FONTS["badge"], bg=COLORS["bg_card"], fg=COLORS["text_secondary"],
            activebackground=COLORS["bg_hover"], activeforeground=COLORS["accent"], relief="flat", bd=0,
            padx=scale_val(12), pady=scale_val(6), cursor="hand2", command=self._clear_all_action,
        )
        self._clear_all_btn.pack(side="right", padx=(scale_val(5), scale_val(20)))
        self._clear_all_tip = Tooltip(self._clear_all_btn, lambda: t("header.clear_all_tip"))

        self._console_btn = tk.Button(
            header, text=t("header.console"), font=FONTS["badge"], bg=COLORS["bg_card"], fg=COLORS["text_secondary"],
            activebackground=COLORS["bg_hover"], activeforeground=COLORS["accent"], relief="flat", bd=0,
            padx=scale_val(12), pady=scale_val(6), cursor="hand2", command=self._toggle_console,
        )
        self._console_btn.pack(side="right", padx=scale_val(5))

        self._about_btn = tk.Button(
            header, text=t("header.about"), font=FONTS["badge"], bg=COLORS["bg_card"], fg=COLORS["text_secondary"],
            activebackground=COLORS["bg_hover"], activeforeground=COLORS["accent"], relief="flat", bd=0,
            padx=scale_val(12), pady=scale_val(6), cursor="hand2", command=self._show_about,
        )
        self._about_btn.pack(side="right", padx=scale_val(5))

        self._batch_rename_btn = tk.Button(
            header, text=t("header.batch_rename"), font=FONTS["badge"], bg=COLORS["bg_card"], fg=COLORS["accent"],
            activebackground=COLORS["bg_hover"], activeforeground=COLORS["accent_hover"], relief="flat", bd=0,
            padx=scale_val(12), pady=scale_val(6), cursor="hand2", command=self._batch_rename,
        )
        self._batch_rename_btn.pack(side="right", padx=scale_val(5))

        self._eject_btn = tk.Button(
            header, text=t("header.eject_disc"), font=FONTS["badge"], bg=COLORS["bg_card"], fg=COLORS["warning"],
            activebackground=COLORS["bg_hover"], activeforeground=COLORS["warning"], relief="flat", bd=0,
            padx=scale_val(12), pady=scale_val(6), cursor="hand2", command=self._eject_disc,
        )
        self._eject_btn.pack(side="right", padx=scale_val(5))

        self._drive_lbl = tk.Label(
            header, text=t("header.no_disc"), font=FONTS["badge"], bg=COLORS["bg_panel"], fg=COLORS["text_muted"]
        )
        self._drive_lbl.pack(side="right", padx=(scale_val(14), scale_val(6)))

        # Main 3-column container
        self._top_frame = tk.Frame(self, bg=COLORS["bg_dark"])
        self._top_frame.pack(fill="both", expand=True)
        top_frame = self._top_frame

        # Left sidebar (290px base, DPI-scaled)
        self._left_sidebar = tk.Frame(top_frame, bg=COLORS["bg_panel"], width=scale_val(290))
        self._left_sidebar.pack(side="left", fill="y")
        self._left_sidebar.pack_propagate(False)

        self._left_scroll_area = tk.Frame(self._left_sidebar, bg=COLORS["bg_panel"])
        self._left_scroll_area.pack(fill="both", expand=True)
        self._left_scroll_area.grid_rowconfigure(0, weight=1)
        self._left_scroll_area.grid_columnconfigure(0, weight=1)

        self._left_canvas = tk.Canvas(
            self._left_scroll_area, bg=COLORS["bg_panel"], highlightthickness=0, yscrollincrement=scale_val(18)
        )
        left_vsb = AutoHideScrollbar(self._left_scroll_area, orient="vertical", command=self._left_canvas.yview)
        self._left_canvas.configure(yscrollcommand=left_vsb.set)
        self._left_canvas.grid(row=0, column=0, sticky="nsew")
        left_vsb.grid(row=0, column=1, sticky="ns")

        self._left_content = tk.Frame(self._left_canvas, bg=COLORS["bg_panel"])
        left_window = self._left_canvas.create_window((0, 0), window=self._left_content, anchor="nw")

        def _on_left_canvas_cfg(e):
            if getattr(self, "_last_left_canvas_w", None) != e.width:
                self._last_left_canvas_w = e.width
                self._left_canvas.itemconfig(left_window, width=e.width)
                if hasattr(self, "_detect_label"):
                    self._detect_label.configure(wraplength=max(scale_val(180), e.width - scale_val(56)))
                if hasattr(self, "_path_lbl"):
                    self._path_lbl.configure(wraplength=max(scale_val(180), e.width - scale_val(36)))

        self._left_canvas.bind("<Configure>", _on_left_canvas_cfg)

        def _apply_left_sr():
            self._left_content_job = None
            if hasattr(self, "_left_canvas") and self._left_canvas.winfo_exists():
                bb = self._left_canvas.bbox("all")
                if bb and bb != self._last_left_sr:
                    self._last_left_sr = bb
                    self._left_canvas.configure(scrollregion=bb)

        def _on_left_content_cfg(_e):
            if getattr(self, "_left_content_job", None):
                try:
                    self.after_cancel(self._left_content_job)
                except Exception:
                    pass
            self._left_content_job = self.after(24, _apply_left_sr)

        self._left_content.bind("<Configure>", _on_left_content_cfg)
        self._left_canvas._can_scroll = True
        self._build_left_sidebar(self._left_content)

        # Right sidebar (400px base, DPI-scaled)
        self._right_sidebar = tk.Frame(top_frame, bg=COLORS["bg_panel"], width=scale_val(400))
        self._right_sidebar.pack(side="right", fill="y")
        self._right_sidebar.pack_propagate(False)

        self._right_bottom_frame = tk.Frame(self._right_sidebar, bg=COLORS["bg_panel"])
        self._right_bottom_frame.pack(side="bottom", fill="x", padx=scale_val(16), pady=scale_val(14))

        self._rip_btn = FlatButton(
            self._right_bottom_frame, text=t("rip.start"), icon="⚡", style="primary", command=self._start_rip
        )
        self._rip_btn.pack(fill="x", pady=(0, 8))

        self._stop_btn = FlatButton(
            self._right_bottom_frame, text=t("rip.stop"), icon="⏹", style="danger", command=self._stop_rip
        )
        self._stop_btn.pack(fill="x")
        self._stop_btn.configure_state(False)

        self._right_scroll_area = tk.Frame(self._right_sidebar, bg=COLORS["bg_panel"])
        self._right_scroll_area.pack(side="top", fill="both", expand=True)
        self._right_scroll_area.grid_rowconfigure(0, weight=1)
        self._right_scroll_area.grid_columnconfigure(0, weight=1)

        self._right_canvas = tk.Canvas(
            self._right_scroll_area, bg=COLORS["bg_panel"], highlightthickness=0, yscrollincrement=scale_val(18)
        )
        right_vsb = AutoHideScrollbar(self._right_scroll_area, orient="vertical", command=self._right_canvas.yview)
        self._right_canvas.configure(yscrollcommand=right_vsb.set)
        self._right_canvas.grid(row=0, column=0, sticky="nsew")
        right_vsb.grid(row=0, column=1, sticky="ns")

        self._right_content = tk.Frame(self._right_canvas, bg=COLORS["bg_panel"])
        right_window = self._right_canvas.create_window((0, 0), window=self._right_content, anchor="nw")

        def _on_right_canvas_cfg(e):
            if getattr(self, "_last_right_canvas_w", None) != e.width:
                self._last_right_canvas_w = e.width
                self._right_canvas.itemconfig(right_window, width=e.width)
                if hasattr(self, "_out_lbl"):
                    self._out_lbl.configure(wraplength=max(scale_val(220), e.width - scale_val(40)))
                desc_wl = max(scale_val(200), e.width - scale_val(84))
                for dlbl in getattr(self, "_fmt_desc_lbls", {}).values():
                    dlbl.configure(wraplength=desc_wl)
                for albl in getattr(self, "_audio_desc_lbls", {}).values():
                    albl.configure(wraplength=desc_wl)

        self._right_canvas.bind("<Configure>", _on_right_canvas_cfg)

        def _apply_right_sr():
            self._right_content_job = None
            if hasattr(self, "_right_canvas") and self._right_canvas.winfo_exists():
                bb = self._right_canvas.bbox("all")
                if bb and bb != self._last_right_sr:
                    self._last_right_sr = bb
                    self._right_canvas.configure(scrollregion=bb)

        def _on_right_content_cfg(_e):
            if getattr(self, "_right_content_job", None):
                try:
                    self.after_cancel(self._right_content_job)
                except Exception:
                    pass
            self._right_content_job = self.after(24, _apply_right_sr)

        self._right_content.bind("<Configure>", _on_right_content_cfg)
        self._right_canvas._can_scroll = True
        self._build_right_sidebar(self._right_content)

        # Center area (Video list)
        self._content_container = tk.Frame(top_frame, bg=COLORS["bg_dark"])
        self._content_container.pack(side="left", fill="both", expand=True)
        self._build_content(self._content_container)

    def _ensure_log_window(self) -> tk.Toplevel:
        if self._log_window and self._log_window.winfo_exists():
            return self._log_window

        win = tk.Toplevel(self)
        win.withdraw()
        win.title(f"Console Log — {APP_NAME}")
        win.configure(bg=COLORS["bg_dark"])
        win.geometry(f"{scale_val(740)}x{scale_val(420)}")
        win.protocol("WM_DELETE_WINDOW", win.withdraw)
        self._set_window_icon(win)

        self._log_header = tk.Frame(win, bg=COLORS["bg_panel"], height=scale_val(38))
        self._log_header.pack(fill="x")
        self._log_header.pack_propagate(False)
        self._console_title_lbl = tk.Label(
            self._log_header, text=t("console.title"), font=FONTS["subhead"], bg=COLORS["bg_panel"], fg=COLORS["text_secondary"]
        )
        self._console_title_lbl.pack(side="left", padx=12, pady=6)
        self._console_clear_btn = tk.Button(
            self._log_header, text=t("console.clear"), font=FONTS["small"], bg=COLORS["bg_panel"], fg=COLORS["text_muted"],
            bd=0, cursor="hand2", activebackground=COLORS["bg_panel"], command=lambda: self._log.clear(),
        )
        self._console_clear_btn.pack(side="right", padx=16)

        console_widget = LogConsole(win)
        console_widget.pack(fill="both", expand=True)
        self._log.bind_console(console_widget)
        self._log_window = win
        return win

    def _build_left_sidebar(self, parent):
        self._source_section_lbl = self._section_label(parent, t("source.title"))

        self._detect_card = tk.Frame(
            parent, bg=COLORS["bg_card"], highlightbackground=COLORS["border"], highlightthickness=1
        )
        self._detect_card.pack(fill="x", padx=16, pady=(6, 0))
        self._detect_icon = tk.Label(self._detect_card, text="💿", font=FONTS["emoji_32"], bg=COLORS["bg_card"])
        self._detect_icon.pack(pady=(12, 0))
        self._detect_label = tk.Label(
            self._detect_card, text=t("drive.insert_vcd"), font=FONTS["body"], bg=COLORS["bg_card"],
            fg=COLORS["text_muted"], justify="center", wraplength=scale_val(200),
        )
        self._detect_label.pack(pady=(6, 0))
        self._detected_drive_lbl = tk.Label(
            self._detect_card, text="", font=FONTS["subhead"], bg=COLORS["bg_card"], fg=COLORS["accent"]
        )
        self._detected_drive_lbl.pack(pady=(4, 10))

        self._browse_btn = FlatButton(parent, text=t("source.browse"), icon="📁", style="ghost", command=self._browse_source)
        self._browse_btn.pack(fill="x", padx=16, pady=(10, 0))

        self._browse_iso_btn = FlatButton(parent, text=t("source.browse_iso"), icon="💿", style="ghost", command=self._browse_iso)
        self._browse_iso_btn.pack(fill="x", padx=16, pady=(8, 0))

        self._scan_btn = FlatButton(parent, text=t("source.scan"), icon="🔍", style="primary", command=self._scan_disc)
        self._scan_btn.pack(fill="x", padx=16, pady=(8, 0))

        self._path_lbl = tk.Label(
            parent, textvariable=self._vcd_path, font=FONTS["mono"], bg=COLORS["bg_panel"],
            fg=COLORS["text_muted"], wraplength=scale_val(214), justify="left",
        )
        self._path_lbl.pack(fill="x", padx=16, pady=(6, 0))

        self._left_sep = tk.Frame(parent, bg=COLORS["border"], height=1)
        self._left_sep.pack(fill="x", padx=16, pady=12)

        self._sel_section_lbl = self._section_label(parent, t("selection.title"))

        self._sel_row = tk.Frame(parent, bg=COLORS["bg_panel"])
        self._sel_row.pack(fill="x", padx=16, pady=(6, 0))
        self._sel_row.grid_columnconfigure((0, 1, 2), weight=1, uniform="sel_btns")

        self._sel_all_btn = FlatButton(
            self._sel_row, text=t("selection.all"), icon="☐", style="ghost",
            font=FONTS["small_bold"], padx=scale_val(6), pady=scale_val(7), command=self._select_all,
        )
        self._sel_all_btn.grid(row=0, column=0, sticky="ew", padx=(0, scale_val(4)))

        self._sel_none_btn = FlatButton(
            self._sel_row, text=t("selection.none"), icon="☐", style="ghost",
            font=FONTS["small_bold"], padx=scale_val(6), pady=scale_val(7), command=self._select_none,
        )
        self._sel_none_btn.grid(row=0, column=1, sticky="ew", padx=scale_val(2))

        self._sel_inv_btn = FlatButton(
            self._sel_row, text=t("selection.invert"), icon="⇄", style="ghost",
            font=FONTS["small_bold"], padx=scale_val(6), pady=scale_val(7), command=self._invert_selection,
        )
        self._sel_inv_btn.grid(row=0, column=2, sticky="ew", padx=(scale_val(4), 0))

        self._sel_count_lbl = tk.Label(
            parent, text=t("selection.count").format(n=0, total=0),
            font=FONTS["body"], bg=COLORS["bg_panel"], fg=COLORS["text_muted"],
        )
        self._sel_count_lbl.pack(padx=16, pady=(8, 12))

    def _build_right_sidebar(self, parent):
        self._format_section_lbl = self._section_label(parent, t("format.title"))

        self._mode_card = tk.Frame(
            parent, bg=COLORS["bg_card"], highlightbackground=COLORS["border"], highlightthickness=1
        )
        self._mode_card.pack(fill="x", padx=16, pady=(8, 0))

        self._video_mode_rb = tk.Radiobutton(
            self._mode_card, text=t("format.video_mode"), variable=self._output_mode, value="video",
            font=FONTS["small_bold"], bg=COLORS["bg_card"], fg=COLORS["accent"], selectcolor=COLORS["bg_dark"],
            activebackground=COLORS["bg_card"], activeforeground=COLORS["accent"], cursor="hand2", command=self._on_mode_change,
        )
        self._video_mode_rb.pack(anchor="w", padx=14, pady=(8, 3))

        self._audio_mode_rb = tk.Radiobutton(
            self._mode_card, text=t("format.audio_mode"), variable=self._output_mode, value="audio",
            font=FONTS["small_bold"], bg=COLORS["bg_card"], fg=COLORS["success"], selectcolor=COLORS["bg_dark"],
            activebackground=COLORS["bg_card"], activeforeground=COLORS["success"], cursor="hand2", command=self._on_mode_change,
        )
        self._audio_mode_rb.pack(anchor="w", padx=14, pady=(0, 3))

        self._both_mode_rb = tk.Radiobutton(
            self._mode_card, text=t("format.both_mode"), variable=self._output_mode, value="both",
            font=FONTS["small_bold"], bg=COLORS["bg_card"], fg=COLORS["warning"], selectcolor=COLORS["bg_dark"],
            activebackground=COLORS["bg_card"], activeforeground=COLORS["warning"], cursor="hand2", command=self._on_mode_change,
        )
        self._both_mode_rb.pack(anchor="w", padx=14, pady=(0, 8))

        self._fmt_container = tk.Frame(parent, bg=COLORS["bg_panel"])
        self._fmt_container.pack(fill="x", pady=(4, 0))

        # Video sub-panel
        self._video_panel = tk.Frame(self._fmt_container, bg=COLORS["bg_panel"])
        self._video_panel.pack(fill="x")

        self._video_fmt_lbl = tk.Label(
            self._video_panel, text=t("format.video_lbl"), font=FONTS["small_bold"],
            bg=COLORS["bg_panel"], fg=COLORS["text_secondary"],
        )
        self._video_fmt_lbl.pack(anchor="w", padx=16, pady=(8, 4))

        self._fmt_card = tk.Frame(
            self._video_panel, bg=COLORS["bg_card"], highlightbackground=COLORS["border"], highlightthickness=1
        )
        self._fmt_card.pack(fill="x", padx=16, pady=(0, 4))

        self._fmt_desc_lbls = {}
        self._fmt_items = []
        for idx, (fmt, info) in enumerate(OUTPUT_FORMATS.items()):
            item_frame = tk.Frame(self._fmt_card, bg=COLORS["bg_card"])
            item_frame.pack(fill="x", padx=12, pady=(6 if idx == 0 else 4, 6))
            rb = tk.Radiobutton(
                item_frame, text=fmt, variable=self._output_format, value=fmt, font=FONTS["body_bold"],
                bg=COLORS["bg_card"], fg=info["color"], selectcolor=COLORS["bg_panel"],
                activebackground=COLORS["bg_card"], activeforeground=info["color"], cursor="hand2",
                command=self._on_format_change,
            )
            rb.pack(anchor="w")
            desc_lbl = tk.Label(
                item_frame, text=t(f"format.{fmt.lower()}_desc"), font=FONTS["tiny"],
                bg=COLORS["bg_card"], fg=COLORS["text_secondary"], justify="left",
            )
            desc_lbl.pack(anchor="w", padx=(24, 0), pady=(1, 0))
            self._fmt_desc_lbls[fmt] = desc_lbl
            self._fmt_items.append({"fmt": fmt, "frame": item_frame, "rb": rb, "lbl": desc_lbl})

        # DAT sub-option
        self._dat_suboption_frame = tk.Frame(
            self._video_panel, bg=COLORS["bg_card"], highlightbackground=COLORS["border"], highlightthickness=1
        )
        self._dat_mode_lbl = tk.Label(
            self._dat_suboption_frame, text=t("format.dat_mode_lbl"), font=FONTS["small_bold"],
            bg=COLORS["bg_card"], fg=COLORS["text_secondary"],
        )
        self._dat_mode_lbl.pack(anchor="w", padx=12, pady=(8, 4))
        self._rb_row = tk.Frame(self._dat_suboption_frame, bg=COLORS["bg_card"])
        self._rb_row.pack(fill="x", padx=12, pady=(0, 8))
        self._dat_raw_rb = tk.Radiobutton(
            self._rb_row, text=t("format.dat_raw"), variable=self._dat_rename_mp4, value=False, font=FONTS["small"],
            bg=COLORS["bg_card"], fg=COLORS["text_primary"], selectcolor=COLORS["bg_panel"],
            activebackground=COLORS["bg_card"], cursor="hand2",
        )
        self._dat_raw_rb.pack(anchor="w")
        self._dat_mp4_rb = tk.Radiobutton(
            self._rb_row, text=t("format.dat_mp4"), variable=self._dat_rename_mp4, value=True, font=FONTS["small"],
            bg=COLORS["bg_card"], fg=COLORS["text_primary"], selectcolor=COLORS["bg_panel"],
            activebackground=COLORS["bg_card"], cursor="hand2",
        )
        self._dat_mp4_rb.pack(anchor="w", pady=(4, 0))

        # Resolution sub-panel
        self._res_suboption_frame = tk.Frame(
            self._video_panel, bg=COLORS["bg_card"], highlightbackground=COLORS["border"], highlightthickness=1
        )
        self._res_title_lbl = tk.Label(
            self._res_suboption_frame, text=t("format.res_title"), font=FONTS["small_bold"],
            bg=COLORS["bg_card"], fg=COLORS["text_secondary"],
        )
        self._res_title_lbl.pack(anchor="w", padx=12, pady=(8, 4))
        self._res_rb_row = tk.Frame(self._res_suboption_frame, bg=COLORS["bg_card"])
        self._res_rb_row.pack(fill="x", padx=12, pady=(0, 8))
        self._res_orig_rb = tk.Radiobutton(
            self._res_rb_row, text=t("format.res_orig"), variable=self._use_1080p, value=False, font=FONTS["small_bold"],
            bg=COLORS["bg_card"], fg=COLORS["text_primary"], selectcolor=COLORS["bg_panel"],
            activebackground=COLORS["bg_card"], cursor="hand2",
        )
        self._res_orig_rb.pack(anchor="w")
        self._res_1080p_rb = tk.Radiobutton(
            self._res_rb_row, text=t("format.res_1080p"), variable=self._use_1080p, value=True, font=FONTS["small_bold"],
            bg=COLORS["bg_card"], fg=COLORS["text_primary"], selectcolor=COLORS["bg_panel"],
            activebackground=COLORS["bg_card"], cursor="hand2",
        )
        self._res_1080p_rb.pack(anchor="w", pady=(4, 0))

        # DVD Audio Track panel
        self._audio_track_panel = tk.Frame(self._fmt_container, bg=COLORS["bg_panel"])
        self._audio_track_lbl = tk.Label(
            self._audio_track_panel, text=t("format.audio_track_lbl"), font=FONTS["small_bold"],
            bg=COLORS["bg_panel"], fg=COLORS["text_secondary"],
        )
        self._audio_track_lbl.pack(anchor="w", padx=16, pady=(8, 4))
        self._audio_track_card = tk.Frame(
            self._audio_track_panel, bg=COLORS["bg_card"], highlightbackground=COLORS["border"], highlightthickness=1
        )
        self._audio_track_card.pack(fill="x", padx=16, pady=(0, 4))

        self._audio_track_title_frame = tk.Frame(self._audio_track_card, bg=COLORS["bg_card"])
        self._audio_track_title_frame.pack(fill="x", padx=10, pady=(8, 4))
        self._target_title_lbl = tk.Label(
            self._audio_track_title_frame, text=t("format.target_title_lbl"), font=FONTS["tiny"],
            bg=COLORS["bg_card"], fg=COLORS["text_secondary"],
        )
        self._target_title_lbl.pack(anchor="w")
        self._target_title_cb = ttk.Combobox(
            self._audio_track_title_frame, textvariable=self._target_title_var, state="readonly",
            style="AudioTrack.TCombobox", font=FONTS["small"],
        )
        self._target_title_cb.pack(fill="x", pady=(2, 0))
        self._target_title_cb.bind("<<ComboboxSelected>>", self._on_audio_track_title_changed)

        self._audio_track_cb_frame = tk.Frame(self._audio_track_card, bg=COLORS["bg_card"])
        self._audio_track_cb_frame.pack(fill="x", padx=10, pady=(4, 6))
        self._audio_track_cb = ttk.Combobox(
            self._audio_track_cb_frame, textvariable=self._audio_track_var, state="readonly",
            style="AudioTrack.TCombobox", font=FONTS["small"],
        )
        self._audio_track_cb.pack(fill="x")
        self._audio_track_cb.bind("<<ComboboxSelected>>", self._on_audio_track_selected)

        self._audio_track_detail_lbl = tk.Label(
            self._audio_track_card, text="", font=FONTS["tiny"], bg=COLORS["bg_card"], fg=COLORS["text_secondary"],
            justify="left", wraplength=scale_val(280),
        )
        self._audio_track_detail_lbl.pack(anchor="w", padx=10, pady=(0, 8))

        # DVD Subtitle Track panel
        self._subtitle_panel = tk.Frame(self._fmt_container, bg=COLORS["bg_panel"])
        self._subtitle_lbl = tk.Label(
            self._subtitle_panel, text=t("format.subtitle_lbl"), font=FONTS["small_bold"],
            bg=COLORS["bg_panel"], fg=COLORS["text_secondary"],
        )
        self._subtitle_lbl.pack(anchor="w", padx=16, pady=(6, 4))
        self._subtitle_card = tk.Frame(
            self._subtitle_panel, bg=COLORS["bg_card"], highlightbackground=COLORS["border"], highlightthickness=1
        )
        self._subtitle_card.pack(fill="x", padx=16, pady=(0, 4))

        self._subtitle_mode_row = tk.Frame(self._subtitle_card, bg=COLORS["bg_card"])
        self._subtitle_mode_row.pack(fill="x", padx=10, pady=(8, 4))
        self._sub_none_rb = tk.Radiobutton(
            self._subtitle_mode_row, text=t("format.subtitle_none"), variable=self._subtitle_mode, value="none",
            font=FONTS["tiny"], bg=COLORS["bg_card"], fg=COLORS["text_primary"], selectcolor=COLORS["bg_panel"],
            activebackground=COLORS["bg_card"], cursor="hand2", command=self._on_subtitle_mode_changed,
        )
        self._sub_none_rb.pack(side="left", padx=(0, 6))
        self._sub_soft_rb = tk.Radiobutton(
            self._subtitle_mode_row, text=t("format.subtitle_soft"), variable=self._subtitle_mode, value="soft",
            font=FONTS["tiny"], bg=COLORS["bg_card"], fg=COLORS["text_primary"], selectcolor=COLORS["bg_panel"],
            activebackground=COLORS["bg_card"], cursor="hand2", command=self._on_subtitle_mode_changed,
        )
        self._sub_soft_rb.pack(side="left", padx=(0, 6))
        self._sub_burn_rb = tk.Radiobutton(
            self._subtitle_mode_row, text=t("format.subtitle_burn"), variable=self._subtitle_mode, value="burn",
            font=FONTS["tiny"], bg=COLORS["bg_card"], fg=COLORS["text_primary"], selectcolor=COLORS["bg_panel"],
            activebackground=COLORS["bg_card"], cursor="hand2", command=self._on_subtitle_mode_changed,
        )
        self._sub_burn_rb.pack(side="left")

        self._subtitle_cb_frame = tk.Frame(self._subtitle_card, bg=COLORS["bg_card"])
        self._subtitle_cb_frame.pack(fill="x", padx=10, pady=(2, 8))
        self._subtitle_cb = ttk.Combobox(
            self._subtitle_cb_frame, textvariable=self._subtitle_var, state="disabled",
            style="AudioTrack.TCombobox", font=FONTS["small"],
        )
        self._subtitle_cb.pack(fill="x")
        self._subtitle_cb.bind("<<ComboboxSelected>>", self._on_subtitle_selected)

        # Audio sub-panel
        self._audio_panel = tk.Frame(self._fmt_container, bg=COLORS["bg_panel"])
        self._audio_panel.pack(fill="x", pady=(6, 0))
        self._audio_fmt_lbl = tk.Label(
            self._audio_panel, text=t("format.audio_lbl"), font=FONTS["small_bold"],
            bg=COLORS["bg_panel"], fg=COLORS["text_secondary"],
        )
        self._audio_fmt_lbl.pack(anchor="w", padx=16, pady=(8, 4))
        self._audio_fmt_card = tk.Frame(
            self._audio_panel, bg=COLORS["bg_card"], highlightbackground=COLORS["border"], highlightthickness=1
        )
        self._audio_fmt_card.pack(fill="x", padx=16, pady=(0, 4))

        self._audio_desc_lbls = {}
        self._audio_items = []
        for idx, (afmt, ainfo) in enumerate(AUDIO_FORMATS.items()):
            aitem_frame = tk.Frame(self._audio_fmt_card, bg=COLORS["bg_card"])
            aitem_frame.pack(fill="x", padx=12, pady=(6 if idx == 0 else 4, 6))
            arb = tk.Radiobutton(
                aitem_frame, text=afmt, variable=self._audio_format, value=afmt, font=FONTS["body_bold"],
                bg=COLORS["bg_card"], fg=ainfo["color"], selectcolor=COLORS["bg_panel"],
                activebackground=COLORS["bg_card"], activeforeground=ainfo["color"], cursor="hand2",
                command=self._on_audio_format_change,
            )
            arb.pack(anchor="w")
            adesc_lbl = tk.Label(
                aitem_frame, text=t(f"format.{afmt.lower()}_desc"), font=FONTS["tiny"],
                bg=COLORS["bg_card"], fg=COLORS["text_secondary"], justify="left",
            )
            adesc_lbl.pack(anchor="w", padx=(24, 0), pady=(1, 0))
            self._audio_desc_lbls[afmt] = adesc_lbl
            self._audio_items.append({"fmt": afmt, "frame": aitem_frame, "rb": arb, "lbl": adesc_lbl})

        self._right_sep = tk.Frame(parent, bg=COLORS["border"], height=1)
        self._right_sep.pack(fill="x", padx=16, pady=12)

        # Output folder section
        self._output_section_lbl = self._section_label(parent, t("output.title"))

        self._out_action_row = tk.Frame(parent, bg=COLORS["bg_panel"])
        self._out_action_row.pack(fill="x", padx=16, pady=(8, 0))
        self._choose_folder_btn = FlatButton(
            self._out_action_row, text=t("output.choose"), icon="💾", style="ghost",
            font=FONTS["small_bold"], padx=scale_val(10), pady=scale_val(8), command=self._choose_output,
        )
        self._choose_folder_btn.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self._open_out_btn = FlatButton(
            self._out_action_row, text="", icon="📂", style="ghost",
            font=FONTS["small_bold"], padx=scale_val(10), pady=scale_val(8), command=self._open_output_folder,
        )
        self._open_out_btn.pack(side="right")
        Tooltip(self._open_out_btn, lambda: t("output.open_folder"))

        self._out_lbl = tk.Label(
            parent, textvariable=self._output_folder, font=FONTS["mono"], bg=COLORS["bg_panel"],
            fg=COLORS["text_muted"], wraplength=scale_val(316), justify="left",
        )
        self._out_lbl.pack(fill="x", padx=16, pady=(6, 4))

        self._dvd_title_folder_chk = tk.Checkbutton(
            parent, text=t("output.dvd_title_folder"), variable=self._dvd_title_folder_var, font=FONTS["small"],
            bg=COLORS["bg_panel"], fg=COLORS["text_primary"], selectcolor=COLORS["bg_dark"],
            activebackground=COLORS["bg_panel"], cursor="hand2", relief="flat", bd=0,
        )
        self._auto_open_chk = tk.Checkbutton(
            parent, text=t("output.auto_open"), variable=self._auto_open_folder, font=FONTS["small"],
            bg=COLORS["bg_panel"], fg=COLORS["text_primary"], selectcolor=COLORS["bg_dark"],
            activebackground=COLORS["bg_panel"], cursor="hand2", relief="flat", bd=0,
        )
        self._auto_open_chk.pack(anchor="w", padx=16, pady=(4, 12))
        self._dvd_timeline_chk = tk.Checkbutton(
            parent, text=t("output.dvd_timeline"), variable=self._dvd_timeline_var, font=FONTS["small"],
            bg=COLORS["bg_panel"], fg=COLORS["text_primary"], selectcolor=COLORS["bg_dark"],
            activebackground=COLORS["bg_panel"], cursor="hand2", relief="flat", bd=0,
        )

        self._update_format_greyout()

    def _build_content(self, parent):
        self._content_title_bar = tk.Frame(parent, bg=COLORS["bg_dark"], height=scale_val(56))
        self._content_title_bar.pack(fill="x")
        self._content_title_bar.pack_propagate(False)
        title_bar = self._content_title_bar

        self._content_title = tk.Label(
            title_bar, text=t("content.title"), font=FONTS["heading"], bg=COLORS["bg_dark"], fg=COLORS["text_primary"]
        )
        self._content_title.pack(side="left", padx=(20, 12), pady=12)

        self._video_count_badge = tk.Label(
            title_bar, text=t("content.badge_empty"), font=FONTS["badge"], bg=COLORS["accent_dim"],
            fg=COLORS.get("badge_fg", COLORS["text_primary"]), padx=10, pady=4,
        )
        self._video_count_badge.pack(side="left", pady=14)

        # Search / filter box on right of content title bar
        self._search_box = tk.Frame(
            title_bar, bg=COLORS.get("bg_input", COLORS["bg_card"]),
            highlightbackground=COLORS["border"], highlightthickness=1,
        )
        self._search_box.pack(side="right", padx=16, pady=12)
        tk.Label(
            self._search_box, text="🔍", font=FONTS["small"],
            bg=COLORS.get("bg_input", COLORS["bg_card"]), fg=COLORS["text_muted"],
        ).pack(side="left", padx=(8, 4))
        self._search_entry = tk.Entry(
            self._search_box, textvariable=self._search_var, font=FONTS["small"], width=22,
            bg=COLORS.get("bg_input", COLORS["bg_card"]), fg=COLORS["text_primary"],
            insertbackground=COLORS["accent"], relief="flat", bd=4,
        )
        self._search_entry.pack(side="left")
        self._search_clear_btn = tk.Button(
            self._search_box, text="✕", font=FONTS["tiny"],
            bg=COLORS.get("bg_input", COLORS["bg_card"]), fg=COLORS["text_muted"],
            relief="flat", bd=0, padx=6, cursor="hand2", command=lambda: self._search_var.set(""),
        )
        self._search_clear_btn.pack(side="left")
        Tooltip(self._search_entry, lambda: t("content.search_placeholder"))

        # Scrollable list with AutoHideScrollbar
        self._list_container = tk.Frame(parent, bg=COLORS["bg_dark"])
        self._list_container.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self._list_container.grid_rowconfigure(0, weight=1)
        self._list_container.grid_columnconfigure(0, weight=1)

        self._canvas = tk.Canvas(
            self._list_container, bg=COLORS["bg_dark"], highlightthickness=0, yscrollincrement=scale_val(18)
        )
        self._vsb = AutoHideScrollbar(self._list_container, orient="vertical", command=self._canvas.yview)
        self._canvas.configure(yscrollcommand=self._vsb.set)
        self._canvas.grid(row=0, column=0, sticky="nsew")
        self._vsb.grid(row=0, column=1, sticky="ns")

        self._list_frame = tk.Frame(self._canvas, bg=COLORS["bg_dark"])
        self._canvas_window = self._canvas.create_window((0, 0), window=self._list_frame, anchor="nw")
        self._list_frame.bind("<Configure>", self._on_list_configure)
        self._canvas.bind("<Configure>", self._on_canvas_configure)
        self._canvas._can_scroll = True

        # Empty state
        self._empty_frame = tk.Frame(self._list_frame, bg=COLORS["bg_dark"])
        self._empty_frame.pack(fill="both", expand=True, pady=100)
        self._empty_icon_lbl = tk.Label(self._empty_frame, text="💿", font=FONTS["emoji_64"], bg=COLORS["bg_dark"])
        self._empty_icon_lbl.pack()
        self._empty_title_lbl = tk.Label(
            self._empty_frame, text=t("content.empty_title"), font=FONTS["heading"], bg=COLORS["bg_dark"],
            fg=COLORS["text_secondary"], justify="center",
        )
        self._empty_title_lbl.pack(pady=(12, 0))
        self._empty_sub_lbl = tk.Label(
            self._empty_frame, text=t("content.empty_sub"), font=FONTS["body"], bg=COLORS["bg_dark"],
            fg=COLORS["text_muted"], justify="center",
        )
        self._empty_sub_lbl.pack(pady=(6, 0))

        # Scan progress bar (hidden when idle)
        self._scan_progress_frame = tk.Frame(parent, bg=COLORS["bg_dark"])
        self._scan_progress_lbl = tk.Label(
            self._scan_progress_frame, text="", font=FONTS["body"], bg=COLORS["bg_dark"], fg=COLORS["text_secondary"]
        )
        self._scan_progress_lbl.pack(side="left", padx=(8, 0))
        self._scan_progress_pct = tk.Label(
            self._scan_progress_frame, text="", font=FONTS["body"], bg=COLORS["bg_dark"], fg=COLORS["cyan"]
        )
        self._scan_progress_pct.pack(side="right", padx=(0, 8))
        self._scan_progress_var = tk.DoubleVar(value=0)
        self._scan_progress_bar = ttk.Progressbar(
            parent, variable=self._scan_progress_var, style="Scan.Horizontal.TProgressbar"
        )

        # Rip progress bar & metadata row (hidden when idle)
        self._progress_frame = tk.Frame(parent, bg=COLORS["bg_dark"])
        self._progress_lbl = tk.Label(
            self._progress_frame, text="", font=FONTS["body"], bg=COLORS["bg_dark"], fg=COLORS["text_secondary"]
        )
        self._progress_lbl.pack(side="left", padx=(8, 8))
        self._progress_pct = tk.Label(
            self._progress_frame, text="", font=FONTS["body_bold"], bg=COLORS["bg_dark"], fg=COLORS["accent"]
        )
        self._progress_pct.pack(side="right", padx=(8, 8))
        self._progress_meta_lbl = tk.Label(
            self._progress_frame, text="", font=FONTS["mono"], bg=COLORS["bg_dark"], fg=COLORS["text_muted"]
        )
        self._progress_meta_lbl.pack(side="right", padx=(0, 12))
        self._progress_var = tk.DoubleVar(value=0)
        self._progress_bar = ttk.Progressbar(
            parent, variable=self._progress_var, style="Custom.Horizontal.TProgressbar"
        )

    def _section_label(self, parent, text):
        lbl = tk.Label(
            parent, text=text, font=FONTS["badge"], bg=COLORS["bg_panel"], fg=COLORS["accent"], padx=16, anchor="w"
        )
        lbl.pack(fill="x", pady=(16, 0))
        return lbl

    def _apply_ttk_styles(self):
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure(
            "Custom.Horizontal.TProgressbar",
            troughcolor=COLORS["progress_bg"], background=COLORS["accent"],
            lightcolor=COLORS["accent"], darkcolor=COLORS["accent"], bordercolor=COLORS["bg_dark"], thickness=8,
        )
        style.configure(
            "Scan.Horizontal.TProgressbar",
            troughcolor=COLORS["progress_bg"], background=COLORS["cyan"],
            lightcolor=COLORS["cyan"], darkcolor=COLORS["cyan"], bordercolor=COLORS["bg_dark"], thickness=8,
        )
        style.configure(
            "TScrollbar",
            troughcolor=COLORS["bg_dark"], background=COLORS["bg_card"],
            bordercolor=COLORS["bg_dark"], arrowcolor=COLORS["text_muted"],
        )
        style.configure(
            "AudioTrack.TCombobox",
            fieldbackground=COLORS["bg_card"], background=COLORS["bg_card"],
            foreground=COLORS["text_primary"], darkcolor=COLORS["border"], lightcolor=COLORS["border"],
            bordercolor=COLORS["border"], arrowcolor=COLORS["accent"], padding=scale_val(4),
        )
        style.map(
            "AudioTrack.TCombobox",
            fieldbackground=[("readonly", COLORS["bg_card"]), ("disabled", COLORS["bg_dark"])],
            foreground=[("readonly", COLORS["text_primary"]), ("disabled", COLORS["text_muted"])],
            selectbackground=[("readonly", COLORS["accent_dim"])],
            selectforeground=[("readonly", COLORS["accent"])],
        )
        try:
            self.option_add("*TCombobox*Listbox.background", COLORS["bg_card"])
            self.option_add("*TCombobox*Listbox.foreground", COLORS["text_primary"])
            self.option_add("*TCombobox*Listbox.selectBackground", COLORS["accent_dim"])
            self.option_add("*TCombobox*Listbox.selectForeground", COLORS["accent"])
            self.option_add("*TCombobox*Listbox.font", FONTS["small"])
        except Exception:
            pass

    # ── Drive Polling (Single Off-Main-Thread Loop) ──
    def _start_drive_poll(self):
        self._poll_in_flight = False
        self._poll_stop_event.clear()

        def _poll_loop():
            # Initial immediate check, then every 3s cleanly until stopped
            first = True
            while not self._poll_stop_event.is_set():
                if not first:
                    if self._poll_stop_event.wait(3.0):
                        break
                first = False

                if (
                    self._poll_in_flight
                    or self._ripping
                    or self._scanning
                    or self._pause_drive_poll
                ):
                    continue

                self._poll_in_flight = True
                try:
                    drives: List[str] = []
                    vcd_drives = []
                    dvd_drives = []
                    non_vcd_drives = []
                    vol_labels: Dict[str, str] = {}

                    drive_lock = dvd_diagnostics.get_drive_io_lock()
                    if drive_lock.acquire(timeout=1.0):
                        try:
                            if not self._pause_drive_poll:
                                drives = get_cd_drives() or []
                                for d in drives:
                                    if self._pause_drive_poll:
                                        break
                                    chk = disc_detector.detect_disc(d)
                                    if chk.is_dvd:
                                        dvd_drives.append((d, chk))
                                        vol_labels[d] = get_volume_label(d)
                                    elif chk.is_vcd:
                                        vcd_drives.append((d, chk))
                                        vol_labels[d] = get_volume_label(d)
                                    elif chk.disc_type not in ("No Disc", "Empty Disc", "Empty Drive", "Unreadable Disc"):
                                        non_vcd_drives.append((d, chk))
                        finally:
                            drive_lock.release()

                    theme_changed = False
                    current_effective = None
                    if i18n.theme == "system" and not self._ripping:
                        current_effective = i18n.get_effective_theme()
                        expected_bg = THEME_LIGHT["bg_dark"] if current_effective == "light" else THEME_DARK["bg_dark"]
                        if COLORS["bg_dark"] != expected_bg:
                            theme_changed = True

                    folder_missing = False
                    if self._get_source_kind() == "folder":
                        cur_folder = self._vcd_path.get().strip()
                        if cur_folder and not os.path.isdir(cur_folder):
                            folder_missing = True

                    if not self._poll_stop_event.is_set():
                        self.after(
                            0,
                            lambda dr=drives, vd=vcd_drives, dd=dvd_drives, nd=non_vcd_drives, tc=theme_changed, ce=current_effective, vl=vol_labels, fm=folder_missing: (
                                self._clear_disc_info() if fm else None,
                                self._apply_poll_results(dr, vd, dd, nd, tc, ce, drive_vol_labels=vl),
                            ),
                        )
                except Exception:
                    pass
                finally:
                    self._poll_in_flight = False

        threading.Thread(target=_poll_loop, name="DrivePollThread", daemon=True).start()

    def _poll_drives(self):
        """Legacy helper preserved for compatibility."""
        pass

    def _apply_poll_results(self, drives, vcd_drives, dvd_drives, non_vcd_drives, theme_changed, current_effective, drive_vol_labels=None):
        if self._ripping or self._scanning or self._pause_drive_poll:
            return

        active_iso = getattr(self, "_active_iso_info", None)
        if active_iso is not None:
            iso_root_upper = active_iso.mount_root.upper()
            still_present = (
                any(d.upper() == iso_root_upper for d, _ in dvd_drives)
                or any(d.upper() == iso_root_upper for d, _ in vcd_drives)
                or self._iso_manager.is_mount_active(active_iso)
            )
            if not still_present:
                self._clear_disc_info()
            if theme_changed and current_effective:
                apply_theme_palette(current_effective)
                self._on_theme_changed()
            return

        if self._get_source_kind() == "folder":
            cur_folder = self._vcd_path.get().strip()
            if cur_folder and not os.path.isdir(cur_folder):
                self._clear_disc_info()
            if theme_changed and current_effective:
                apply_theme_palette(current_effective)
                self._on_theme_changed()
            return

        def _get_label(drv: str) -> str:
            if drive_vol_labels is not None and drv in drive_vol_labels:
                return drive_vol_labels[drv]
            return get_volume_label(drv)

        if dvd_drives:
            drive, _ = dvd_drives[0]
            self._last_non_vcd_drive = None
            vol_name = _get_label(drive)
            prev_vol = getattr(self, "_last_disc_vol_name", None)
            if self._vcd_path.get() != drive or self._source_type != "DVD" or (vol_name and vol_name != prev_vol):
                self._source_type = "DVD"
                self._last_disc_vol_name = vol_name
                self._vcd_path.set(drive)
                self._batch_base_name = vol_name if vol_name else "Title"
                self._detected_drive_lbl.configure(text=t("drive.drive_label").format(drive=drive[0]))
                self._detect_label.configure(text=t("drive.detect_dvd"), fg=COLORS["success"])
                self._drive_lbl.configure(text=t("header.dvd_on").format(drive=drive[0]), fg=COLORS["success"])
                self._update_format_visibility_for_source()
                log_text = f"{drive} [{vol_name}]" if vol_name else drive
                self._log.log(t("log.dvd_auto").format(drive=log_text), "success")
                self.after(500, self._scan_disc)
        elif vcd_drives:
            drive, _ = vcd_drives[0]
            self._last_non_vcd_drive = None
            vol_name = _get_label(drive)
            prev_vol = getattr(self, "_last_disc_vol_name", None)
            if self._vcd_path.get() != drive or self._source_type != "VCD" or (vol_name and vol_name != prev_vol):
                self._source_type = "VCD"
                self._last_disc_vol_name = vol_name
                self._vcd_path.set(drive)
                self._batch_base_name = vol_name if vol_name else "Track"
                self._detected_drive_lbl.configure(text=t("drive.drive_label").format(drive=drive[0]))
                self._detect_label.configure(text=t("drive.detect_vcd"), fg=COLORS["success"])
                self._drive_lbl.configure(text=t("header.vcd_on").format(drive=drive[0]), fg=COLORS["success"])
                self._update_format_visibility_for_source()
                log_text = f"{drive} [{vol_name}]" if vol_name else drive
                self._log.log(t("log.vcd_auto").format(drive=log_text), "success")
                self.after(500, self._scan_disc)
        elif non_vcd_drives:
            drive, check = non_vcd_drives[0]
            self._source_type = "NONE"
            self._last_disc_vol_name = None
            self._update_format_visibility_for_source()
            self._drive_lbl.configure(text=f"💿  {drive[0]}: ({check.disc_type})", fg=COLORS["warning"])
            self._detected_drive_lbl.configure(text=t("drive.drive_label").format(drive=drive[0]))
            self._detect_label.configure(text=f"{check.disc_type}", fg=COLORS["warning"])
            if self._last_non_vcd_drive != drive:
                self._last_non_vcd_drive = drive
                self._vcd_path.set(drive)
                self._log.log(t("log.unsupported_blocked").format(drive=drive, type=check.disc_type), "warning")
                self._show_unsupported_disc_dialog(drive, check.disc_type)
        else:
            self._last_non_vcd_drive = None
            self._last_disc_vol_name = None
            if drives:
                self._drive_lbl.configure(text=t("header.drive_no_disc").format(drive=drives[0][0]), fg=COLORS["warning"])
            else:
                self._drive_lbl.configure(text=t("header.no_disc"), fg=COLORS["text_muted"])
            current_p = self._vcd_path.get()
            if current_p and any(current_p.upper().startswith(d[0].upper()) for d in drives):
                if not self._ripping:
                    self._clear_disc_info()

        if theme_changed and current_effective:
            apply_theme_palette(current_effective)
            self._on_theme_changed()

    # ── Source Format / Audio / Subtitle Selectors ──
    def _update_format_visibility_for_source(self):
        if not hasattr(self, "_fmt_items") or not self._fmt_items:
            return
        is_dvd = (self._source_type == "DVD") or any(v.get("disc_type") == "DVD" for v in self._videos)

        if hasattr(self, "_res_1080p_rb"):
            self._res_1080p_rb.configure(text=t("format.res_1080p_dvd") if is_dvd else t("format.res_1080p"))

        if self._source_type == "DVD":
            for item in self._fmt_items:
                if item.get("fmt") == "DAT":
                    item["frame"].pack_forget()
            if self._output_format.get() == "DAT":
                self._output_format.set("MP4")
            if hasattr(self, "_dat_suboption_frame"):
                self._dat_suboption_frame.pack_forget()
            if hasattr(self, "_res_suboption_frame"):
                if self._output_format.get() in ("MP4", "MOV"):
                    self._res_suboption_frame.pack(fill="x", padx=16, pady=(6, 0))
                else:
                    self._res_suboption_frame.pack_forget()
            if hasattr(self, "_scan_btn"):
                self._scan_btn.set_text(t("source.scan_dvd"), icon="🔍")
        else:
            for item in self._fmt_items:
                item["frame"].pack_forget()
            for idx, item in enumerate(self._fmt_items):
                item["frame"].pack(fill="x", padx=12, pady=(6 if idx == 0 else 4, 6))
            if hasattr(self, "_dat_suboption_frame"):
                if self._output_format.get() == "DAT":
                    self._dat_suboption_frame.pack(fill="x", padx=16, pady=(6, 0))
                else:
                    self._dat_suboption_frame.pack_forget()
            if hasattr(self, "_res_suboption_frame"):
                if self._output_format.get() in ("MP4", "MOV"):
                    self._res_suboption_frame.pack(fill="x", padx=16, pady=(6, 0))
                else:
                    self._res_suboption_frame.pack_forget()
            if hasattr(self, "_scan_btn"):
                self._scan_btn.set_text(t("source.scan_vcd") if self._source_type == "VCD" else t("source.scan"), icon="🔍")

        if hasattr(self, "_audio_track_panel") and self._audio_track_panel.winfo_exists() and hasattr(self, "_audio_panel"):
            if is_dvd:
                self._audio_track_panel.pack(before=self._audio_panel, fill="x", pady=(6, 0))
                self._update_audio_track_selector()
                self._update_subtitle_selector()
            else:
                self._audio_track_panel.pack_forget()
                if hasattr(self, "_subtitle_panel"):
                    self._subtitle_panel.pack_forget()

        if hasattr(self, "_dvd_title_folder_chk") and hasattr(self, "_auto_open_chk"):
            if is_dvd:
                self._dvd_title_folder_chk.pack(before=self._auto_open_chk, anchor="w", padx=16, pady=(4, 2))
                self._auto_open_chk.pack_configure(pady=(2, 2))
                if hasattr(self, "_dvd_timeline_chk"):
                    self._dvd_timeline_chk.pack(after=self._auto_open_chk, anchor="w", padx=16, pady=(2, 12))
            else:
                self._dvd_title_folder_chk.pack_forget()
                if hasattr(self, "_dvd_timeline_chk"):
                    self._dvd_timeline_chk.pack_forget()
                self._auto_open_chk.pack_configure(pady=(4, 12))

    def _update_audio_track_selector(self):
        if not hasattr(self, "_audio_track_cb"):
            return
        is_dvd = (self._source_type == "DVD") or any(v.get("disc_type") == "DVD" for v in self._videos)
        if not is_dvd or not self._videos:
            self._audio_track_cb.configure(state="disabled", values=[])
            self._audio_track_var.set("")
            if hasattr(self, "_audio_track_detail_lbl"):
                self._audio_track_detail_lbl.configure(text="")
            return

        if self._active_dvd_title_idx >= len(self._videos):
            self._active_dvd_title_idx = 0

        title_names = [v.get("filename") or f"Title {v.get('title_number', idx + 1):02d}" for idx, v in enumerate(self._videos)]
        self._target_title_cb.configure(values=title_names)
        if 0 <= self._active_dvd_title_idx < len(title_names):
            self._target_title_var.set(title_names[self._active_dvd_title_idx])

        if len(self._videos) <= 1:
            self._audio_track_title_frame.pack_forget()
        else:
            self._audio_track_title_frame.pack(fill="x", padx=10, pady=(8, 4), before=self._audio_track_cb_frame)

        active_title = self._videos[self._active_dvd_title_idx]
        title_num = active_title.get("title_number", self._active_dvd_title_idx + 1)
        raw_tracks = active_title.get("audio_tracks", [])
        if not raw_tracks and active_title.get("audio_streams"):
            raw_tracks = []
            for a_i, a_st in enumerate(active_title["audio_streams"]):
                trk = dvd_engine.normalize_audio_track(
                    title_number=title_num, track_number=a_i + 1, stream_index=a_i,
                    raw_codec=a_st.get("format", "AC3"), raw_channels=a_st.get("channels", "2.0"),
                    raw_lang=a_st.get("lang", "und"), raw_lang_name=a_st.get("lang_name"),
                    hb_track_index=a_i + 1, ffmpeg_stream_index=a_i,
                )
                raw_tracks.append(trk.to_dict())
            active_title["audio_tracks"] = raw_tracks

        if not raw_tracks:
            no_trk_text = t("format.no_audio_tracks")
            self._audio_track_cb.configure(values=[no_trk_text], state="disabled")
            self._audio_track_var.set(no_trk_text)
            self._audio_track_detail_lbl.configure(text=no_trk_text, fg=COLORS["text_muted"])
            return

        track_labels = []
        track_map = {}
        for t_item in raw_tracks:
            t_dict = t_item.to_dict() if isinstance(t_item, dvd_engine.DVDAudioTrack) else t_item
            label = t_dict.get("display_label")
            if not label:
                trk_obj = dvd_engine.normalize_audio_track(
                    title_number=t_dict.get("title_number", title_num), track_number=t_dict.get("track_number", 1),
                    stream_index=t_dict.get("stream_index", 0), raw_codec=t_dict.get("codec") or t_dict.get("format", "AC-3"),
                    raw_channels=t_dict.get("channels", "Stereo"), raw_lang=t_dict.get("lang") or t_dict.get("lang_code", "und"),
                    raw_lang_name=t_dict.get("lang_name"), hb_track_index=t_dict.get("hb_track_index", 1),
                    ffmpeg_stream_index=t_dict.get("ffmpeg_stream_index", 0),
                )
                label = trk_obj.display_label()
                t_dict["display_label"] = label
            track_labels.append(label)
            track_map[label] = t_dict

        self._audio_track_cb.configure(values=track_labels, state="readonly")
        selected_id = self._dvd_selected_audio_tracks.get(title_num)
        selected_label = next((lbl for lbl, d in track_map.items() if selected_id and d.get("track_id") == selected_id), None)
        if not selected_label:
            selected_label = track_labels[0]
            self._dvd_selected_audio_tracks[title_num] = track_map[selected_label].get("track_id", f"T{title_num:02d}_A01")

        self._audio_track_var.set(selected_label)
        self._render_audio_track_details(track_map[selected_label])

    def _render_audio_track_details(self, trk_dict: dict):
        if not hasattr(self, "_audio_track_detail_lbl"):
            return
        details = []
        c = trk_dict.get("codec") or trk_dict.get("format")
        if c:
            details.append(f"Codec: {c}")
        ch = trk_dict.get("channels")
        if ch:
            details.append(f"Channels: {ch}")
        sr = trk_dict.get("sample_rate")
        if sr:
            details.append(f"{sr} Hz")
        br = trk_dict.get("bitrate")
        if br and br > 0:
            details.append(f"{round(br / 1000)} kbps")
        self._audio_track_detail_lbl.configure(
            text=" | ".join(details), fg=COLORS["text_secondary"]
        )

    def _on_audio_track_selected(self, _event=None):
        if not self._videos or self._active_dvd_title_idx >= len(self._videos):
            return
        active_title = self._videos[self._active_dvd_title_idx]
        title_num = active_title.get("title_number", self._active_dvd_title_idx + 1)
        chosen_label = self._audio_track_var.get()
        for t_item in active_title.get("audio_tracks", []):
            t_dict = t_item.to_dict() if isinstance(t_item, dvd_engine.DVDAudioTrack) else t_item
            if t_dict.get("display_label") == chosen_label:
                self._dvd_selected_audio_tracks[title_num] = t_dict.get("track_id", f"T{title_num:02d}_A01")
                self._render_audio_track_details(t_dict)
                self._log.log(f"Selected Audio Track for Title {title_num:02d}: {chosen_label}", "info")
                break

    def _on_audio_track_title_changed(self, _event=None):
        chosen_title_name = self._target_title_var.get()
        for idx, v in enumerate(self._videos):
            t_num = v.get("title_number", idx + 1)
            t_name = v.get("filename") or f"Title {t_num:02d}"
            if t_name == chosen_title_name:
                self._active_dvd_title_idx = idx
                self._update_audio_track_selector()
                self._update_subtitle_selector()
                break

    def _update_subtitle_selector(self):
        if not hasattr(self, "_subtitle_panel") or not hasattr(self, "_subtitle_cb"):
            return
        is_dvd = (self._source_type == "DVD") or any(v.get("disc_type") == "DVD" for v in self._videos)
        if not is_dvd or not self._videos or self._active_dvd_title_idx >= len(self._videos):
            self._subtitle_panel.pack_forget()
            return

        active_title = self._videos[self._active_dvd_title_idx]
        subs = active_title.get("subtitle_tracks", [])
        if not subs:
            self._subtitle_panel.pack_forget()
            return

        if hasattr(self, "_audio_panel") and self._audio_panel.winfo_exists():
            self._subtitle_panel.pack(before=self._audio_panel, fill="x", pady=(4, 0))

        labels = []
        sub_map = {}
        for idx, st in enumerate(subs, 1):
            st_d = st.to_dict() if hasattr(st, "to_dict") else dict(st)
            lbl = st_d.get("display_label") or f"Track {st_d.get('track_number', idx)}: {st_d.get('lang_name') or st_d.get('lang') or 'Unknown'} ({st_d.get('format', 'Sub')})"
            labels.append(lbl)
            sub_map[lbl] = st_d

        t_num = active_title.get("title_number", self._active_dvd_title_idx + 1)
        cur_sub = self._dvd_selected_subtitles.get(t_num)
        mode = self._subtitle_mode.get() if self._output_mode.get() in ("video", "both") else "none"
        self._subtitle_cb.configure(values=labels, state="readonly" if mode != "none" else "disabled")
        sel_lbl = None
        if cur_sub:
            sel_id = cur_sub.get("track_number")
            sel_lbl = next((l for l, d in sub_map.items() if d.get("track_number") == sel_id), None)
        if not sel_lbl and labels:
            sel_lbl = labels[0]
            if cur_sub is None and mode != "none":
                self._dvd_selected_subtitles[t_num] = sub_map[sel_lbl]
        self._subtitle_var.set(sel_lbl or "")

    def _on_subtitle_mode_changed(self):
        self._update_subtitle_selector()
        self._on_subtitle_selected()

    def _on_subtitle_selected(self, _event=None):
        if not self._videos or self._active_dvd_title_idx >= len(self._videos):
            return
        active_title = self._videos[self._active_dvd_title_idx]
        t_num = active_title.get("title_number", self._active_dvd_title_idx + 1)
        if self._subtitle_mode.get() == "none":
            self._dvd_selected_subtitles[t_num] = None
            return
        chosen = self._subtitle_var.get()
        for idx, st in enumerate(active_title.get("subtitle_tracks", []), 1):
            st_d = st.to_dict() if hasattr(st, "to_dict") else dict(st)
            lbl = st_d.get("display_label") or f"Track {st_d.get('track_number', idx)}: {st_d.get('lang_name') or st_d.get('lang') or 'Unknown'} ({st_d.get('format', 'Sub')})"
            if lbl == chosen:
                self._dvd_selected_subtitles[t_num] = st_d
                break

    # ── Diagnostics & Health Check ──
    def _check_stale_dvd_scan_session(self):
        self._stale_check_job = None
        try:
            if not self.winfo_exists():
                return
            stale = dvd_diagnostics.check_stale_session()
            if not stale:
                return
            stage = stale.get("stage", "UNKNOWN")
            detail = stale.get("stage_details", "")
            target = stale.get("drive_path", "unknown")
            session_id = stale.get("session_id", "unknown")
            self._log.log(
                f"[Diagnostic Notice] Interrupted DVD scan session detected: {session_id} on '{target}' at stage '{stage}' ({detail})",
                "warning",
            )
            prompt_msg = (
                f"{t('diagnostics.stale_detected_body')}\n\n"
                f"• Target: {target}\n• Interrupted Stage: {stage}\n• Detail: {detail}\n\n"
                f"{t('diagnostics.stale_export_prompt')}"
            )
            dvd_diagnostics.acknowledge_stale_session()
            if messagebox.askyesno(t("diagnostics.stale_detected_title"), prompt_msg, icon="warning", parent=self):
                self._export_diagnostics(session_id=session_id)
        except Exception:
            pass

    def _export_diagnostics(self, session_id=None):
        try:
            ts_str = datetime.now().strftime("%Y%m%d_%H%M%S")
            dest = filedialog.asksaveasfilename(
                title=t("diagnostics.save_dialog_title"),
                initialfile=f"Disc_Ripper_Pro_Diagnostics_{ts_str}.zip",
                defaultextension=".zip",
                filetypes=[("ZIP archive", "*.zip"), ("All Files", "*.*")],
                parent=self,
            )
            if not dest:
                return
            zip_result = dvd_diagnostics.export_diagnostic_package(
                output_zip_path=dest, session_id=session_id,
                hb_path=self._handbrake, ffmpeg_path=self._ffmpeg, ffprobe_path=self._ffprobe,
            )
            self._log.log(f"Diagnostic package exported: {zip_result}", "success")
            messagebox.showinfo(t("diagnostics.export_success_title"), t("diagnostics.export_success_msg").format(path=zip_result), parent=self)
            try:
                subprocess.Popen(f'explorer /select,"{os.path.abspath(zip_result)}"', **get_subprocess_kwargs())
            except Exception:
                pass
        except Exception as ex:
            self._log.log(f"Export diagnostic failed: {ex}", "error")
            messagebox.showerror(t("diagnostics.export_fail_title"), str(ex), parent=self)

    def _run_diagnostic_dvd_scan(self):
        path = self._vcd_path.get().strip()
        if not path:
            folder = filedialog.askdirectory(title="Select DVD Folder or Drive for Diagnostic Scan", parent=self)
            if not folder:
                return
            self._vcd_path.set(folder)
            path = folder
        self._log.log(t("diagnostics.diag_scan_started").format(path=path, mode=getattr(i18n, "dvd_scanner", "auto")), "accent")
        self._scan_dvd(path)

    def _open_health_check(self, initial_mode=None, parent_dlg=None):
        if self._ripping or self._scanning or getattr(self, "_health_checking", False):
            return
        path = self._vcd_path.get().strip()
        if not path:
            folder = filedialog.askdirectory(parent=parent_dlg or self, title=t("diagnostics.select_disc_folder"))
            if not folder:
                return
            self._vcd_path.set(folder)
            path = folder
        if initial_mode in ("quick", "thorough"):
            self._start_health_check(mode=initial_mode, source_path=path, parent_dlg=parent_dlg)
        else:
            DiscHealthModeDialog(
                parent=parent_dlg or self,
                source_path=path,
                on_start=lambda m: self._start_health_check(mode=m, source_path=path, parent_dlg=parent_dlg),
            )

    def _start_health_check(self, mode="quick", source_path=None, parent_dlg=None):
        if getattr(self, "_health_checking", False):
            return
        source_path = source_path or self._vcd_path.get().strip()
        if not source_path:
            messagebox.showwarning(t("diagnostics.health_check"), t("diagnostics.no_disc_selected"), parent=parent_dlg or self)
            return

        self._health_checking = True
        cancel_event = threading.Event()
        if getattr(self, "_about_dialog", None) and self._about_dialog.winfo_exists():
            if hasattr(self._about_dialog, "btn_health_check"):
                self._about_dialog.btn_health_check.configure(
                    state="disabled", text=f"⏳  {t('diagnostics.running_check')}", fg=COLORS["text_muted"], cursor="",
                )

        mode_lbl = t("diagnostics.mode_quick") if mode == "quick" else t("diagnostics.mode_thorough")
        progress_dlg = DiscHealthProgressDialog(parent=parent_dlg or self, mode_label=mode_lbl, on_cancel=cancel_event.set)

        def worker():
            report = dvd_diagnostics.run_disc_health_check(
                source_path=source_path, mode=mode, hb_path=self._handbrake,
                ffmpeg_path=self._ffmpeg, ffprobe_path=self._ffprobe,
                progress_callback=lambda pct, msg: self.after(0, lambda p=pct, m=msg: progress_dlg.update_progress(p, m)),
                cancel_event=cancel_event, lang=getattr(i18n, "lang", "en"),
            )

            def on_complete():
                self._health_checking = False
                try:
                    progress_dlg.destroy()
                except Exception:
                    pass
                if getattr(self, "_about_dialog", None) and self._about_dialog.winfo_exists():
                    if hasattr(self._about_dialog, "btn_health_check"):
                        self._about_dialog.btn_health_check.configure(
                            state="normal" if not self._ripping else "disabled",
                            text=f"🩺  {t('diagnostics.health_check')}",
                            fg=COLORS["text_primary"] if not self._ripping else COLORS["text_muted"],
                            cursor="hand2" if not self._ripping else "",
                        )
                self.last_health_report = report
                st_map = {
                    dvd_diagnostics.HealthStatus.GOOD: (t("diagnostics.status_good"), "success"),
                    dvd_diagnostics.HealthStatus.WARNINGS: (t("diagnostics.status_warnings"), "warning"),
                    dvd_diagnostics.HealthStatus.PROBLEMS: (t("diagnostics.status_problems"), "error"),
                }
                st_txt, tag = st_map.get(report.overall_status, (t("diagnostics.status_inconclusive"), "error"))
                self._log.log(f"[{t('diagnostics.health_check')}] {st_txt} — {report.summary}", tag)
                res_parent = parent_dlg if (parent_dlg and parent_dlg.winfo_exists()) else self
                DiscHealthResultDialog(
                    parent=res_parent, report=report,
                    on_proceed_rip=self._on_health_proceed_rip,
                    on_export_txt=self._export_diagnostic_report_txt,
                )

            self.after(0, on_complete)

        threading.Thread(target=worker, daemon=True).start()

    def _on_health_proceed_rip(self, report):
        if report.overall_status == dvd_diagnostics.HealthStatus.GOOD:
            proceed = True
        elif report.overall_status == dvd_diagnostics.HealthStatus.WARNINGS:
            warn_lines = "\n".join(
                f"• {f.title}: {f.explanation}" for f in report.findings if f.severity == dvd_diagnostics.FindingSeverity.WARNING
            ) or report.summary
            proceed = messagebox.askyesno(
                t("diagnostics.status_warnings"), t("diagnostics.confirm_rip_warn").format(warnings=warn_lines), parent=self
            )
        elif report.overall_status == dvd_diagnostics.HealthStatus.PROBLEMS:
            prob_lines = "\n".join(
                f"• {f.title}: {f.explanation}" for f in report.findings if f.severity == dvd_diagnostics.FindingSeverity.ERROR
            ) or report.summary
            proceed = messagebox.askyesno(
                t("diagnostics.status_problems"), t("diagnostics.confirm_rip_problems").format(problems=prob_lines), icon="warning", parent=self
            )
        else:
            proceed = messagebox.askyesno(t("diagnostics.status_inconclusive"), t("diagnostics.confirm_rip_inconclusive"), parent=self)

        if not proceed:
            return
        if report.source_path:
            self._vcd_path.set(report.source_path)
        if getattr(self, "_about_dialog", None) and self._about_dialog.winfo_exists():
            try:
                self._about_dialog.destroy()
            except Exception:
                pass
        self.deiconify()
        self.lift()
        self.focus_force()
        self._log.log(f"Disc Health Check completed ({report.overall_status}). Ready for user to start ripping.", "accent")

    def _export_diagnostic_report_txt(self, report=None, dlg_parent=None):
        try:
            report = report or getattr(self, "last_health_report", None)
            if report is None:
                path = self._vcd_path.get().strip()
                if not path:
                    messagebox.showwarning(t("diagnostics.health_check"), t("diagnostics.no_disc_selected"), parent=dlg_parent or self)
                    return
                report = dvd_diagnostics.run_disc_health_check(path, mode="quick")
                self.last_health_report = report

            dest = filedialog.asksaveasfilename(
                parent=dlg_parent or self, title=t("diagnostics.save_txt_dialog"),
                initialfile=f"Disc_Health_Report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt",
                defaultextension=".txt", filetypes=[("Text Files", "*.txt"), ("All Files", "*.*")],
            )
            if not dest:
                return
            saved_path = dvd_diagnostics.export_diagnostic_report_txt(
                report=report, dest_path=dest, mask_privacy=True, lang=getattr(i18n, "lang", "en"),
            )
            if saved_path and os.path.isfile(saved_path):
                self._log.log(f"Diagnostic report exported: {saved_path}", "success")
                messagebox.showinfo(t("diagnostics.export_txt_success_title"), t("diagnostics.export_txt_success_msg").format(path=saved_path), parent=dlg_parent or self)
            else:
                raise IOError("Target file could not be verified after export.")
        except Exception as ex:
            self._log.log(f"Failed to export diagnostic report: {ex}", "error")
            messagebox.showerror(t("diagnostics.export_fail_title"), str(ex), parent=dlg_parent or self)

    # ── Actions: Settings, Batch Rename, Browse, ISO ──
    def _show_about(self):
        return open_settings_dialog(self)

    def _batch_rename(self):
        if not self._videos:
            messagebox.showinfo(t("batch.no_files_title"), t("batch.no_files_msg"), parent=self)
            return None
        return open_batch_rename_dialog(self)

    def _dismount_active_iso(self, force: bool = False):
        active_iso = getattr(self, "_active_iso_info", None)
        self._active_iso_info = None
        if active_iso is not None and hasattr(self, "_iso_manager"):
            iso_name = active_iso.iso_name
            dismounted = self._iso_manager.dismount_iso(active_iso.iso_path, force=force)
            if dismounted:
                self._log.log(t("log.iso_dismounted").format(name=iso_name), "info")

    def _browse_source(self):
        if self._ripping or self._scanning:
            return
        init_dir = getattr(i18n, "last_browse_dir", "") or ""
        kw = {"initialdir": init_dir} if (init_dir and os.path.isdir(init_dir)) else {}
        folder = filedialog.askdirectory(title="Select Disc folder", parent=self, **kw)
        if not folder:
            return
        i18n.update_workspace_prefs(save=True, last_browse_dir=folder)
        self._detect_label.configure(text=t("drive.detecting"), fg=COLORS["accent"])
        def check_bg():
            check = detect_disc(folder)
            iso_files = [] if (check.is_dvd or check.is_vcd) else iso_handler.find_iso_files_in_dir(folder)
            self.after(0, lambda: self._apply_browse_check(folder, check, iso_files=iso_files))
        threading.Thread(target=check_bg, daemon=True).start()

    def _browse_iso(self):
        if self._ripping or self._scanning:
            return
        init_dir = getattr(i18n, "last_iso_dir", "") or ""
        kw = {"initialdir": init_dir} if (init_dir and os.path.isdir(init_dir)) else {}
        iso_path = filedialog.askopenfilename(
            title=t("source.select_iso_title"),
            filetypes=[(t("source.iso_filetype"), "*.iso"), (t("source.all_files"), "*.*")],
            parent=self,
            **kw,
        )
        if not iso_path:
            return
        i18n.update_workspace_prefs(save=True, last_iso_dir=os.path.dirname(iso_path))
        self._load_iso_file(iso_path)

    def _load_iso_file(self, iso_path: str):
        if self._ripping or self._scanning:
            return
        if not iso_handler.is_iso_file(iso_path):
            messagebox.showerror(t("messageboxes.invalid_path_title"), t("messageboxes.invalid_path_msg").format(path=iso_path), parent=self)
            return

        iso_name = Path(iso_path).name
        self._pause_drive_poll = True
        for btn_attr in ("_browse_btn", "_browse_iso_btn", "_scan_btn"):
            if hasattr(self, btn_attr):
                getattr(self, btn_attr).configure_state(False)

        self._detect_label.configure(text=t("drive.mounting_iso"), fg=COLORS["accent"])
        self._detected_drive_lbl.configure(text=iso_name)
        self._log.log(t("log.iso_mounting").format(name=iso_name), "accent")

        def mount_bg():
            try:
                mount_info = self._iso_manager.mount_iso(iso_path)
                with dvd_diagnostics.get_drive_io_lock():
                    check = detect_disc(mount_info.mount_root)
                self.after(0, lambda: self._apply_iso_mount_check(mount_info, check))
            except Exception as exc:
                self.after(0, lambda err=str(exc): self._on_iso_mount_error(iso_path, err))

        threading.Thread(target=mount_bg, daemon=True).start()

    def _on_iso_mount_error(self, iso_path: str, error_msg: str):
        self._pause_drive_poll = False
        for btn_attr in ("_browse_btn", "_browse_iso_btn", "_scan_btn"):
            if hasattr(self, btn_attr):
                getattr(self, btn_attr).configure_state(True)
        iso_name = Path(iso_path).name if iso_path else ""
        self._detect_label.configure(text=t("drive.insert_disc"), fg=COLORS["text_muted"])
        self._detected_drive_lbl.configure(text="")
        self._log.log(t("log.iso_mount_failed").format(name=iso_name, err=error_msg), "error")
        messagebox.showerror(t("messageboxes.iso_mount_err_title"), error_msg, parent=self)

    def _apply_iso_mount_check(self, mount_info: iso_handler.IsoMountInfo, check: DiscCheckResult):
        for btn_attr in ("_browse_btn", "_browse_iso_btn", "_scan_btn"):
            if hasattr(self, btn_attr):
                getattr(self, btn_attr).configure_state(True)

        if check.is_dvd or check.is_vcd:
            self._active_iso_info = mount_info
            self._vcd_path.set(mount_info.mount_root)
            self._last_non_vcd_drive = None
            vol_name = get_volume_label(mount_info.mount_root)
            self._last_disc_vol_name = vol_name
            self._batch_base_name = mount_info.iso_stem or vol_name or ("Title" if check.is_dvd else "Track")

            if check.is_dvd:
                self._source_type = "DVD"
                self._update_format_visibility_for_source()
                self._drive_lbl.configure(text=f"📀  {mount_info.iso_name}", fg=COLORS["success"])
            else:
                self._source_type = "VCD"
                self._update_format_visibility_for_source()
                self._drive_lbl.configure(text=f"💿  {mount_info.iso_name}", fg=COLORS["success"])

            self._detect_label.configure(text=t("drive.iso_selected"), fg=COLORS["success"])
            self._detected_drive_lbl.configure(text=t("drive.iso_label").format(drive=mount_info.drive_letter))
            if hasattr(self, "_eject_btn"):
                self._eject_btn.configure(text=t("header.dismount_iso"))
            self._log.log(t("log.iso_mounted").format(name=mount_info.iso_name, drive=mount_info.mount_root, type=check.disc_type), "success")
            self._pause_drive_poll = False
            self.after(300, self._scan_disc)
        else:
            if mount_info.mounted_by_app:
                threading.Thread(target=self._iso_manager.dismount_iso, args=(mount_info.iso_path, False), daemon=True).start()
            self._active_iso_info = None
            self._source_type = "NONE"
            self._update_format_visibility_for_source()
            self._pause_drive_poll = False
            self._log.log(t("log.unsupported_blocked").format(drive=mount_info.iso_name, type=check.disc_type), "warning")
            self._detect_label.configure(text=f"{check.disc_type}", fg=COLORS["warning"])
            self._detected_drive_lbl.configure(text="")
            self._show_unsupported_disc_dialog(mount_info.iso_path, check.disc_type)

    def _apply_browse_check(self, folder, check, iso_files=None):
        if check.is_dvd or check.is_vcd:
            self._dismount_active_iso(force=False)
            self._vcd_path.set(folder)
            self._source_type = "DVD" if check.is_dvd else "VCD"
            self._last_non_vcd_drive = None
            self._update_format_visibility_for_source()
            self._log.log(t("log.dvd_found" if check.is_dvd else "log.vcd_found").format(folder=folder), "success")
            self._detect_label.configure(text=t("drive.folder_selected"), fg=COLORS["success"])
            self._detected_drive_lbl.configure(text="")
            disp_name = self._get_folder_display_name(folder)
            self._batch_base_name = disp_name or ("Title" if check.is_dvd else "Track")
            icon_s = "📀" if check.is_dvd else "💿"
            self._drive_lbl.configure(text=f"{icon_s}  {disp_name}", fg=COLORS["success"])
            if hasattr(self, "_eject_btn"):
                self._eject_btn.configure(text=t("header.eject_disc"))
            if hasattr(self, "_scan_btn"):
                self._scan_btn.set_text(t("source.scan_dvd" if check.is_dvd else "source.scan_vcd"), icon="🔍")
            self.after(300, self._scan_disc)
        elif iso_files:
            if len(iso_files) == 1:
                self._load_iso_file(iso_files[0])
            else:
                chosen_iso = filedialog.askopenfilename(
                    title=t("source.select_iso_title"), initialdir=folder,
                    filetypes=[(t("source.iso_filetype"), "*.iso"), (t("source.all_files"), "*.*")],
                    parent=self,
                )
                if chosen_iso:
                    self._load_iso_file(chosen_iso)
                else:
                    self._detect_label.configure(text=t("drive.insert_disc"), fg=COLORS["text_muted"])
        else:
            self._vcd_path.set(folder)
            self._source_type = "NONE"
            self._update_format_visibility_for_source()
            self._log.log(t("log.unsupported_blocked").format(drive=folder, type=check.disc_type), "warning")
            self._detect_label.configure(text=f"{check.disc_type}", fg=COLORS["warning"])
            self._show_unsupported_disc_dialog(folder, check.disc_type)

    # ── Disc Scanning ──
    def _on_scan_error(self, title, message):
        self._scanning = False
        self._pause_drive_poll = False
        if hasattr(self, "_scan_btn"):
            self._scan_btn.configure_state(True)
        for attr in ("_scan_progress_frame", "_scan_progress_bar"):
            if hasattr(self, attr):
                getattr(self, attr).pack_forget()
        self._log.log(f"{title}: {message}", "error")
        messagebox.showerror(title, message, parent=self)

    def _scan_disc(self):
        if self._scanning or self._ripping:
            return
        path = self._vcd_path.get().strip()
        if not path:
            messagebox.showwarning(t("messageboxes.no_source_title"), t("messageboxes.no_source_msg"), parent=self)
            return

        self._scanning = True
        self._pause_drive_poll = True
        if hasattr(self, "_scan_btn"):
            self._scan_btn.configure_state(False)
        self._detect_label.configure(text=t("drive.detecting"), fg=COLORS["accent"])

        def _bg_detect():
            try:
                with dvd_diagnostics.get_drive_io_lock():
                    check = detect_disc(path)
                self.after(0, lambda: self._dispatch_scan_after_detect(path, check))
            except Exception as exc:
                self._pause_drive_poll = False
                self.after(0, lambda err=str(exc): self._on_scan_error("Disc Detection Error", err))

        threading.Thread(target=_bg_detect, daemon=True).start()

    def _dispatch_scan_after_detect(self, path, check):
        if check.is_dvd:
            self._source_type = "DVD"
            self._update_format_visibility_for_source()
            self._scan_dvd(path)
        elif check.is_vcd:
            self._source_type = "VCD"
            self._update_format_visibility_for_source()
            self._scan_vcd_pipeline(path)
        else:
            self._scanning = False
            self._pause_drive_poll = False
            if hasattr(self, "_scan_btn"):
                self._scan_btn.configure_state(True)
            self._source_type = "NONE"
            self._update_format_visibility_for_source()
            if check.disc_type in ("Empty Drive", "Empty Disc", "Drive Unavailable", "No Disc"):
                self._log.log(f"Drive {path}: {check.disc_type} ({check.details})", "warning")
                self._detect_label.configure(text=f"{check.disc_type}", fg=COLORS["warning"])
                messagebox.showinfo(
                    t("messageboxes.no_files_title"), f"{check.disc_type}: {check.details or 'Please insert a VCD or DVD.'}", parent=self
                )
            else:
                self._log.log(t("log.unsupported_blocked").format(drive=path, type=check.disc_type), "warning")
                self._detect_label.configure(text=f"{check.disc_type}", fg=COLORS["warning"])
                self._show_unsupported_disc_dialog(path, check.disc_type)

    def _scan_vcd(self):
        self._scan_disc()

    def _scan_dvd(self, path):
        if not path:
            self._scanning = False
            self._pause_drive_poll = False
            if hasattr(self, "_scan_btn"):
                self._scan_btn.configure_state(True)
            messagebox.showwarning(t("messageboxes.no_source_title"), t("messageboxes.no_source_msg"), parent=self)
            return

        self._scanning = True
        self._pause_drive_poll = True
        self._schedule_ui_drain(33)
        if hasattr(self, "_scan_btn"):
            self._scan_btn.configure_state(False)

        self._videos.clear()
        self._clear_list()
        dvd_engine.clear_dvdvideo_probe_cache()
        dvd_engine.clear_handbrake_validation_cache()
        self._log.log(t("log.scan_dir").format(path=path), "accent")

        diag_session = dvd_diagnostics.DVDScanDiagnosticSession(
            drive_path=path, scanner_mode=getattr(i18n, "dvd_scanner", "auto"),
            app_version=APP_VERSION, hb_path=self._handbrake, ffmpeg_path=self._ffmpeg, ffprobe_path=self._ffprobe,
        )
        self._current_dvd_diag_session = diag_session

        active_iso = getattr(self, "_active_iso_info", None)
        if active_iso and active_iso.mount_root.upper() == path.upper():
            folder_display = active_iso.iso_name
        else:
            folder_display = self._get_folder_display_name(path) or path
        self._scan_progress_lbl.configure(text=t("content.scan_prog_dvd").format(name=folder_display))
        self._scan_progress_pct.configure(text="0%")
        self._scan_progress_var.set(0)
        self._scan_progress_frame.pack(fill="x", padx=8, pady=(0, 4))
        self._scan_progress_bar.pack(fill="x", padx=8, pady=(0, 8))

        def after_dvd_scan(titles):
            self._scanning = False
            self._pause_drive_poll = False
            if hasattr(self, "_scan_btn"):
                self._scan_btn.configure_state(True)

            if diag_session:
                if titles:
                    diag_session.complete_session(title_count=len(titles), details=f"Successfully scanned {len(titles)} titles.")
                else:
                    diag_session.fail_session("Scan finished with 0 titles found.")

            if not titles:
                self._scan_progress_frame.pack_forget()
                self._scan_progress_bar.pack_forget()
                self._log.log(t("log.no_vid"), "warning")
                messagebox.showinfo(t("messageboxes.no_files_title"), t("messageboxes.no_files_msg"), parent=self)
                return

            total = len(titles)
            self._log.log(t("log.found_files").format(total=total), "info")
            self._video_count_badge.configure(text=t("content.badge_titles").format(n=total))

            batch_logs = []
            for t_item in titles:
                dur_str = format_duration(t_item.get("duration", 0))
                batch_logs.append((
                    f"  {t_item['filename']}  —  {t_item.get('size_mb', 0)} MB  {dur_str}  [{t_item.get('resolution', '')} {t_item.get('aspect_ratio', '')}]",
                    "info",
                ))
                chaps_data = t_item.get("chapters_data", [])
                if chaps_data and len(chaps_data) > 1:
                    for ch in chaps_data:
                        batch_logs.append((
                            f"    • Chapter {ch.get('chapter_number', 1):02d}: {ch.get('start_str', '0:00')} → {ch.get('end_str', '')} ({ch.get('duration_str', '')})",
                            "info",
                        ))
            self._log.log_batch(batch_logs)

            self._scan_progress_var.set(100)
            self._scan_progress_pct.configure(text="100%")
            self._populate_list(titles)
            self.after(600, lambda: (self._scan_progress_frame.pack_forget(), self._scan_progress_bar.pack_forget()))

        def do_scan_dvd_bg():
            def update_scan_progress(pct: int, stage_desc: str):
                def _apply():
                    if hasattr(self, "_scan_progress_var"):
                        self._scan_progress_var.set(pct)
                    if hasattr(self, "_scan_progress_pct"):
                        self._scan_progress_pct.configure(text=f"{pct}%")
                    if hasattr(self, "_scan_progress_lbl"):
                        self._scan_progress_lbl.configure(text=f"{t('content.scan_prog_dvd').format(name=folder_display)} ({stage_desc})")
                try:
                    self.after(0, _apply)
                except Exception:
                    pass

            try:
                diag_session.set_stage("VALIDATING_PATH", f"Verifying path '{path}'")
                update_scan_progress(10, t("content.scan_stage_validating"))
                if not os.path.isdir(path):
                    diag_session.fail_session(f"Path does not exist: {path}")
                    self._pause_drive_poll = False
                    self.after(0, lambda: self._on_scan_error(t("messageboxes.invalid_path_title"), t("messageboxes.invalid_path_msg").format(path=path)))
                    return

                diag_session.set_stage("CHECKING_ENCRYPTION", "Checking for CSS copy protection")
                update_scan_progress(15, "Checking encryption")
                video_ts_dir = dvd_engine.find_video_ts_dir(path)
                if video_ts_dir:
                    is_enc, enc_reason = dvd_engine.check_dvd_encryption(str(video_ts_dir))
                    if is_enc:
                        diag_session.fail_session(f"Encrypted DVD: {enc_reason}")
                        self._pause_drive_poll = False
                        def handle_enc():
                            self._scanning = False
                            if hasattr(self, "_scan_btn"):
                                self._scan_btn.configure_state(True)
                            self._scan_progress_frame.pack_forget()
                            self._scan_progress_bar.pack_forget()
                            self._log.log(f"Encrypted DVD detected: {enc_reason}", "warning")
                            messagebox.showwarning(t("messageboxes.dvd_encrypted_title"), t("messageboxes.dvd_encrypted_msg"), parent=self)
                        self.after(0, handle_enc)
                        return

                diag_session.set_stage("SCANNING_TITLES", f"Scanning titles using engine: {getattr(i18n, 'dvd_scanner', 'auto')}")
                update_scan_progress(25, t("content.scan_stage_handbrake") if getattr(i18n, "dvd_scanner", "auto") != "direct_ifo" else t("content.scan_stage_ifo"))
                _, _, vob_repairs = dvd_engine.prepare_effective_dvd_source(path)
                if vob_repairs:
                    rep_desc = ", ".join(f"{k} -> {v}" for k, v in vob_repairs.items())
                    self.after(0, lambda d=rep_desc: self._log.log(f"Detected truncated VOB segment(s); using non-destructive virtual staging: {d}", "info"))

                titles = dvd_engine.scan_dvd_titles(
                    path, self._ffmpeg, self._ffprobe, self._handbrake,
                    scanner_mode=getattr(i18n, "dvd_scanner", "auto"),
                    diag_session=diag_session, progress_callback=update_scan_progress,
                )
                self.after(0, lambda: after_dvd_scan(titles))
            except Exception as exc:
                if diag_session:
                    diag_session.fail_session(str(exc))
                self._pause_drive_poll = False
                self.after(0, lambda err=str(exc): self._on_scan_error("DVD Scan Error", err))

        threading.Thread(target=do_scan_dvd_bg, daemon=True).start()

    def _scan_vcd_pipeline(self, path=None):
        if not path:
            path = self._vcd_path.get().strip()
        if not path:
            self._scanning = False
            self._pause_drive_poll = False
            if hasattr(self, "_scan_btn"):
                self._scan_btn.configure_state(True)
            messagebox.showwarning(t("messageboxes.no_source_title"), t("messageboxes.no_source_msg"), parent=self)
            return

        self._scanning = True
        self._pause_drive_poll = True
        self._schedule_ui_drain(33)
        if hasattr(self, "_scan_btn"):
            self._scan_btn.configure_state(False)

        self._videos.clear()
        self._clear_list()
        self._log.log(t("log.scan_dir").format(path=path), "accent")

        self._scan_progress_lbl.configure(text=t("content.scan_prog_folder").format(name=path))
        self._scan_progress_pct.configure(text="0%")
        self._scan_progress_var.set(0)
        self._scan_progress_frame.pack(fill="x", padx=8, pady=(0, 4))
        self._scan_progress_bar.pack(fill="x", padx=8, pady=(0, 8))

        def after_scan(files):
            if not files:
                self._scanning = False
                self._pause_drive_poll = False
                if hasattr(self, "_scan_btn"):
                    self._scan_btn.configure_state(True)
                self._scan_progress_frame.pack_forget()
                self._scan_progress_bar.pack_forget()
                self._log.log(t("log.no_vid"), "warning")
                messagebox.showinfo(t("messageboxes.no_files_title"), t("messageboxes.no_files_msg"), parent=self)
                return

            total = len(files)
            self._log.log(t("log.found_files").format(total=total), "info")
            self._video_count_badge.configure(text=t("content.badge_tracks").format(n=total))

            def probe_all():
                try:
                    infos = []
                    for i, f in enumerate(files):
                        fname = Path(f).name
                        pct = int((i / total) * 100)
                        self.after(0, lambda idx=i, fn=fname, p=pct: (
                            self._scan_progress_lbl.configure(text=t("content.scan_prog_read").format(idx=idx + 1, total=total, name=fn)),
                            self._scan_progress_pct.configure(text=f"{p}%"),
                            self._scan_progress_var.set(p),
                        ))
                        if self._ffprobe:
                            info = probe_video(self._ffprobe, f)
                        else:
                            info = {
                                "path": f, "filename": sanitize_filename(fname),
                                "size_mb": round(os.path.getsize(f) / 1024**2, 1),
                                "duration": 0, "width": 352, "height": 240,
                                "codec": "MPEG1", "fps": "29 fps", "bitrate": "~1150 kbps",
                            }
                        info["disc_type"] = "VCD"
                        infos.append(info)
                        self._ui_queue.push_log(
                            f"  {info['filename']}  —  {info['size_mb']} MB  {format_duration(info['duration'])}", "info"
                        )

                    def finish_vcd():
                        self._scanning = False
                        self._pause_drive_poll = False
                        if hasattr(self, "_scan_btn"):
                            self._scan_btn.configure_state(True)
                        self._scan_progress_var.set(100)
                        self._scan_progress_pct.configure(text="100%")
                        self._populate_list(infos)
                        self.after(600, lambda: (self._scan_progress_frame.pack_forget(), self._scan_progress_bar.pack_forget()))

                    self.after(0, finish_vcd)
                except Exception as exc:
                    self._pause_drive_poll = False
                    self.after(0, lambda err=str(exc): self._on_scan_error("VCD Metadata Read Error", err))

            threading.Thread(target=probe_all, daemon=True).start()

        def do_scan_bg():
            try:
                if not os.path.isdir(path):
                    self._pause_drive_poll = False
                    self.after(0, lambda: self._on_scan_error(t("messageboxes.invalid_path_title"), t("messageboxes.invalid_path_msg").format(path=path)))
                    return

                folder_display = get_volume_label(path) or Path(path).name or path
                self.after(0, lambda: self._scan_progress_lbl.configure(text=t("content.scan_prog_folder").format(name=folder_display)))

                check = is_vcd_disc(path)
                if not check.is_vcd:
                    def handle_non_vcd():
                        self._scanning = False
                        self._pause_drive_poll = False
                        if hasattr(self, "_scan_btn"):
                            self._scan_btn.configure_state(True)
                        self._scan_progress_frame.pack_forget()
                        self._scan_progress_bar.pack_forget()
                        self._log.log(t("log.non_vcd_blocked").format(drive=path, type=check.disc_type), "warning")
                        self._show_unsupported_disc_dialog(path, check.disc_type)
                    self.after(0, handle_non_vcd)
                    return

                files = find_dat_files(path)
                if not files:
                    for ext in (".dat", ".mpg", ".mpeg", ".vob", ".mp4", ".avi"):
                        try:
                            files.extend(str(p) for p in Path(path).rglob(f"*{ext}"))
                        except Exception:
                            pass
                self.after(0, lambda: after_scan(files))
            except Exception as exc:
                self._pause_drive_poll = False
                self.after(0, lambda err=str(exc): self._on_scan_error("VCD Scan Error", err))

        threading.Thread(target=do_scan_bg, daemon=True).start()

    # ── List Population, Filtering & Selection ──
    def _populate_list(self, infos):
        self._videos = infos
        self._cards.clear()
        self._selected_indices.clear()
        self._selected_chapters.clear()
        self._last_clicked_card_idx = None
        self._last_clicked_chapter = None
        self._clear_list()

        if hasattr(self, "_empty_frame") and self._empty_frame.winfo_exists():
            self._empty_frame.pack_forget()

        for i, info in enumerate(infos):
            card = VideoCard(
                self._list_frame, info, i,
                on_toggle=self._on_card_toggle,
                on_chapter_toggle=self._on_chapter_toggle,
                on_shift_toggle=self._on_shift_card_toggle,
                on_shift_chapter_toggle=self._on_shift_chapter_toggle,
            )
            card.pack(fill="x", padx=4, pady=3)
            self._cards.append(card)

        self._select_all()
        self._apply_search_filter()
        if self._source_type == "DVD":
            self._log.log(t("log.dvd_loaded").format(total=len(infos)), "success")
            self._video_count_badge.configure(text=t("content.badge_titles").format(n=len(infos)))
            self._dvd_selected_audio_tracks.clear()
            self._dvd_selected_subtitles.clear()
            mf_idx = next((idx for idx, v in enumerate(infos) if v.get("is_main_feature")), 0)
            self._active_dvd_title_idx = mf_idx
            self._update_audio_track_selector()
            self._update_subtitle_selector()
        else:
            self._log.log(t("log.loaded").format(total=len(infos)), "success")
            self._video_count_badge.configure(text=t("content.badge_tracks").format(n=len(infos)))

        if hasattr(self, "_detect_label"):
            self._detect_label.configure(text=t("drive.detected"), fg=COLORS["cyan"])

    def _clear_list(self):
        if not hasattr(self, "_list_frame"):
            return
        for w in self._list_frame.winfo_children():
            if not hasattr(self, "_empty_frame") or w is not self._empty_frame:
                w.destroy()

    def _apply_search_filter(self):
        if not self._cards:
            return
        q = self._search_var.get().strip().lower() if hasattr(self, "_search_var") else ""
        for card in self._cards:
            try:
                card.pack_forget()
            except Exception:
                pass
        for card in self._cards:
            if not q:
                match = True
            else:
                info = card.info
                hay = " ".join([
                    str(info.get("custom_stem") or ""),
                    str(info.get("filename") or ""),
                    " ".join(str(c.get("custom_stem") or c.get("name") or "") for c in info.get("chapters_data", [])),
                ]).lower()
                match = q in hay
            if match:
                card.pack(fill="x", padx=4, pady=3)

    def _on_card_toggle(self, index, selected):
        self._last_clicked_card_idx = index
        if selected:
            self._selected_indices.add(index)
            if self._source_type == "DVD" and index < len(self._cards):
                for c in self._cards[index].info.get("chapters_data", []):
                    self._selected_chapters.discard((index, int(c.get("chapter_number", 1))))
        else:
            self._selected_indices.discard(index)
        self._update_sel_count()

    def _on_shift_card_toggle(self, index, selected):
        anchor = self._last_clicked_card_idx
        if anchor is None or anchor == index or not self._cards:
            self._on_card_toggle(index, selected)
            return
        lo, hi = min(anchor, index), max(anchor, index)
        for i in range(lo, hi + 1):
            if i < len(self._cards):
                self._cards[i].set_selected(selected)
                if selected:
                    self._cards[i].clear_all_chapters(notify=False)
                    self._selected_indices.add(i)
                    for c in self._cards[i].info.get("chapters_data", []):
                        self._selected_chapters.discard((i, int(c.get("chapter_number", 1))))
                else:
                    self._selected_indices.discard(i)
        self._last_clicked_card_idx = index
        self._update_sel_count()

    def _on_chapter_toggle(self, index, chapter_number, selected):
        self._last_clicked_chapter = (index, chapter_number)
        key = (index, chapter_number)
        if selected:
            self._selected_chapters.add(key)
            self._selected_indices.discard(index)
            if index < len(self._cards):
                self._cards[index].set_title_selected(False)
        else:
            self._selected_chapters.discard(key)
        self._update_sel_count()

    def _on_shift_chapter_toggle(self, index, chapter_number, selected):
        anchor = self._last_clicked_chapter
        if anchor is None or anchor[0] != index or index >= len(self._cards):
            self._on_chapter_toggle(index, chapter_number, selected)
            return
        card = self._cards[index]
        lo, hi = min(anchor[1], chapter_number), max(anchor[1], chapter_number)
        self._selected_indices.discard(index)
        card.set_title_selected(False)
        for ch in card.info.get("chapters_data", []):
            cn = int(ch.get("chapter_number", 1))
            if lo <= cn <= hi and self._is_chapter_selectable(ch):
                card.set_chapter_selected(cn, selected)
                if selected:
                    self._selected_chapters.add((index, cn))
                else:
                    self._selected_chapters.discard((index, cn))
        self._last_clicked_chapter = (index, chapter_number)
        self._update_sel_count()

    @staticmethod
    def _is_chapter_selectable(ch: dict) -> bool:
        dur = float(ch.get("duration", 0.0))
        if dur <= 0.0:
            st = float(ch.get("start_time", 0.0))
            et = float(ch.get("end_time", 0.0))
            dur = max(0.0, et - st)
        return bool(ch.get("is_valid_timing", True)) and (dur > 0.0)

    def _select_all(self):
        if self._source_type == "DVD":
            self._selected_indices.clear()
            self._selected_chapters.clear()
            for idx, v in enumerate(self._videos):
                card = self._cards[idx] if idx < len(self._cards) else None
                chaps = [c for c in v.get("chapters_data", []) if self._is_chapter_selectable(c)]
                if chaps:
                    if card is not None:
                        card.select_all_chapters(notify=False)
                    for c in chaps:
                        self._selected_chapters.add((idx, int(c.get("chapter_number", 1))))
                else:
                    self._selected_indices.add(idx)
                    if card is not None:
                        card.set_title_selected(True)
                        card.clear_all_chapters(notify=False)
            if self._videos:
                if not (0 <= self._active_dvd_title_idx < len(self._videos)):
                    self._active_dvd_title_idx = next((idx for idx, v in enumerate(self._videos) if v.get("is_main_feature")), 0)
                self._update_audio_track_selector()
        else:
            self._selected_indices = set(range(len(self._videos)))
            for card in self._cards:
                card.set_selected(True)
        self._update_sel_count()

    def _select_none(self):
        self._selected_indices.clear()
        self._selected_chapters.clear()
        for card in self._cards:
            card.set_title_selected(False)
            card.clear_all_chapters(notify=False)
        self._update_sel_count()

    def _invert_selection(self):
        if not self._videos:
            return
        if self._source_type == "DVD":
            for idx, v in enumerate(self._videos):
                chaps = [c for c in v.get("chapters_data", []) if self._is_chapter_selectable(c)]
                card = self._cards[idx] if idx < len(self._cards) else None
                if chaps:
                    if idx in self._selected_indices:
                        # Invert whole title -> nothing selected
                        self._selected_indices.discard(idx)
                        if card:
                            card.set_title_selected(False)
                            card.clear_all_chapters(notify=False)
                    else:
                        self._selected_indices.discard(idx)
                        if card:
                            card.set_title_selected(False)
                        for ch in chaps:
                            cn = int(ch.get("chapter_number", 1))
                            key = (idx, cn)
                            if key in self._selected_chapters:
                                self._selected_chapters.discard(key)
                                if card:
                                    card.set_chapter_selected(cn, False)
                            else:
                                self._selected_chapters.add(key)
                                if card:
                                    card.set_chapter_selected(cn, True)
                else:
                    if idx in self._selected_indices:
                        self._selected_indices.discard(idx)
                        if card:
                            card.set_selected(False)
                    else:
                        self._selected_indices.add(idx)
                        if card:
                            card.set_selected(True)
        else:
            all_idxs = set(range(len(self._videos)))
            self._selected_indices = all_idxs - self._selected_indices
            for idx, card in enumerate(self._cards):
                card.set_selected(idx in self._selected_indices)
        self._update_sel_count()

    def _is_all_selected(self) -> bool:
        if not self._videos:
            return False
        if self._cards and len(self._cards) != len(self._videos):
            return False
        if self._source_type == "DVD":
            for idx, v in enumerate(self._videos):
                valid_chaps = [c for c in v.get("chapters_data", []) if self._is_chapter_selectable(c)]
                if valid_chaps:
                    all_ch_sel = all((idx, int(c.get("chapter_number", 1))) in self._selected_chapters for c in valid_chaps)
                    if not (all_ch_sel or idx in self._selected_indices):
                        return False
                elif idx not in self._selected_indices:
                    return False
            return True
        return len(self._selected_indices) == len(self._videos) and len(self._videos) > 0

    def _is_none_selected(self) -> bool:
        if not self._videos:
            return False
        return len(self._selected_indices) == 0 and len(self._selected_chapters) == 0

    def _update_sel_count(self):
        all_sel = self._is_all_selected()
        none_sel = self._is_none_selected()
        if hasattr(self, "_sel_all_btn"):
            self._sel_all_btn.set_text(t("selection.all"), icon="☑" if all_sel else "☐")
            self._sel_all_btn.set_active(all_sel)
        if hasattr(self, "_sel_none_btn"):
            self._sel_none_btn.set_text(t("selection.none"), icon="☑" if none_sel else "☐")
            self._sel_none_btn.set_active(none_sel)

        if self._source_type == "DVD":
            n_t, n_c = len(self._selected_indices), len(self._selected_chapters)
            self._sel_count_lbl.configure(
                text=t("selection.count_dvd_hierarchical").format(titles=n_t, chapters=n_c),
                fg=COLORS["accent"] if (n_t > 0 or n_c > 0) else COLORS["text_muted"],
            )
        else:
            n, total = len(self._selected_indices), len(self._videos)
            self._sel_count_lbl.configure(
                text=t("selection.count").format(n=n, total=total),
                fg=COLORS["accent"] if n else COLORS["text_muted"],
            )

    def _choose_output(self):
        cur = self._output_folder.get().strip()
        kw = {"initialdir": cur} if (cur and os.path.isdir(cur)) else {}
        folder = filedialog.askdirectory(title="Select output folder", parent=self, **kw)
        if folder:
            self._output_folder.set(folder)
            self._log.log(t("log.out_set").format(folder=folder), "info")

    def _open_output_folder(self):
        folder = self._output_folder.get().strip()
        if folder and os.path.isdir(folder):
            try:
                os.startfile(folder)
            except Exception as ex:
                self._log.log(t("log.open_err").format(err=ex), "warning")
        else:
            self._choose_output()

    def _update_format_greyout(self):
        mode = self._output_mode.get()
        if mode not in ("video", "audio", "both"):
            mode = "video"
            self._output_mode.set("video")
        if mode == "both":
            if not self._output_format.get() or (self._source_type == "DVD" and self._output_format.get() == "DAT"):
                self._output_format.set("MP4")
            if not self._audio_format.get() or self._audio_format.get() not in AUDIO_FORMATS:
                self._audio_format.set("MP3")

        video_enabled = mode in ("video", "both")
        audio_enabled = mode in ("audio", "both")

        if hasattr(self, "_video_fmt_lbl"):
            self._video_fmt_lbl.configure(fg=COLORS["text_secondary"] if video_enabled else COLORS["text_muted"])
        for item in getattr(self, "_fmt_items", []):
            info = OUTPUT_FORMATS.get(item.get("fmt", ""), {"color": COLORS["text_primary"]})
            rb, lbl = item.get("rb"), item.get("lbl")
            if rb:
                rb.configure(
                    state="normal" if video_enabled else "disabled",
                    fg=info["color"] if video_enabled else COLORS["text_muted"],
                    activeforeground=info["color"] if video_enabled else COLORS["text_muted"],
                    cursor="hand2" if video_enabled else "",
                )
            if lbl:
                lbl.configure(fg=COLORS["text_secondary"] if video_enabled else COLORS["text_muted"])

        for lbl_attr, rbs in (
            ("_res_title_lbl", ("_res_orig_rb", "_res_1080p_rb")),
            ("_dat_mode_lbl", ("_dat_raw_rb", "_dat_mp4_rb")),
            ("_subtitle_lbl", ("_sub_none_rb", "_sub_soft_rb", "_sub_burn_rb")),
        ):
            if hasattr(self, lbl_attr):
                getattr(self, lbl_attr).configure(fg=COLORS["text_secondary"] if video_enabled else COLORS["text_muted"])
            for rb_a in rbs:
                if hasattr(self, rb_a):
                    getattr(self, rb_a).configure(
                        state="normal" if video_enabled else "disabled",
                        fg=COLORS["text_primary"] if video_enabled else COLORS["text_muted"],
                        activeforeground=COLORS["text_primary"] if video_enabled else COLORS["text_muted"],
                        disabledforeground=COLORS["text_muted"],
                        cursor="hand2" if video_enabled else "",
                    )

        if hasattr(self, "_audio_fmt_lbl"):
            self._audio_fmt_lbl.configure(fg=COLORS["text_secondary"] if audio_enabled else COLORS["text_muted"])
        for item in getattr(self, "_audio_items", []):
            ainfo = AUDIO_FORMATS.get(item.get("fmt", ""), {"color": COLORS["text_primary"]})
            rb, lbl = item.get("rb"), item.get("lbl")
            if rb:
                rb.configure(
                    state="normal" if audio_enabled else "disabled",
                    fg=ainfo["color"] if audio_enabled else COLORS["text_muted"],
                    activeforeground=ainfo["color"] if audio_enabled else COLORS["text_muted"],
                    cursor="hand2" if audio_enabled else "",
                )
            if lbl:
                lbl.configure(fg=COLORS["text_secondary"] if audio_enabled else COLORS["text_muted"])

        self._update_format_visibility_for_source()

    def _on_format_change(self):
        self._update_format_greyout()

    def _on_audio_format_change(self):
        pass

    def _on_mode_change(self):
        self._update_format_greyout()

    # ── Ripping Controls ──
    def _stop_rip(self):
        if not self._ripping:
            return
        self._cancel_requested = True
        self._taskbar_progress.set_paused()
        self._log.log(t("log.cancel_req"), "warning")
        proc = self._current_proc
        if proc and proc.poll() is None:
            def _bg_kill(p=proc):
                try:
                    kill_process_tree(p, force=True)
                except Exception:
                    pass
            threading.Thread(target=_bg_kill, name="AsyncKillThread", daemon=True).start()
        self._stop_btn.configure_state(False)

    def _show_rip_progress_bar(self):
        if hasattr(self, "_progress_frame") and hasattr(self, "_progress_bar"):
            self._progress_frame.pack(fill="x", padx=8, pady=(0, 4))
            self._progress_bar.pack(fill="x", padx=8, pady=(0, 8))

    def _hide_rip_progress_bar(self):
        if hasattr(self, "_progress_frame") and hasattr(self, "_progress_bar"):
            self._progress_frame.pack_forget()
            self._progress_bar.pack_forget()

    def _start_rip(self):
        if self._ripping:
            return

        mode = self._output_mode.get()
        if mode == "audio":
            fmt = self._audio_format.get()
            fmt_cfg = AUDIO_FORMATS[fmt]
            vid_fmt, aud_fmt = None, fmt
        elif mode == "both":
            vid_fmt = self._output_format.get() or "MP4"
            self._output_format.set(vid_fmt)
            fmt = vid_fmt
            fmt_cfg = OUTPUT_FORMATS.get(vid_fmt, {"ext": f".{vid_fmt.lower()}", "args": []})
            aud_fmt = self._audio_format.get()
            if not aud_fmt or aud_fmt not in AUDIO_FORMATS:
                aud_fmt = "MP3"
                self._audio_format.set("MP3")
        else:
            fmt = self._output_format.get()
            fmt_cfg = OUTPUT_FORMATS.get(fmt, {"ext": f".{fmt.lower()}", "args": []})
            vid_fmt, aud_fmt = fmt, None

        is_dvd = (self._source_type == "DVD") or any(v.get("disc_type") == "DVD" for v in self._videos)
        if is_dvd and fmt == "DAT" and mode in ("video", "both"):
            fmt = vid_fmt = "MP4"
            self._output_format.set("MP4")
            fmt_cfg = OUTPUT_FORMATS["MP4"]

        needs_ffmpeg = is_dvd or (mode in ("audio", "both")) or (fmt != "DAT")
        if needs_ffmpeg and not self._ffmpeg:
            messagebox.showerror(t("messageboxes.ffmpeg_req_title"), t("messageboxes.ffmpeg_req_msg"), parent=self)
            return

        # DVD Dispatch
        if is_dvd:
            title_jobs = [self._videos[i] for i in sorted(self._selected_indices) if i < len(self._videos)]
            chapter_jobs = []
            for idx, ch_num in sorted(self._selected_chapters):
                if idx < len(self._videos):
                    t_item = self._videos[idx]
                    ch_obj = next((c for c in t_item.get("chapters_data", []) if int(c.get("chapter_number", 1)) == ch_num), None)
                    if ch_obj:
                        chapter_jobs.append((t_item, ch_obj))

            total_dvd_jobs = len(title_jobs) + len(chapter_jobs)
            if total_dvd_jobs == 0:
                if self._videos:
                    if messagebox.askyesno(t("messageboxes.no_sel_title"), t("messageboxes.no_sel_msg"), parent=self):
                        self._select_all()
                        title_jobs = [self._videos[i] for i in sorted(self._selected_indices) if i < len(self._videos)]
                        chapter_jobs = []
                        for idx, ch_num in sorted(self._selected_chapters):
                            if idx < len(self._videos):
                                t_item = self._videos[idx]
                                ch_obj = next((c for c in t_item.get("chapters_data", []) if int(c.get("chapter_number", 1)) == ch_num), None)
                                if ch_obj:
                                    chapter_jobs.append((t_item, ch_obj))
                        total_dvd_jobs = len(title_jobs) + len(chapter_jobs)
                    else:
                        return
                else:
                    messagebox.showwarning(t("messageboxes.no_vid_title"), t("messageboxes.no_vid_msg"), parent=self)
                    return

            out_folder = self._output_folder.get().strip()
            if not out_folder:
                out_folder = filedialog.askdirectory(title="Select output folder", parent=self)
                if not out_folder:
                    return
                self._output_folder.set(out_folder)
            os.makedirs(out_folder, exist_ok=True)

            self._ripping = True
            self._cancel_requested = False
            self._current_proc = None
            self._rip_start_ts = time.time()
            self._schedule_ui_drain(33)

            # Reset/mark queued status badges on cards
            selected_t_idxs = set(self._selected_indices)
            for idx, card in enumerate(self._cards):
                if idx in selected_t_idxs:
                    card.set_status("queued")
                else:
                    card.set_status("")
                    for ch_cidx, ch_cnum in self._selected_chapters:
                        if ch_cidx == idx:
                            card.set_chapter_status(ch_cnum, "queued")

            self._rip_btn.configure_state(False)
            self._stop_btn.configure_state(True)
            if hasattr(self, "_clear_all_btn"):
                self._clear_all_btn.configure(state="disabled", fg=COLORS["text_muted"], cursor="")
            self._show_rip_progress_bar()
            self._progress_var.set(0)
            self._progress_pct.configure(text="0%")
            if hasattr(self, "_progress_meta_lbl"):
                self._progress_meta_lbl.configure(text="")
            self._taskbar_progress.set_value(0, 100)

            disp_total = total_dvd_jobs * 2 if mode == "both" else total_dvd_jobs
            disp_fmt = f"{vid_fmt} + {aud_fmt}" if mode == "both" else fmt
            self._log.log(t("log.start_ext").format(total=disp_total, fmt=disp_fmt), "accent")

            create_title_folder = bool(getattr(self, "_dvd_title_folder_var", None) and self._dvd_title_folder_var.get())
            generate_timeline = bool(getattr(self, "_dvd_timeline_var", None) and self._dvd_timeline_var.get())
            threading.Thread(
                target=self._rip_dvd_unified_thread,
                args=(
                    title_jobs, chapter_jobs, out_folder,
                    vid_fmt if mode == "both" else fmt,
                    self._use_1080p.get(), (mode == "audio"),
                    aud_fmt if mode in ("audio", "both") else fmt,
                    (mode == "both"), create_title_folder, generate_timeline,
                ),
                daemon=True,
            ).start()
            return

        # VCD Dispatch
        selected = sorted(self._selected_indices)
        if not selected:
            if self._videos:
                if messagebox.askyesno(t("messageboxes.no_sel_title"), t("messageboxes.no_sel_msg"), parent=self):
                    self._select_all()
                    selected = list(range(len(self._videos)))
                else:
                    return
            else:
                messagebox.showwarning(t("messageboxes.no_vid_title"), t("messageboxes.no_vid_msg"), parent=self)
                return

        out_folder = self._output_folder.get().strip()
        if not out_folder:
            out_folder = filedialog.askdirectory(title="Select output folder", parent=self)
            if not out_folder:
                return
            self._output_folder.set(out_folder)
        os.makedirs(out_folder, exist_ok=True)
        videos_to_rip = [self._videos[i] for i in selected]

        self._ripping = True
        self._cancel_requested = False
        self._current_proc = None
        self._rip_start_ts = time.time()
        self._schedule_ui_drain(33)

        selected_set = set(selected)
        for idx, card in enumerate(self._cards):
            card.set_status("queued" if idx in selected_set else "")

        self._rip_btn.configure_state(False)
        self._stop_btn.configure_state(True)
        if hasattr(self, "_clear_all_btn"):
            self._clear_all_btn.configure(state="disabled", fg=COLORS["text_muted"], cursor="")
        self._show_rip_progress_bar()
        self._progress_var.set(0)
        self._progress_pct.configure(text="0%")
        if hasattr(self, "_progress_meta_lbl"):
            self._progress_meta_lbl.configure(text="")
        self._taskbar_progress.set_value(0, 100)

        disp_total = len(videos_to_rip) * 2 if mode == "both" else len(videos_to_rip)
        disp_fmt = f"{vid_fmt} + {aud_fmt}" if mode == "both" else fmt
        self._log.log(t("log.start_ext").format(total=disp_total, fmt=disp_fmt), "accent")

        threading.Thread(
            target=self._rip_thread,
            args=(
                videos_to_rip, out_folder, vid_fmt if mode in ("video", "both") else "MP4",
                fmt_cfg, self._use_1080p.get(), mode, aud_fmt if mode in ("audio", "both") else "MP3",
            ),
            daemon=True,
        ).start()

    # ── VCD Ripping Thread (Atomic Staging + Validation + Overwrite Policy + ETA/Speed) ──
    def _rip_thread(self, videos, out_folder, fmt, fmt_cfg, use_1080p=False, mode="video", audio_fmt="MP3"):
        card_idx_by_path = {v.get("path"): idx for idx, v in enumerate(self._videos)}
        items = []
        for v in videos:
            if mode == "both":
                items.append({"video": v, "type": "video", "name": f"{v['filename']} (Video)"})
                items.append({"video": v, "type": "audio", "name": f"{v['filename']} (Audio)"})
            elif mode == "audio":
                items.append({"video": v, "type": "audio", "name": v["filename"]})
            else:
                items.append({"video": v, "type": "video", "name": v["filename"]})

        total = len(items)
        success = 0
        errors = 0
        was_cancelled = False
        was_timed_out = False
        try:
            os.makedirs(out_folder, exist_ok=True)
        except Exception:
            pass

        total_duration = sum(v.get("duration", 0) for v in videos) * (2 if mode == "both" else 1)
        completed_duration = 0.0
        overwrite_policy = getattr(i18n, "overwrite_policy", "rename")
        deinterlace = getattr(i18n, "deinterlace", "auto")
        video_quality = getattr(i18n, "video_quality", "high")
        hw_encoder = getattr(i18n, "hw_encoder", "cpu")
        batch_t0 = time.time()

        for i, item in enumerate(items):
            if self._cancel_requested:
                was_cancelled = True
                break

            video = item["video"]
            item_type = item["type"]
            display_name = item["name"]
            c_idx = card_idx_by_path.get(video.get("path"), -1)
            raw_stem = Path(video["filename"]).stem
            stem = sanitize_filename(video.get("custom_stem") or raw_stem, fallback=f"track_{i + 1}")

            if item_type == "video":
                if fmt == "DAT" and mode in ("video", "both"):
                    out_ext = ".mp4" if self._dat_rename_mp4.get() else ".dat"
                else:
                    out_ext = fmt_cfg["ext"]
            else:
                out_ext = AUDIO_FORMATS.get(audio_fmt, AUDIO_FORMATS["MP3"])["ext"]

            out_name = f"{stem}{out_ext}"
            out_path, should_skip = dvd_engine.resolve_output_filepath(
                out_folder, out_name, overwrite_policy=overwrite_policy
            )
            out_name = os.path.basename(out_path)

            overall_pct = (completed_duration / total_duration) * 100.0 if total_duration > 0 else ((i / total) * 100.0 if total else 0.0)
            if should_skip:
                self._ui_queue.push_log(t("log.skipped_existing").format(name=out_name), "info")
                if c_idx >= 0:
                    self._ui_queue.push_card_status(c_idx, None, "skipped", output_path=out_path)
                completed_duration += video.get("duration", 0)
                continue

            engine_label = "Raw DAT" if (item_type == "video" and fmt == "DAT") else "FFmpeg"
            self._ui_queue.push_progress({
                "pct": overall_pct,
                "status_text": t("content.rip_prog_proc").format(idx=i + 1, total=total, name=display_name),
                "meta_text": f"[{engine_label}]  Elapsed {format_eta(time.time() - batch_t0)}",
            })
            self._ui_queue.push_log(t("log.extracting").format(name=display_name, out=out_name), "info")
            if c_idx >= 0:
                self._ui_queue.push_card_status(c_idx, None, "ripping")

            temp_out_path = os.path.join(
                out_folder, f".tmp_{Path(out_path).stem}_{int(time.time() * 1000)}{Path(out_path).suffix}"
            )
            if os.path.exists(temp_out_path):
                try:
                    os.remove(temp_out_path)
                except Exception:
                    pass

            if item_type == "video" and fmt == "DAT" and mode in ("video", "both"):
                try:
                    src_path = video["path"]
                    chunk_size = 1024 * 1024
                    file_cancelled = False
                    dat_timed_out = False
                    src_size = os.path.getsize(src_path)
                    video_dur = video.get("duration", 0)
                    bytes_copied = 0
                    chunk_queue: queue.Queue = queue.Queue(maxsize=8)
                    stop_reader = threading.Event()

                    def dat_reader():
                        try:
                            with open(src_path, "rb") as fsrc:
                                while not stop_reader.is_set():
                                    buf = fsrc.read(chunk_size)
                                    if not buf:
                                        chunk_queue.put(None)
                                        break
                                    chunk_queue.put(buf)
                        except Exception as read_ex:
                            chunk_queue.put(read_ex)

                    threading.Thread(target=dat_reader, daemon=True).start()
                    last_heartbeat = time.time()
                    with open(temp_out_path, "wb") as fdst:
                        while True:
                            if self._cancel_requested:
                                stop_reader.set()
                                file_cancelled = True
                                break
                            try:
                                chunk = chunk_queue.get(timeout=0.2)
                            except queue.Empty:
                                if time.time() - last_heartbeat > DISC_READ_TIMEOUT_SECONDS:
                                    stop_reader.set()
                                    dat_timed_out = True
                                    was_timed_out = True
                                    self._ui_queue.push_log(
                                        t("log.read_timeout").format(name=video["filename"], timeout=int(DISC_READ_TIMEOUT_SECONDS)),
                                        "warning",
                                    )
                                    break
                                continue
                            if chunk is None:
                                break
                            if isinstance(chunk, Exception):
                                raise chunk
                            last_heartbeat = time.time()
                            fdst.write(chunk)
                            bytes_copied += len(chunk)
                            if src_size > 0 and total_duration > 0:
                                overall = (completed_duration + (bytes_copied / src_size) * video_dur) / total_duration * 100.0
                                self._ui_queue.push_progress({
                                    "pct": min(99.9, overall),
                                    "meta_text": f"[Raw DAT]  Elapsed {format_eta(time.time() - batch_t0)}",
                                })

                    if file_cancelled or self._cancel_requested:
                        was_cancelled = True
                        if os.path.exists(temp_out_path):
                            try:
                                os.remove(temp_out_path)
                            except Exception:
                                pass
                        break

                    if dat_timed_out:
                        errors += 1
                        if os.path.exists(temp_out_path) and os.path.getsize(temp_out_path) > 0:
                            os.replace(temp_out_path, out_path)
                            part_size = round(os.path.getsize(out_path) / 1024**2, 1)
                            self._ui_queue.push_log(t("log.saved_partial").format(name=out_name, size=part_size), "warning")
                        if c_idx >= 0:
                            self._ui_queue.push_card_status(c_idx, None, "error")
                        break

                    os.replace(temp_out_path, out_path)
                    size = round(os.path.getsize(out_path) / 1024**2, 1)
                    success += 1
                    completed_duration += video.get("duration", 0)
                    video["last_ripped_video_path"] = out_path
                    if c_idx >= 0:
                        self._ui_queue.push_card_status(c_idx, None, "done", output_path=out_path)
                    self._ui_queue.push_log(t("log.raw_dat_ok").format(name=out_name, size=size), "success")
                except Exception as e:
                    errors += 1
                    if os.path.exists(temp_out_path):
                        try:
                            os.remove(temp_out_path)
                        except Exception:
                            pass
                    if c_idx >= 0:
                        self._ui_queue.push_card_status(c_idx, None, "error")
                    self._ui_queue.push_log(t("log.copy_err").format(err=e), "error")
            else:
                if item_type == "video":
                    if fmt in ("MP4", "MOV"):
                        vcd_meta = {
                            "width": video.get("width", 352),
                            "height": video.get("height", 240),
                            "aspect_ratio": "4:3",
                        }
                        ffmpeg_args = dvd_engine._build_ffmpeg_mp4_codec_args(
                            ffmpeg_path=self._ffmpeg, title_dict=vcd_meta, resolved_audio=None,
                            use_1080p=use_1080p, deinterlace=deinterlace,
                            video_quality=video_quality, hw_encoder=hw_encoder,
                        )
                        fps_val = "cfr" if getattr(self.i18n, "fps_mode", "Passthrough").upper() == "CFR" else "passthrough"
                        ffmpeg_args = ["-fps_mode", fps_val] + ffmpeg_args
                    else:
                        ffmpeg_args = list(fmt_cfg["args"])
                    input_source = video["path"]
                else:
                    afmt_cfg = AUDIO_FORMATS.get(audio_fmt, AUDIO_FORMATS["MP3"])
                    ffmpeg_args = list(afmt_cfg["args"])
                    last_vid = video.get("last_ripped_video_path")
                    if last_vid and os.path.exists(last_vid) and not last_vid.lower().endswith(".dat") and audio_fmt != "WAV":
                        input_source = last_vid
                    else:
                        input_source = video["path"]

                cmd = [
                    self._ffmpeg, "-nostdin", "-err_detect", "ignore_err", "-fflags", "+discardcorrupt",
                    "-i", input_source, *ffmpeg_args, "-max_error_rate", "1.0", "-y", temp_out_path,
                ]
                try:
                    extra_flags = get_priority_creation_flag(self.i18n.priority)
                    proc = subprocess.Popen(
                        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                        encoding="utf-8", errors="replace", env=get_subprocess_env(),
                        **get_subprocess_kwargs(extra_flags=extra_flags),
                    )
                    self._current_proc = proc
                    set_process_priority(proc, priority_level=self.i18n.priority, low_io=True)

                    video_dur = video.get("duration", 0)
                    line_queue: queue.Queue = queue.Queue()

                    def read_stdout():
                        try:
                            for ln in iter(proc.stdout.readline, ""):
                                line_queue.put(ln)
                        except Exception:
                            pass
                        finally:
                            try:
                                proc.stdout.close()
                            except Exception:
                                pass
                            line_queue.put(None)

                    threading.Thread(target=read_stdout, daemon=True).start()

                    last_io_time = time.time()
                    last_progress_time = time.time()
                    last_seen_frame = -1
                    last_seen_secs = -1.0
                    last_seen_size_kb = -1
                    last_seen_fsize = -1
                    stall_warning_logged = False
                    proc_timed_out = False

                    while True:
                        if self._cancel_requested:
                            kill_process_tree(proc, force=True)
                            break

                        now = time.time()
                        if os.path.exists(temp_out_path):
                            try:
                                cur_fsize = os.path.getsize(temp_out_path)
                                if last_seen_fsize < 0:
                                    last_seen_fsize = cur_fsize
                                elif cur_fsize > last_seen_fsize + 32768:
                                    last_seen_fsize = cur_fsize
                                    last_progress_time = now
                                    stall_warning_logged = False
                            except Exception:
                                pass

                        io_stalled_secs = now - last_io_time
                        prog_stalled_secs = now - last_progress_time
                        stall_warn_threshold = min(15.0, max(0.1, DISC_READ_TIMEOUT_SECONDS * 0.5))
                        if prog_stalled_secs >= stall_warn_threshold and not stall_warning_logged:
                            stall_warning_logged = True
                            frame_info = f" at frame {last_seen_frame}" if last_seen_frame >= 0 else ""
                            self._ui_queue.push_log(
                                f"[Disc Read Notice] Processing paused{frame_info} on {video['filename']} ({int(prog_stalled_secs)}s without progress update)...",
                                "warning",
                            )

                        if io_stalled_secs > DISC_READ_TIMEOUT_SECONDS or prog_stalled_secs > DISC_READ_TIMEOUT_SECONDS:
                            proc_timed_out = True
                            was_timed_out = True
                            stalled_reason = f"stalled at frame {last_seen_frame}" if (last_seen_frame >= 0 and prog_stalled_secs > DISC_READ_TIMEOUT_SECONDS) else "no response"
                            self._ui_queue.push_log(
                                f"{t('log.read_timeout').format(name=video['filename'], timeout=int(DISC_READ_TIMEOUT_SECONDS))} ({stalled_reason})",
                                "warning",
                            )
                            terminate_and_kill(proc, graceful_timeout=GRACEFUL_TERMINATE_TIMEOUT)
                            break

                        try:
                            line = line_queue.get(timeout=0.2)
                        except queue.Empty:
                            if proc.poll() is not None:
                                break
                            continue

                        if line is None:
                            break
                        last_io_time = time.time()
                        line = line.strip()

                        fp = parse_ffmpeg_progress(line)
                        if fp:
                            prog_adv = False
                            if fp.frame is not None and fp.frame > last_seen_frame:
                                last_seen_frame = fp.frame
                                prog_adv = True
                            if fp.time_secs is not None and fp.time_secs > last_seen_secs + 0.05:
                                last_seen_secs = fp.time_secs
                                prog_adv = True
                            if fp.size_kb is not None and fp.size_kb > last_seen_size_kb + 32:
                                last_seen_size_kb = fp.size_kb
                                prog_adv = True
                            if prog_adv:
                                last_progress_time = time.time()
                                stall_warning_logged = False

                            if fp.time_secs is not None and video_dur > 0 and total_duration > 0:
                                file_prog = min(fp.time_secs, video_dur)
                                overall = min(99.9, (completed_duration + file_prog) / total_duration * 100.0)
                                elapsed = time.time() - batch_t0
                                speed_str = f"{fp.speed:.1f}x" if fp.speed else ""
                                eta_s = ""
                                if fp.speed and fp.speed > 0.01:
                                    rem_dur = max(0.0, total_duration - (completed_duration + file_prog))
                                    eta_s = f"ETA {format_eta(rem_dur / fp.speed)}"
                                meta = "  |  ".join(p for p in (f"[{engine_label}]", speed_str, f"Elapsed {format_eta(elapsed)}", eta_s) if p)
                                self._ui_queue.push_progress({"pct": overall, "meta_text": meta})
                        elif line and any(kw in line.lower() for kw in ("error", "corrupt", "invalid")):
                            self._ui_queue.push_log(line, "warning", is_noisy_error=True)

                    try:
                        proc.wait(timeout=2)
                    except Exception:
                        pass
                    self._current_proc = None

                    if self._cancel_requested:
                        was_cancelled = True
                        if os.path.exists(temp_out_path):
                            try:
                                os.remove(temp_out_path)
                            except Exception:
                                pass
                        break

                    if proc_timed_out:
                        if os.path.exists(temp_out_path) and os.path.getsize(temp_out_path) > 0:
                            os.replace(temp_out_path, out_path)
                            part_size = round(os.path.getsize(out_path) / 1024**2, 1)
                            self._ui_queue.push_log(t("log.saved_partial").format(name=out_name, size=part_size), "warning")
                        errors += 1
                        completed_duration += video.get("duration", 0)
                        if c_idx >= 0:
                            self._ui_queue.push_card_status(c_idx, None, "error")
                        break

                    if proc.returncode == 0 and os.path.exists(temp_out_path) and os.path.getsize(temp_out_path) > 0:
                        exp_fmt = audio_fmt if item_type == "audio" else fmt
                        is_val, val_msg = dvd_engine.validate_ripped_media(
                            ffprobe_path=self._ffprobe, file_path=temp_out_path,
                            is_audio_only=(item_type == "audio"), expected_format=exp_fmt,
                            expected_duration=video_dur, ffmpeg_path=self._ffmpeg,
                        )
                        if is_val:
                            os.replace(temp_out_path, out_path)
                            size = round(os.path.getsize(out_path) / 1024**2, 1)
                            success += 1
                            completed_duration += video.get("duration", 0)
                            if item_type == "video":
                                video["last_ripped_video_path"] = out_path
                            if c_idx >= 0:
                                self._ui_queue.push_card_status(c_idx, None, "done", output_path=out_path)
                            self._ui_queue.push_log(t("log.saved_ok").format(name=out_name, size=size), "success")
                        else:
                            try:
                                os.remove(temp_out_path)
                            except Exception:
                                pass
                            errors += 1
                            completed_duration += video.get("duration", 0)
                            if c_idx >= 0:
                                self._ui_queue.push_card_status(c_idx, None, "error", detail=val_msg)
                            self._ui_queue.push_log(f"{t('log.ffmpeg_err').format(name=display_name)} ({val_msg})", "error")
                    else:
                        if os.path.exists(temp_out_path):
                            try:
                                os.remove(temp_out_path)
                            except Exception:
                                pass
                        errors += 1
                        completed_duration += video.get("duration", 0)
                        if c_idx >= 0:
                            self._ui_queue.push_card_status(c_idx, None, "error")
                        self._ui_queue.push_log(t("log.ffmpeg_err").format(name=display_name), "error")
                except Exception as e:
                    if os.path.exists(temp_out_path):
                        try:
                            os.remove(temp_out_path)
                        except Exception:
                            pass
                    errors += 1
                    if c_idx >= 0:
                        self._ui_queue.push_card_status(c_idx, None, "error")
                    self._ui_queue.push_log(t("log.exc").format(err=e), "error")

        self.after(0, lambda: self._rip_done(
            total, success, errors, out_folder, cancelled=(was_cancelled or self._cancel_requested), timed_out=was_timed_out
        ))

    # ── DVD Unified Ripping Thread ──
    def _rip_dvd_unified_thread(
        self, title_jobs, chapter_jobs, out_folder, output_format, use_1080p=False,
        audio_only=False, audio_format="WAV", extract_both=False,
        create_title_folder=False, generate_timeline=False,
    ):
        card_idx_by_tnum = {int(v.get("title_number", idx + 1)): idx for idx, v in enumerate(self._videos)}
        jobs = []
        for t_item in title_jobs:
            t_base_name = t_item.get("filename") or t_item.get("name") or f"Title {t_item.get('title_number', 1):02d}"
            dur = float(t_item.get("duration", 0.0))
            if extract_both:
                jobs.append({"type": "title", "title": t_item, "chapter": None, "duration": dur, "name": f"{t_base_name} (Video)", "job_mode": "video"})
                jobs.append({"type": "title", "title": t_item, "chapter": None, "duration": dur, "name": f"{t_base_name} (Audio)", "job_mode": "audio"})
            else:
                jobs.append({"type": "title", "title": t_item, "chapter": None, "duration": dur, "name": t_base_name, "job_mode": "audio" if audio_only else "video"})

        for t_item, c_item in chapter_jobs:
            t_num = t_item.get("title_number", 1)
            c_num = c_item.get("chapter_number", 1)
            t_stem = t_item.get("custom_stem") or f"Title_{t_num:02d}"
            c_name = c_item.get("custom_stem") or c_item.get("name") or f"Chapter {c_num:02d}"
            ch_base = f"{t_stem} - {c_name}"
            dur = float(c_item.get("duration", 0.0))
            if dur <= 0.0:
                s_t, e_t = float(c_item.get("start_time", 0.0)), float(c_item.get("end_time", 0.0))
                if e_t > s_t:
                    dur = e_t - s_t
            if extract_both:
                jobs.append({"type": "chapter", "title": t_item, "chapter": c_item, "duration": dur, "name": f"{ch_base} (Video)", "job_mode": "video"})
                jobs.append({"type": "chapter", "title": t_item, "chapter": c_item, "duration": dur, "name": f"{ch_base} (Audio)", "job_mode": "audio"})
            else:
                jobs.append({"type": "chapter", "title": t_item, "chapter": c_item, "duration": dur, "name": ch_base, "job_mode": "audio" if audio_only else "video"})

        jobs.sort(key=lambda j: (
            int(j["title"].get("title_number", 1)),
            0 if j["type"] == "title" else int(j["chapter"].get("chapter_number", 1)),
            0 if j.get("job_mode") == "video" else 1,
        ))

        total = len(jobs)
        success = 0
        errors = 0
        was_cancelled = False
        was_timed_out = False
        ripped_timeline_titles = set()
        created_folders = set()
        try:
            os.makedirs(out_folder, exist_ok=True)
        except Exception:
            pass

        job_durations = []
        for j in jobs:
            d = float(j.get("duration", 0.0))
            if d <= 0.0 and j.get("chapter"):
                c = j["chapter"]
                st, et = float(c.get("start_time", 0.0)), float(c.get("end_time", 0.0))
                if et > st:
                    d = et - st
            if d <= 0.0 and j.get("title"):
                t_obj = j["title"]
                td = float(t_obj.get("duration", 0.0))
                if td > 0.0:
                    d = (td / max(1, int(t_obj.get("chapter_count", 1)))) if j.get("type") == "chapter" else td
            job_durations.append(max(0.0, d))

        valid_durs = [d for d in job_durations if d > 0.0]
        fallback_dur = (sum(valid_durs) / len(valid_durs)) if valid_durs else 1.0
        effective_durations = [d if d > 0.0 else fallback_dur for d in job_durations]
        total_eff_dur = sum(effective_durations) if effective_durations else 1.0
        job_spans = []
        acc_dur = 0.0
        for idx, d in enumerate(effective_durations):
            sp = (acc_dur / total_eff_dur) * 100.0
            acc_dur += d
            ep = 100.0 if idx == len(effective_durations) - 1 else (acc_dur / total_eff_dur) * 100.0
            job_spans.append((sp, ep))

        overall_progress_max = 0.0
        dvd_source = self._vcd_path.get().strip()
        if not dvd_source and jobs:
            first_t = jobs[0]["title"]
            vobs = first_t.get("vob_files", [])
            dvd_source = str(Path(vobs[0]).parent) if vobs else (str(Path(first_t["path"]).parent) if first_t.get("path") else "")

        dvd_insp = dvd_engine.inspect_dvd_source(dvd_source)
        if dvd_source and not dvd_insp.is_accessible:
            self._ui_queue.push_log(f"DVD source warning: {dvd_insp.error_message}", "warning")

        has_potential_hb_job = any(job.get("job_mode") != "audio" and not audio_only and output_format == "MP4" for job in jobs)
        hb_val_res = None
        hb_disabled_globally = False
        if bool(self._handbrake) and os.path.isfile(self._handbrake) and has_potential_hb_job and dvd_source:
            hb_val_res = dvd_engine.validate_handbrake_source(self._handbrake, dvd_source)
            if not hb_val_res.success:
                hb_disabled_globally = True
                if hb_val_res.error_category == "zero_titles_found":
                    self._ui_queue.push_log("HandBrakeCLI scan found 0 valid title(s) on DVD source. Using FFmpeg for extraction.", "info")
                else:
                    self._ui_queue.push_log(f"HandBrakeCLI pre-flight validation failed ({hb_val_res.error_message or 'scan failed'}). Using FFmpeg for extraction.", "info")
            else:
                self._ui_queue.push_log(f"HandBrakeCLI validated ({hb_val_res.title_count} titles found using '{hb_val_res.working_source_path}').", "info")

        self._last_dvd_progress = 0.0
        deinterlace = getattr(i18n, "deinterlace", "auto")
        video_quality = getattr(i18n, "video_quality", "high")
        hw_encoder = getattr(i18n, "hw_encoder", "cpu")
        overwrite_policy = getattr(i18n, "overwrite_policy", "rename")
        sub_mode = self._subtitle_mode.get() if hasattr(self, "_subtitle_mode") else "none"
        batch_t0 = time.time()

        def _push_dvd_prog(p: float, status_text: Optional[str] = None, meta_text: Optional[str] = None, lp: Optional[str] = None, log_it: bool = False):
            safe_p = max(getattr(self, "_last_dvd_progress", 0.0), p)
            self._last_dvd_progress = safe_p
            payload: Dict[str, Any] = {"pct": safe_p}
            if status_text is not None:
                payload["status_text"] = status_text
            if meta_text is not None:
                payload["meta_text"] = meta_text
            self._ui_queue.push_progress(payload)
            if log_it and lp:
                self._ui_queue.push_log(lp, "info")

        def can_fallback_for_job(title_item, chapter_item):
            if chapter_item:
                return dvd_engine.can_ffmpeg_rip_chapter(self._ffmpeg, dvd_source, title_item, chapter_item)
            return dvd_engine.can_ffmpeg_rip_title(self._ffmpeg, dvd_source, title_item)

        for i, job in enumerate(jobs):
            j_type = job["type"]
            t_item = job["title"]
            c_item = job["chapter"]
            job_name = job["name"]
            j_dur = float(job.get("duration", 0.0))
            job_start_pct, job_end_pct = job_spans[i]
            job_span_pct = max(0.0, job_end_pct - job_start_pct)
            job_eff_dur = effective_durations[i]
            in_job_prog_max = 0.0

            title_num = int(t_item.get("title_number", 1))
            card_idx = card_idx_by_tnum.get(title_num, -1)
            ch_badge_num = int(c_item.get("chapter_number", 1)) if (j_type == "chapter" and c_item) else None

            if create_title_folder:
                raw_title_name = t_item.get("custom_stem") or re.sub(r"\s*\(Main Feature\)", "", t_item.get("filename", "")).strip() or f"Title {title_num:02d}"
                job_out_dir = os.path.normpath(os.path.abspath(os.path.join(out_folder, sanitize_filename(raw_title_name, fallback=f"Title_{title_num:02d}"))))
                try:
                    os.makedirs(job_out_dir, exist_ok=True)
                except Exception:
                    pass
                created_folders.add(job_out_dir)
            else:
                job_out_dir = os.path.normpath(os.path.abspath(out_folder))

            if self._cancel_requested:
                was_cancelled = True
                break

            overall_progress_max = max(overall_progress_max, job_start_pct)
            _push_dvd_prog(overall_progress_max, status_text=t("content.rip_prog_proc").format(idx=i + 1, total=total, name=job_name))

            j_mode = job.get("job_mode", "audio" if audio_only else "video")
            is_job_audio = (j_mode == "audio")

            # Pre-flight chapter timing check
            if j_type == "chapter" and c_item is not None:
                c_dur = float(c_item.get("duration", 0.0))
                if c_dur <= 0.0 and float(c_item.get("end_time", 0.0)) > float(c_item.get("start_time", 0.0)):
                    c_dur = float(c_item["end_time"]) - float(c_item["start_time"])
                if c_dur <= 0.0 or not bool(c_item.get("is_valid_timing", True)):
                    errors += 1
                    overall_progress_max = max(overall_progress_max, job_end_pct)
                    err_msg = f"DVD chapter timing could not be verified. Extraction skipped: Title {title_num}, Chapter {ch_badge_num} ({c_item.get('timing_error') or f'duration is {c_dur:.2f}s'})"
                    self._ui_queue.push_log(err_msg, "error")
                    _push_dvd_prog(overall_progress_max)
                    if card_idx >= 0:
                        self._ui_queue.push_card_status(card_idx, ch_badge_num, "error")
                    continue

            raw_tracks = t_item.get("audio_tracks", [])
            selected_track_id = self._dvd_selected_audio_tracks.get(title_num)
            chosen_track = None
            if selected_track_id:
                for trk in raw_tracks:
                    t_id = trk.track_id if isinstance(trk, dvd_engine.DVDAudioTrack) else trk.get("track_id")
                    if t_id == selected_track_id:
                        chosen_track = trk.to_dict() if isinstance(trk, dvd_engine.DVDAudioTrack) else trk
                        break
                if not chosen_track:
                    errors += 1
                    overall_progress_max = max(overall_progress_max, job_end_pct)
                    self._ui_queue.push_log(f"Requested audio track '{selected_track_id}' not found for Title {title_num}.", "error")
                    _push_dvd_prog(overall_progress_max)
                    if card_idx >= 0:
                        self._ui_queue.push_card_status(card_idx, ch_badge_num, "error")
                    continue
            elif raw_tracks:
                first_trk = raw_tracks[0]
                chosen_track = first_trk.to_dict() if isinstance(first_trk, dvd_engine.DVDAudioTrack) else first_trk

            if is_job_audio and not chosen_track:
                errors += 1
                overall_progress_max = max(overall_progress_max, job_end_pct)
                self._ui_queue.push_log(f"No audio track available for Title {title_num}.", "error")
                _push_dvd_prog(overall_progress_max)
                if card_idx >= 0:
                    self._ui_queue.push_card_status(card_idx, ch_badge_num, "error")
                continue

            custom_audio_filename = None
            if is_job_audio and extract_both:
                target_ext = ".wav" if audio_format == "WAV" else ".mp3"
                if chosen_track:
                    lang_name = (chosen_track.get("lang_name") or chosen_track.get("raw_lang_name") or "").strip()
                    lang_code = (chosen_track.get("lang") or chosen_track.get("lang_code") or "").strip().lower()
                    trk_num = chosen_track.get("track_number") or chosen_track.get("hb_track_index", 1)
                    if lang_name and lang_name.lower() not in ("unknown", "unknown language", "und", ""):
                        audio_tag = f"{lang_name} Audio"
                    elif lang_code and lang_code not in ("und", "unknown", "qaa", ""):
                        audio_tag = f"{lang_code.upper()} Audio"
                    else:
                        audio_tag = f"Audio Track {trk_num}"
                else:
                    audio_tag = "Audio"
                t_stem = t_item.get("custom_stem") or f"Title_{title_num:02d}"
                if j_type == "title":
                    custom_audio_filename = f"{t_stem} - {audio_tag}{target_ext}"
                else:
                    c_tag = sanitize_filename(c_item.get("custom_stem") or c_item.get("name") or f"Chapter {ch_badge_num:02d}", fallback=f"Chapter_{ch_badge_num:02d}")
                    custom_audio_filename = f"{t_stem} - {c_tag} - {audio_tag}{target_ext}"

            sub_track = None
            if not is_job_audio and sub_mode != "none":
                sub_track = self._dvd_selected_subtitles.get(title_num)

            can_use_hb = (
                bool(self._handbrake) and os.path.isfile(self._handbrake) and not is_job_audio
                and output_format == "MP4" and not hb_disabled_globally
                and (hb_val_res is not None and hb_val_res.success)
            )
            if can_use_hb:
                map_ok, _, _, _, map_err = dvd_engine.resolve_handbrake_job_mapping(hb_val_res, t_item, c_item, chosen_track)
                if not map_ok:
                    can_use_hb = False
                    self._ui_queue.push_log(f"HandBrake title/chapter mapping unavailable for {job_name} ({map_err}). Using FFmpeg fallback.", "info")

            run_with_engine = "handbrake" if can_use_hb else "ffmpeg"
            force_vob_concat = False
            job_done = False
            hb_failure_info = None

            while not job_done:
                temp_concat = None
                out_path = None
                cmd = None
                is_hb = (run_with_engine == "handbrake")

                try:
                    if is_hb:
                        cmd, out_path = dvd_engine.prepare_dvd_handbrake_rip_job(
                            handbrake_path=self._handbrake, dvd_source=dvd_source, title_dict=t_item,
                            chapter_dict=c_item, out_dir=job_out_dir, use_1080p=use_1080p,
                            audio_track=chosen_track, val_res=hb_val_res,
                            fps_mode=getattr(self.i18n, "fps_mode", "Passthrough"),
                            deinterlace=deinterlace, video_quality=video_quality,
                            hw_encoder=hw_encoder, overwrite_policy=overwrite_policy,
                            subtitle_track=sub_track, subtitle_mode=sub_mode,
                        )
                    else:
                        cand_vid = None
                        if is_job_audio and extract_both and audio_format != "WAV":
                            # WAV always rips directly from original DVD source for true lossless 48kHz PCM
                            cand_vid = (c_item.get("last_ripped_video_path") if c_item else None) or t_item.get("last_ripped_video_path")

                        if cand_vid and os.path.isfile(cand_vid) and os.path.getsize(cand_vid) > 0:
                            cmd, out_path = dvd_engine.prepare_dvd_audio_from_video_job(
                                ffmpeg_path=self._ffmpeg, local_video_path=cand_vid, title_dict=t_item,
                                chapter_dict=c_item, out_dir=job_out_dir, audio_format=audio_format,
                                audio_track=chosen_track, custom_output_filename=custom_audio_filename,
                                overwrite_policy=overwrite_policy,
                            )
                        elif j_type == "title":
                            cmd, out_path, temp_concat = dvd_engine.prepare_dvd_rip_job(
                                ffmpeg_path=self._ffmpeg, dvd_source=dvd_source, title_dict=t_item,
                                out_dir=job_out_dir, output_format=output_format, use_1080p=use_1080p,
                                audio_only=is_job_audio, audio_format=audio_format, audio_track=chosen_track,
                                custom_output_filename=custom_audio_filename,
                                fps_mode=getattr(self.i18n, "fps_mode", "Passthrough"),
                                force_vob_concat=force_vob_concat, deinterlace=deinterlace,
                                video_quality=video_quality, hw_encoder=hw_encoder,
                                overwrite_policy=overwrite_policy, subtitle_track=sub_track, subtitle_mode=sub_mode,
                            )
                        else:
                            cmd, out_path, temp_concat = dvd_engine.prepare_dvd_chapter_rip_job(
                                ffmpeg_path=self._ffmpeg, dvd_source=dvd_source, title_dict=t_item,
                                chapter_dict=c_item, out_dir=job_out_dir, output_format=output_format,
                                use_1080p=use_1080p, audio_only=is_job_audio, audio_format=audio_format,
                                audio_track=chosen_track, custom_output_filename=custom_audio_filename,
                                fps_mode=getattr(self.i18n, "fps_mode", "Passthrough"),
                                force_vob_concat=force_vob_concat, deinterlace=deinterlace,
                                video_quality=video_quality, hw_encoder=hw_encoder,
                                overwrite_policy=overwrite_policy, subtitle_track=sub_track, subtitle_mode=sub_mode,
                            )
                except Exception as prep_ex:
                    prep_str = str(prep_ex)
                    if is_hb and self._ffmpeg and "could not be verified" not in prep_str and "too short" not in prep_str:
                        hb_failure_info = f"HandBrake prep failed ({prep_ex})"
                        self._ui_queue.push_log(f"HandBrake prep failed ({prep_str}), falling back to FFmpeg...", "warning")
                        run_with_engine = "ffmpeg"
                        continue
                    errors += 1
                    overall_progress_max = max(overall_progress_max, job_end_pct)
                    err_msg = t("log.exc").format(err=prep_str) + (f" | [HandBrake failure]: {hb_failure_info}" if hb_failure_info else "")
                    self._ui_queue.push_log(err_msg, "error")
                    _push_dvd_prog(overall_progress_max)
                    if card_idx >= 0:
                        self._ui_queue.push_card_status(card_idx, ch_badge_num, "error")
                    break

                out_path = os.path.normpath(os.path.abspath(out_path))
                out_basename = os.path.basename(out_path)

                # Overwrite Policy: skip if file already exists
                if (overwrite_policy or "rename").lower() == "skip" and os.path.isfile(out_path) and os.path.getsize(out_path) > 0:
                    if temp_concat and os.path.exists(temp_concat):
                        try:
                            os.remove(temp_concat)
                        except Exception:
                            pass
                    self._ui_queue.push_log(t("log.skipped_existing").format(name=out_basename), "info")
                    overall_progress_max = max(overall_progress_max, job_end_pct)
                    _push_dvd_prog(overall_progress_max)
                    if card_idx >= 0:
                        self._ui_queue.push_card_status(card_idx, ch_badge_num, "skipped", output_path=out_path)
                    job_done = True
                    break

                if card_idx >= 0:
                    self._ui_queue.push_card_status(card_idx, ch_badge_num, "ripping")

                target_final_path = out_path
                target_final_dir = os.path.dirname(target_final_path)
                os.makedirs(target_final_dir, exist_ok=True)
                temp_out_path = os.path.normpath(os.path.abspath(os.path.join(
                    target_final_dir, f".tmp_{Path(target_final_path).stem}_{int(time.time() * 1000)}{Path(target_final_path).suffix}"
                )))
                if os.path.exists(temp_out_path):
                    try:
                        os.remove(temp_out_path)
                    except Exception:
                        pass

                norm_out_lower = out_path.lower()
                cmd = [temp_out_path if (arg is not None and os.path.normpath(os.path.abspath(str(arg))).lower() == norm_out_lower) else arg for arg in cmd if arg is not None]
                cmd = [str(arg) for arg in cmd]
                if temp_out_path not in cmd:
                    if is_hb:
                        for idx_a, a in enumerate(cmd):
                            if a == "-o" and idx_a + 1 < len(cmd):
                                cmd[idx_a + 1] = temp_out_path
                                break
                    elif cmd:
                        cmd[-1] = temp_out_path

                engine_tag = "HandBrakeCLI" if is_hb else "FFmpeg"
                hw_badge = f" · {hw_encoder.upper()}" if (not is_job_audio and hw_encoder != "cpu") else ""
                engine_badge = f"[{engine_tag}{hw_badge}]"
                trk_desc = chosen_track.get("display_label", "") if chosen_track else ""
                trk_info = f" [{trk_desc}]" if trk_desc else ""
                cmd_str = subprocess.list2cmdline(cmd) if cmd else ""
                if j_type == "chapter" and c_item:
                    c_num = c_item.get("chapter_number", 1)
                    s_t, d_t = float(c_item.get("start_time", 0.0)), float(c_item.get("duration", 0.0))
                    e_t = float(c_item.get("end_time", s_t + d_t))
                    self._ui_queue.push_log(
                        f"[{engine_tag}] [Title {title_num} Ch.{c_num} | Start: {s_t:.1f}s, End: {e_t:.1f}s, Expected: {d_t:.1f}s] {t('log.extracting').format(name=job_name, out=out_basename)}{trk_info} | Command: {cmd_str}",
                        "info",
                    )
                else:
                    self._ui_queue.push_log(
                        f"[{engine_tag}] {t('log.extracting').format(name=job_name, out=out_basename)}{trk_info} | Command: {cmd_str}",
                        "info",
                    )

                proc_timed_out = False
                ffmpeg_init_secs = None
                ffmpeg_base_secs = 0.0
                ffmpeg_last_raw_secs = 0.0
                is_finalizing_or_muxing = False

                try:
                    extra_flags = get_priority_creation_flag(self.i18n.priority)
                    proc = subprocess.Popen(
                        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                        encoding="utf-8", errors="replace", env=get_subprocess_env(),
                        **get_subprocess_kwargs(extra_flags=extra_flags),
                    )
                    self._current_proc = proc
                    set_process_priority(proc, priority_level=self.i18n.priority, low_io=(not is_job_audio))

                    line_queue: queue.Queue = queue.Queue()
                    output_tail: collections.deque = collections.deque(maxlen=25)

                    def read_stdout():
                        try:
                            for ln in iter(proc.stdout.readline, ""):
                                line_queue.put(ln)
                        except Exception:
                            pass
                        finally:
                            try:
                                proc.stdout.close()
                            except Exception:
                                pass
                            line_queue.put(None)

                    reader_t = threading.Thread(target=read_stdout, daemon=True)
                    reader_t.start()

                    last_io_time = time.time()
                    last_progress_time = time.time()
                    last_seen_frame = -1
                    last_seen_raw_secs = -1.0
                    last_seen_size_kb = -1
                    last_seen_hb_pct = -1.0
                    last_seen_hb_task = -1
                    last_seen_fsize = -1
                    stall_warning_logged = False
                    stall_warn_threshold = min(15.0, max(0.1, DISC_READ_TIMEOUT_SECONDS * 0.5))

                    while True:
                        if self._cancel_requested:
                            kill_process_tree(proc, force=True)
                            break

                        now = time.time()
                        active_out_file = temp_out_path if os.path.exists(temp_out_path) else (target_final_path if os.path.exists(target_final_path) else None)
                        if active_out_file:
                            try:
                                cur_fsize = os.path.getsize(active_out_file)
                                if last_seen_fsize < 0:
                                    last_seen_fsize = cur_fsize
                                elif cur_fsize > last_seen_fsize + 32768:
                                    last_seen_fsize = cur_fsize
                                    last_progress_time = now
                                    stall_warning_logged = False
                            except Exception:
                                pass

                        io_stalled_secs = now - last_io_time
                        prog_stalled_secs = now - last_progress_time
                        effective_timeout = 180.0 if is_finalizing_or_muxing else DISC_READ_TIMEOUT_SECONDS

                        if prog_stalled_secs >= stall_warn_threshold and not stall_warning_logged and not is_finalizing_or_muxing:
                            stall_warning_logged = True
                            frame_info = f" at frame {last_seen_frame}" if last_seen_frame >= 0 else ""
                            self._ui_queue.push_log(
                                f"[Disc Read Notice] Processing paused{frame_info} on {job_name} ({int(prog_stalled_secs)}s without progress update)...",
                                "warning",
                            )

                        if io_stalled_secs > effective_timeout or prog_stalled_secs > effective_timeout:
                            proc_timed_out = True
                            stalled_reason = f"stalled at frame {last_seen_frame}" if (last_seen_frame >= 0 and prog_stalled_secs > effective_timeout) else "no response"
                            self._ui_queue.push_log(
                                f"{t('log.read_timeout').format(name=job_name, timeout=int(effective_timeout))} ({stalled_reason})",
                                "warning",
                            )
                            terminate_and_kill(proc, graceful_timeout=GRACEFUL_TERMINATE_TIMEOUT)
                            break

                        try:
                            line = line_queue.get(timeout=0.2)
                        except queue.Empty:
                            if proc.poll() is not None:
                                while not line_queue.empty():
                                    rem = line_queue.get_nowait()
                                    if rem is None:
                                        break
                                    if rem.strip():
                                        output_tail.append(rem.strip())
                                break
                            continue

                        if line is None:
                            break
                        last_io_time = time.time()
                        line = line.strip()
                        if line:
                            output_tail.append(line)

                        if is_hb:
                            hbp = parse_handbrake_progress(line)
                            if hbp:
                                if hbp.task_idx > last_seen_hb_task or hbp.pct > last_seen_hb_pct + 0.01:
                                    last_progress_time = time.time()
                                    last_seen_hb_task = hbp.task_idx
                                    last_seen_hb_pct = hbp.pct
                                    stall_warning_logged = False

                                task_frac = max(0.0, min(1.0, ((hbp.task_idx - 1) + (hbp.pct / 100.0)) / hbp.task_total))
                                in_job_prog_max = max(in_job_prog_max, task_frac)
                                if task_frac >= 0.99 and not is_finalizing_or_muxing:
                                    is_finalizing_or_muxing = True
                                    last_progress_time = time.time()
                                    stall_warning_logged = False
                                    self._ui_queue.push_log(f"[HandBrakeCLI] Finalizing and muxing media container for {job_name}...", "info")

                                overall = min(99.9, max(overall_progress_max, job_start_pct + (in_job_prog_max * job_span_pct)))
                                overall_progress_max = overall
                                fps_s = f"{hbp.fps:.1f} fps" if hbp.fps else ""
                                eta_f = format_hb_eta(hbp.eta_str) if hbp.eta_str else ""
                                meta = "  |  ".join(p for p in (engine_badge, fps_s, f"Elapsed {format_eta(time.time() - batch_t0)}", f"ETA {eta_f}" if eta_f else "") if p)
                                _push_dvd_prog(overall, meta_text=meta)
                            elif any(mk in line.lower() for mk in ("muxing", "mux:", "finished work", "work result", "encode done")):
                                is_finalizing_or_muxing = True
                                last_progress_time = time.time()
                                stall_warning_logged = False
                            elif any(ek in line.lower() for ek in ("error", "corrupt", "invalid")):
                                ll = line.lower()
                                is_bdmv = any(b in ll for b in ("bdmv\\index.bdmv", "bdmv/index.bdmv", "bdmv\\backup", "bdmv/backup"))
                                is_zero = bool(re.search(r"\b0\s+(?:decoder\s+)?errors?\b", ll))
                                if not is_bdmv and not is_zero:
                                    self._ui_queue.push_log(line, "warning", is_noisy_error=True)
                        else:
                            fp = parse_ffmpeg_progress(line)
                            if fp:
                                prog_adv = False
                                if fp.frame is not None and fp.frame > last_seen_frame:
                                    last_seen_frame = fp.frame
                                    prog_adv = True
                                if fp.time_secs is not None and fp.time_secs > last_seen_raw_secs + 0.05:
                                    last_seen_raw_secs = fp.time_secs
                                    prog_adv = True
                                if fp.size_kb is not None and fp.size_kb > last_seen_size_kb + 32:
                                    last_seen_size_kb = fp.size_kb
                                    prog_adv = True
                                if prog_adv:
                                    last_progress_time = time.time()
                                    stall_warning_logged = False

                                if fp.time_secs is not None and job_eff_dur > 0:
                                    raw_secs = fp.time_secs
                                    if ffmpeg_init_secs is None:
                                        ffmpeg_init_secs = raw_secs if (raw_secs >= job_eff_dur or raw_secs > 5.0) else 0.0
                                        ffmpeg_last_raw_secs = raw_secs
                                    if raw_secs < ffmpeg_last_raw_secs - 2.0:
                                        ffmpeg_base_secs += max(0.0, ffmpeg_last_raw_secs - ffmpeg_init_secs)
                                        ffmpeg_init_secs = raw_secs
                                        ffmpeg_last_raw_secs = raw_secs
                                    else:
                                        ffmpeg_last_raw_secs = max(ffmpeg_last_raw_secs, raw_secs)

                                    total_job_elapsed = ffmpeg_base_secs + max(0.0, raw_secs - ffmpeg_init_secs)
                                    in_job_prog_max = max(in_job_prog_max, min(1.0, total_job_elapsed / job_eff_dur))
                                    overall = min(99.9, max(overall_progress_max, job_start_pct + (in_job_prog_max * job_span_pct)))
                                    overall_progress_max = overall
                                    spd_s = f"{fp.speed:.1f}x" if fp.speed else ""
                                    eta_s = f"ETA {format_eta(max(0.0, job_eff_dur - total_job_elapsed) / fp.speed)}" if (fp.speed and fp.speed > 0.01) else ""
                                    meta = "  |  ".join(p for p in (engine_badge, spd_s, f"Elapsed {format_eta(time.time() - batch_t0)}", eta_s) if p)
                                    _push_dvd_prog(overall, meta_text=meta)
                            elif any(ek in line.lower() for ek in ("error", "corrupt", "invalid")):
                                self._ui_queue.push_log(line, "warning", is_noisy_error=True)

                    try:
                        proc.wait(timeout=60)
                    except subprocess.TimeoutExpired:
                        terminate_and_kill(proc, graceful_timeout=GRACEFUL_TERMINATE_TIMEOUT)
                    except Exception:
                        pass
                    try:
                        reader_t.join(timeout=5)
                    except Exception:
                        pass
                    self._current_proc = None

                    if temp_concat and os.path.exists(temp_concat):
                        try:
                            os.remove(temp_concat)
                        except Exception:
                            pass

                    if self._cancel_requested:
                        was_cancelled = True
                        if temp_out_path and os.path.exists(temp_out_path):
                            try:
                                os.remove(temp_out_path)
                            except Exception:
                                pass
                        break

                    clean_tail = [
                        l for l in output_tail
                        if not any(b in l.lower() for b in ("bdmv\\index.bdmv", "bdmv/index.bdmv", "bdmv\\backup", "bdmv/backup"))
                    ]
                    tail_snippet = " ; ".join(clean_tail[-3:]) if clean_tail else f"Exit code {proc.returncode}"

                    if proc_timed_out:
                        if temp_out_path and os.path.exists(temp_out_path):
                            try:
                                os.remove(temp_out_path)
                            except Exception:
                                pass
                        can_fb, fb_reason = can_fallback_for_job(t_item, c_item)
                        if is_hb and not self._cancel_requested and can_fb:
                            hb_disabled_globally = True
                            hb_cmd_str = subprocess.list2cmdline(cmd) if cmd else ""
                            hb_failure_info = f"HandBrakeCLI stalled/timed out after {int(effective_timeout)}s | Command: {hb_cmd_str}"
                            self._ui_queue.push_log(f"HandBrakeCLI stalled on {job_name} (no progress for {int(effective_timeout)}s). Falling back to FFmpeg...", "warning")
                            run_with_engine = "ffmpeg"
                            continue
                        if not is_hb and not self._cancel_requested and not force_vob_concat and cmd and "-f" in cmd and "dvdvideo" in cmd:
                            self._ui_queue.push_log(f"FFmpeg dvdvideo demuxer timed out for {job_name} ({tail_snippet}); retrying with direct VOB concat fallback...", "warning")
                            force_vob_concat = True
                            continue

                        was_timed_out = True
                        errors += 1
                        overall_progress_max = max(overall_progress_max, job_end_pct)
                        _push_dvd_prog(overall_progress_max)
                        if card_idx >= 0:
                            self._ui_queue.push_card_status(card_idx, ch_badge_num, "error")
                        job_done = True
                        break

                    is_crash, rc_hex, rc_desc = dvd_engine.format_exit_code_info(proc.returncode)
                    if is_crash:
                        self._ui_queue.push_log(f"[{engine_tag}] Process terminated abnormally with exit code {proc.returncode} ({rc_hex}: {rc_desc})", "warning")
                    else:
                        self._ui_queue.push_log(f"[{engine_tag}] Process finished with exit code {proc.returncode}", "info")

                    candidate_to_validate = None
                    needs_promotion = False
                    if temp_out_path and os.path.exists(temp_out_path) and os.path.getsize(temp_out_path) > 0:
                        candidate_to_validate = temp_out_path
                        needs_promotion = True
                    elif target_final_path and os.path.exists(target_final_path) and os.path.getsize(target_final_path) > 0:
                        candidate_to_validate = target_final_path

                    allow_post_crash = (
                        proc.returncode != 0
                        and (is_finalizing_or_muxing or in_job_prog_max >= 0.98 or is_crash)
                        and candidate_to_validate is not None
                    )
                    should_validate = (proc.returncode == 0 and candidate_to_validate is not None) or allow_post_crash

                    if should_validate:
                        _push_dvd_prog(overall_progress_max, status_text=f"Validating output media ({out_basename})...")
                        expected_fmt = audio_format if is_job_audio else output_format
                        is_valid, val_msg = dvd_engine.validate_ripped_media(
                            ffprobe_path=self._ffprobe, file_path=candidate_to_validate,
                            is_audio_only=is_job_audio, expected_format=expected_fmt,
                            selected_audio_track=chosen_track, expected_duration=j_dur, ffmpeg_path=self._ffmpeg,
                        )
                        if is_valid:
                            if proc.returncode != 0:
                                self._ui_queue.push_log(f"[{engine_tag} Recovery Notice] Output media for {job_name} passed complete validation despite exit code {proc.returncode}.", "warning")
                            else:
                                self._ui_queue.push_log(f"[{engine_tag}] {val_msg}", "info")

                            if needs_promotion:
                                try:
                                    if os.path.exists(target_final_path) and target_final_path != candidate_to_validate:
                                        os.remove(target_final_path)
                                    os.replace(candidate_to_validate, target_final_path)
                                except Exception:
                                    try:
                                        shutil.move(candidate_to_validate, target_final_path)
                                    except Exception:
                                        pass

                            size = round(os.path.getsize(target_final_path) / 1024**2, 1)
                            success += 1
                            if not is_job_audio:
                                (c_item if j_type == "chapter" and c_item else t_item)["last_ripped_video_path"] = target_final_path
                            overall_progress_max = max(overall_progress_max, job_end_pct)
                            _push_dvd_prog(overall_progress_max)
                            self._ui_queue.push_log(t("log.saved_ok").format(name=out_basename, size=size), "success")
                            if card_idx >= 0:
                                self._ui_queue.push_card_status(card_idx, ch_badge_num, "done", output_path=target_final_path)
                            job_done = True

                            if generate_timeline and j_type == "title":
                                t_key = t_item.get("title_number", i + 1)
                                if t_key not in ripped_timeline_titles:
                                    ripped_timeline_titles.add(t_key)
                                    self._generate_dvd_timeline_file(target_final_path, out_basename)
                        else:
                            if candidate_to_validate and candidate_to_validate != target_final_path and os.path.exists(candidate_to_validate):
                                try:
                                    os.remove(candidate_to_validate)
                                except Exception:
                                    pass
                            self._ui_queue.push_log(
                                f"[{engine_tag}] Output media failed validation: {val_msg}" if proc.returncode != 0 else val_msg,
                                "warning",
                            )
                            can_fb, fb_reason = can_fallback_for_job(t_item, c_item)
                            if is_hb and not self._cancel_requested and can_fb:
                                hb_disabled_globally = True
                                hb_failure_info = f"Validation failed ({val_msg})"
                                self._ui_queue.push_log(f"HandBrake validation failed for {job_name}. Falling back to FFmpeg...", "warning")
                                run_with_engine = "ffmpeg"
                                continue
                            if not is_hb and not self._cancel_requested and not force_vob_concat and cmd and "-f" in cmd and "dvdvideo" in cmd:
                                self._ui_queue.push_log(f"FFmpeg dvdvideo output failed validation for {job_name}; retrying with direct VOB concat fallback...", "warning")
                                force_vob_concat = True
                                continue
                            errors += 1
                            self._ui_queue.push_log(f"{t('log.ffmpeg_err').format(name=job_name)} ({val_msg})", "error")
                            if card_idx >= 0:
                                self._ui_queue.push_card_status(card_idx, ch_badge_num, "error")
                            job_done = True
                    else:
                        cand_size = os.path.getsize(temp_out_path) if (temp_out_path and os.path.exists(temp_out_path)) else 0
                        if temp_out_path and os.path.exists(temp_out_path):
                            try:
                                os.remove(temp_out_path)
                            except Exception:
                                pass
                        can_fb, fb_reason = can_fallback_for_job(t_item, c_item)
                        if is_hb and not self._cancel_requested and can_fb:
                            hb_disabled_globally = True
                            hb_cmd_str = subprocess.list2cmdline(cmd) if cmd else ""
                            hb_failure_info = f"Exit code {proc.returncode} ({rc_hex}: {rc_desc}) [{tail_snippet}] | Command: {hb_cmd_str}"
                            self._ui_queue.push_log(f"HandBrakeCLI terminated with code {proc.returncode} for {job_name} ({tail_snippet}). Falling back to FFmpeg...", "warning")
                            run_with_engine = "ffmpeg"
                            continue
                        if not is_hb and not self._cancel_requested and not force_vob_concat and cmd and "-f" in cmd and "dvdvideo" in cmd:
                            self._ui_queue.push_log(f"FFmpeg dvdvideo demuxer failed for {job_name} ({tail_snippet}); retrying with direct VOB concat fallback...", "warning")
                            force_vob_concat = True
                            continue

                        errors += 1
                        err_msg = f"{t('log.ffmpeg_err').format(name=job_name)} (Exit code {proc.returncode}: {tail_snippet})" if not is_hb else f"HandBrakeCLI returned code {proc.returncode} for {job_name} ({tail_snippet})"
                        if hb_failure_info and not is_hb:
                            err_msg += f" | [HandBrake failure]: {hb_failure_info}"
                        elif cand_size > 0 and cand_size < 4096:
                            err_msg += f" (undersized: {cand_size} bytes)"
                        self._ui_queue.push_log(err_msg, "error")
                        if card_idx >= 0:
                            self._ui_queue.push_card_status(card_idx, ch_badge_num, "error")
                        job_done = True

                except Exception as e:
                    for fp_tmp in (temp_out_path, temp_concat):
                        if fp_tmp and os.path.exists(fp_tmp):
                            try:
                                os.remove(fp_tmp)
                            except Exception:
                                pass
                    can_fb, fb_reason = can_fallback_for_job(t_item, c_item)
                    if is_hb and not self._cancel_requested and can_fb:
                        hb_failure_info = f"HandBrakeCLI exception ({e})"
                        self._ui_queue.push_log(f"HandBrakeCLI exception ({e}). Falling back to FFmpeg...", "warning")
                        run_with_engine = "ffmpeg"
                        continue
                    errors += 1
                    self._ui_queue.push_log(t("log.exc").format(err=e), "error")
                    if card_idx >= 0:
                        self._ui_queue.push_card_status(card_idx, ch_badge_num, "error")
                    job_done = True

            if not was_cancelled:
                overall_progress_max = max(overall_progress_max, job_end_pct)
                if i == total - 1 and not self._cancel_requested:
                    _push_dvd_prog(100.0 if (success > 0 and errors == 0) else overall_progress_max)

        effective_done_folder = list(created_folders)[0] if len(created_folders) == 1 else out_folder

        def _finish_rip():
            self._rip_done(
                total, success, errors, effective_done_folder,
                cancelled=(was_cancelled or self._cancel_requested), timed_out=was_timed_out,
            )

        if threading.current_thread() is threading.main_thread():
            _finish_rip()
        else:
            try:
                self.after(0, _finish_rip)
            except Exception:
                _finish_rip()

    def _generate_dvd_timeline_file(self, media_path: str, media_basename: str):
        if not self._ffprobe:
            self._ui_queue.push_log(t("log.timeline_ffprobe_missing"), "warning")
            return
        ok, txt_file, err, _ = dvd_engine.generate_chapter_timeline_file(ffprobe_path=self._ffprobe, media_path=media_path)
        if ok and txt_file:
            self._ui_queue.push_log(t("log.timeline_done").format(name=os.path.basename(txt_file)), "success")
        elif err and "No chapter metadata" in err:
            self._ui_queue.push_log(t("log.timeline_no_chapters").format(name=media_basename), "warning")
        else:
            self._ui_queue.push_log(t("log.timeline_failed").format(name=media_basename, err=err or "Unknown error"), "warning")

    def _rip_dvd_thread(self, titles, out_folder, output_format, use_1080p=False, audio_only=False, audio_format="WAV", generate_timeline=False):
        return self._rip_dvd_unified_thread(titles, [], out_folder, output_format, use_1080p, audio_only, audio_format, generate_timeline=generate_timeline)

    def _rip_dvd_chapters_thread(self, chapter_jobs, out_folder, output_format, use_1080p=False, audio_only=False, audio_format="WAV", generate_timeline=False):
        return self._rip_dvd_unified_thread([], chapter_jobs, out_folder, output_format, use_1080p, audio_only, audio_format, generate_timeline=generate_timeline)

    def _send_windows_notification(self, total, success, errors, out_folder="", cancelled=False, timed_out=False, hwnd=0):
        if not getattr(self.i18n, "notification", True):
            return
        top_hwnd = hwnd or (ctypes.windll.user32.GetAncestor(self.winfo_id(), 2) or self.winfo_id() if sys.platform == "win32" else 0)
        _send_windows_rip_notification(
            app_name=APP_NAME, total=total, success=success, errors=errors, out_folder=out_folder,
            cancelled=cancelled, timed_out=timed_out, lang=self.i18n.lang, parent_hwnd=top_hwnd,
        )

    def _rip_done(self, total, success, errors, out_folder, cancelled=False, timed_out=False):
        # Flush queued UI logs & card status updates before summary dialogs
        if hasattr(self, "_ui_queue") and self._ui_queue is not None:
            self._ui_queue.drain(
                on_logs=self._on_queued_logs,
                on_progress=self._on_queued_progress,
                on_card_status=self._on_queued_card_status,
            )

        self._ripping = False
        self._current_proc = None
        self._rip_btn.configure_state(True)
        self._stop_btn.configure_state(False)
        dvd_engine.clear_handbrake_validation_cache()
        dvd_engine.clear_dvdvideo_probe_cache()
        dvd_engine.clear_staged_dvd_sources()

        if not cancelled:
            self._send_windows_notification(total=total, success=success, errors=errors, out_folder=out_folder, cancelled=cancelled, timed_out=timed_out)
        if hasattr(self, "_clear_all_btn"):
            self._clear_all_btn.configure(state="normal", fg=COLORS["text_secondary"], cursor="hand2")

        if timed_out:
            self._taskbar_progress.set_paused()
            self._progress_lbl.configure(text=t("messageboxes.timeout_title"))
            self._log.log(t("messageboxes.timeout_msg"), "warning")
            messagebox.showwarning(t("messageboxes.timeout_title"), t("messageboxes.timeout_msg"), parent=self)
            self._taskbar_progress.reset()
        elif cancelled:
            self._taskbar_progress.reset()
            self._progress_lbl.configure(text=t("content.rip_prog_stop").format(success=success, total=total))
            self._log.log(t("log.stop_sum").format(success=success), "warning")
            messagebox.showinfo(t("messageboxes.stop_title"), t("messageboxes.stop_msg").format(success=success, folder=out_folder), parent=self)
        elif errors == 0:
            self._progress_var.set(100)
            self._progress_lbl.configure(text=t("content.rip_prog_done").format(success=success, total=total))
            self._progress_pct.configure(text="100%")
            self._taskbar_progress.set_value(100, 100)
            self._log.log(t("log.done_ok").format(success=success, folder=out_folder), "success")
            if self._auto_open_folder.get():
                try:
                    os.startfile(out_folder)
                except Exception as e:
                    self._log.log(t("log.open_err").format(err=e), "warning")

            source_kind = self._get_source_kind()
            if source_kind == "disc":
                if messagebox.askyesno(t("messageboxes.eject_title"), t("messageboxes.eject_msg").format(success=success), parent=self):
                    self._eject_disc()
            elif source_kind == "iso":
                active_iso = getattr(self, "_active_iso_info", None)
                iso_name = active_iso.iso_name if active_iso else ""
                if messagebox.askyesno(t("messageboxes.dismount_iso_title"), t("messageboxes.dismount_iso_msg").format(success=success, name=iso_name), parent=self):
                    self._eject_disc()
            elif source_kind == "folder":
                messagebox.showinfo(t("messageboxes.done_title"), t("messageboxes.done_msg").format(success=success, folder=out_folder), parent=self)
            self._taskbar_progress.reset()
        else:
            self._taskbar_progress.set_error()
            self._log.log(t("log.done_err").format(errors=errors, success=success, folder=out_folder), "warning")
            messagebox.showwarning(t("messageboxes.err_title"), t("messageboxes.err_msg").format(success=success, errors=errors), parent=self)
            self._taskbar_progress.reset()

        self._hide_rip_progress_bar()

    # ── Canvas Configure & Smooth Scroll Dispatcher ──
    def _on_list_configure(self, _):
        if getattr(self, "_list_cfg_job", None):
            try:
                self.after_cancel(self._list_cfg_job)
            except Exception:
                pass

        def _apply_bbox():
            self._list_cfg_job = None
            if hasattr(self, "_canvas") and self._canvas.winfo_exists():
                bb = self._canvas.bbox("all")
                if bb and bb != getattr(self, "_last_list_sr", None):
                    self._last_list_sr = bb
                    self._canvas.configure(scrollregion=bb)

        self._list_cfg_job = self.after(20, _apply_bbox)

    def _on_canvas_configure(self, event):
        if getattr(self, "_last_canvas_width", None) == event.width:
            return
        self._last_canvas_width = event.width
        if getattr(self, "_canvas_resize_job", None):
            try:
                self.after_cancel(self._canvas_resize_job)
            except Exception:
                pass
            self._canvas_resize_job = None

        if hasattr(self, "_canvas") and self._canvas.winfo_exists() and hasattr(self, "_canvas_window"):
            try:
                cur_item_w = int(float(self._canvas.itemcget(self._canvas_window, "width")))
            except Exception:
                cur_item_w = 0
            if cur_item_w <= 1 and event.width > 1:
                try:
                    self._canvas.itemconfig(self._canvas_window, width=event.width)
                except Exception:
                    pass

        def _apply():
            self._canvas_resize_job = None
            if hasattr(self, "_canvas") and self._canvas.winfo_exists() and hasattr(self, "_canvas_window"):
                try:
                    w = self._canvas.winfo_width()
                    if w > 1:
                        self._last_canvas_width = w
                        self._canvas.itemconfig(self._canvas_window, width=w)
                except Exception:
                    pass

        self._canvas_resize_job = self.after(16, _apply)

    def _on_mousewheel(self, event):
        self._on_global_mousewheel(event)

    def _on_global_mousewheel(self, event):
        if not getattr(event, "delta", 0):
            return
        try:
            widget = self.winfo_containing(event.x_root, event.y_root)
        except Exception:
            widget = None
        w = widget
        while w:
            if isinstance(w, tk.Canvas) and getattr(w, "_can_scroll", False):
                try:
                    yv = w.yview()
                    if yv[0] <= 0.0 and yv[1] >= 1.0:
                        return "break"
                except Exception:
                    pass
                direction = -1 if event.delta > 0 else 1
                units = 3 * max(1, abs(event.delta) // 120) if abs(event.delta) >= 120 else 1
                w.yview_scroll(direction * units, "units")
                return "break"
            w = getattr(w, "master", None)

    # ── Unsupported Disc Dialog, Clear & Eject ──
    def _show_unsupported_disc_dialog(self, drive_path, disc_type):
        if getattr(self, "_unsupported_dlg_open", False):
            return
        self._unsupported_dlg_open = True

        dlg = tk.Toplevel(self)
        dlg.withdraw()
        dlg.title(t("messageboxes.unsupported_disc_title"))
        dlg.configure(bg=COLORS["bg_panel"])
        dlg.resizable(False, False)
        self._set_window_icon(dlg)

        def on_close():
            self._unsupported_dlg_open = False
            try:
                dlg.destroy()
            except Exception:
                pass

        dlg.protocol("WM_DELETE_WINDOW", on_close)

        content = tk.Frame(dlg, bg=COLORS["bg_panel"], padx=scale_val(24), pady=scale_val(20))
        content.pack(fill="both", expand=True)

        top_row = tk.Frame(content, bg=COLORS["bg_panel"])
        top_row.pack(fill="x", pady=(0, scale_val(10)))
        tk.Label(top_row, text="⚠", font=FONTS["title"], bg=COLORS["bg_panel"], fg=COLORS["warning"]).pack(
            side="left", padx=(0, scale_val(14)), anchor="n"
        )
        title_col = tk.Frame(top_row, bg=COLORS["bg_panel"])
        title_col.pack(side="left", fill="x", expand=True)
        tk.Label(
            title_col, text=t("messageboxes.unsupported_disc_title"), font=FONTS["subhead"],
            bg=COLORS["bg_panel"], fg=COLORS["text_primary"], anchor="w",
        ).pack(anchor="w")
        clean_drive = drive_path.rstrip("\\") if drive_path else ""
        tk.Label(
            title_col, text=f"Drive: {clean_drive}  •  Format: {disc_type}", font=FONTS["small"],
            bg=COLORS["accent_dim"], fg=COLORS.get("badge_fg", COLORS["text_primary"]), padx=scale_val(8), pady=scale_val(2),
        ).pack(anchor="w", pady=(scale_val(4), 0))

        tk.Label(
            content, text=t("messageboxes.unsupported_disc_msg"), font=FONTS["body"], bg=COLORS["bg_panel"],
            fg=COLORS["text_secondary"], wraplength=scale_val(420), justify="left", anchor="w",
        ).pack(fill="x", pady=(0, 16))

        btn_row = tk.Frame(content, bg=COLORS["bg_panel"])
        btn_row.pack(fill="x", side="bottom")

        is_opt_drive = False
        if drive_path and 2 <= len(drive_path.strip()) <= 3 and drive_path.strip()[1] == ":":
            try:
                opt_drives = {d.upper() for d in get_cd_drives()}
                is_opt_drive = f"{drive_path.strip()[0].upper()}:\\" in opt_drives
            except Exception:
                is_opt_drive = False

        if is_opt_drive:
            p_fg = COLORS.get("btn_primary_fg", "#FFFFFF")
            tk.Button(
                btn_row, text=f"⏏  {t('messageboxes.btn_eject')}", font=FONTS["body"], bg=COLORS["accent"], fg=p_fg,
                relief="flat", bd=0, padx=18, pady=7, cursor="hand2",
                activebackground=COLORS["accent_hover"], activeforeground=p_fg,
                command=lambda: (on_close(), self._eject_disc(drive_path)),
            ).pack(side="right", padx=(8, 0))

        tk.Button(
            btn_row, text=t("messageboxes.btn_ok"), font=FONTS["body"], bg=COLORS["bg_card"], fg=COLORS["text_primary"],
            relief="flat", bd=0, padx=20, pady=7, cursor="hand2",
            activebackground=COLORS["bg_hover"], activeforeground=COLORS["text_primary"], command=on_close,
        ).pack(side="right")

        dlg.bind("<Return>", lambda _e: on_close())
        dlg.bind("<Escape>", lambda _e: on_close())
        position_window_on_parent(dlg, self, width=scale_val(480), height=scale_val(240))
        dlg.grab_set()

    def _clear_all_action(self):
        if self._ripping:
            self._stop_rip()
        if self._scanning:
            self._scanning = False
            if hasattr(self, "_scan_btn"):
                self._scan_btn.configure_state(True)

        self._videos.clear()
        self._cards.clear()
        self._selected_indices.clear()
        self._selected_chapters.clear()
        if hasattr(self, "_dvd_selected_audio_tracks"):
            self._dvd_selected_audio_tracks.clear()
        if hasattr(self, "_dvd_selected_subtitles"):
            self._dvd_selected_subtitles.clear()
        self._active_dvd_title_idx = 0
        self._batch_base_name = "Track"

        self._clear_list()
        if hasattr(self, "_empty_frame") and self._empty_frame.winfo_exists():
            self._empty_frame.pack(fill="both", expand=True, pady=100)

        self._video_count_badge.configure(text=t("content.badge_empty"))
        self._update_sel_count()
        self._progress_var.set(0)
        self._progress_lbl.configure(text="")
        if hasattr(self, "_progress_meta_lbl"):
            self._progress_meta_lbl.configure(text="")
        self._progress_pct.configure(text="")
        self._hide_rip_progress_bar()

        if hasattr(self, "_scan_progress_var"):
            self._scan_progress_var.set(0)
        if hasattr(self, "_scan_progress_lbl"):
            self._scan_progress_lbl.configure(text="")
        if hasattr(self, "_scan_progress_pct"):
            self._scan_progress_pct.configure(text="")
        for attr in ("_scan_progress_frame", "_scan_progress_bar"):
            if hasattr(self, attr):
                getattr(self, attr).pack_forget()

        self._taskbar_progress.reset()
        self._log.log(t("log.cleared_all"), "info")

    def _clear_disc_info(self):
        if self._scanning:
            self._scanning = False
            if hasattr(self, "_scan_btn"):
                self._scan_btn.configure_state(True)

        self._taskbar_progress.reset()
        self._videos.clear()
        self._cards.clear()
        self._selected_indices.clear()
        self._selected_chapters.clear()
        if hasattr(self, "_dvd_selected_audio_tracks"):
            self._dvd_selected_audio_tracks.clear()
        if hasattr(self, "_dvd_selected_subtitles"):
            self._dvd_selected_subtitles.clear()
        self._active_dvd_title_idx = 0
        self._vcd_path.set("")
        self._dismount_active_iso(force=False)
        self._batch_base_name = "Track"
        self._last_non_vcd_drive = None
        self._last_disc_vol_name = None
        self._source_type = "NONE"
        self._source_disc_type = ""
        self._update_format_visibility_for_source()
        dvd_engine.clear_handbrake_validation_cache()
        dvd_engine.clear_dvdvideo_probe_cache()
        dvd_engine.clear_staged_dvd_sources()

        self._clear_list()
        if hasattr(self, "_empty_frame") and self._empty_frame.winfo_exists():
            self._empty_frame.pack(fill="both", expand=True, pady=100)

        self._drive_lbl.configure(text=t("header.no_disc"), fg=COLORS["text_muted"])
        if hasattr(self, "_eject_btn"):
            self._eject_btn.configure(text=t("header.eject_disc"))
        self._detect_icon.configure(text="💿")
        self._detect_label.configure(text=t("drive.insert_vcd"), fg=COLORS["text_muted"])
        self._detected_drive_lbl.configure(text="")
        self._video_count_badge.configure(text=t("content.badge_empty"))
        self._sel_count_lbl.configure(text=t("selection.count").format(n=0, total=0))
        self._log.log(t("log.cleared"), "info")

    def _get_folder_display_name(self, path: str) -> str:
        p_str = (path or "").strip()
        if not p_str:
            return ""
        if len(p_str) in (2, 3) and p_str[1] == ":" and p_str[0].isalpha():
            return get_volume_label(p_str) or p_str
        p = Path(p_str)
        if p.name.upper() == "VIDEO_TS" and p.parent.name:
            return p.parent.name
        return p.name or p_str

    def _get_source_kind(self) -> str:
        if getattr(self, "_active_iso_info", None) is not None:
            return "iso"
        path = self._vcd_path.get().strip()
        if not path:
            return "none"
        if len(path) in (2, 3) and path[1] == ":" and path[0].isalpha():
            drive_root = f"{path[0].upper()}:\\"
            try:
                optical_drives = {d.upper() for d in get_cd_drives()}
                if drive_root in optical_drives:
                    return "disc"
            except Exception:
                pass
        return "folder"

    def _eject_disc(self, drive_to_eject=None):
        if self._ripping:
            busy_msg = t("messageboxes.eject_busy_msg")
            if busy_msg == "messageboxes.eject_busy_msg":
                busy_msg = "Ripping is currently in progress. Are you sure you want to stop ripping and eject the disc?"
            if not messagebox.askyesno(t("header.title"), busy_msg, parent=self):
                return
            self._stop_rip()

        active_iso = getattr(self, "_active_iso_info", None)
        if active_iso is not None:
            target_letter = drive_to_eject[0].upper() if (drive_to_eject and len(drive_to_eject) >= 2 and drive_to_eject[1] == ":") else None
            if target_letter is None or target_letter == active_iso.drive_letter.upper():
                iso_path, iso_name = active_iso.iso_path, active_iso.iso_name
                self._log.log(t("messageboxes.ejecting").format(drive=active_iso.drive_letter), "info")
                def do_dismount_bg():
                    self._iso_manager.dismount_iso(iso_path, force=True)
                    def after_dismount():
                        self._active_iso_info = None
                        self._log.log(t("log.iso_dismounted").format(name=iso_name), "success")
                        self._clear_disc_info()
                    self.after(0, after_dismount)
                threading.Thread(target=do_dismount_bg, daemon=True).start()
                return

        drive_letter = None
        cd_drives = get_cd_drives()
        optical_letters = {d[0].upper() for d in cd_drives if d}
        target = drive_to_eject or self._vcd_path.get().strip()
        if target and len(target) >= 2 and target[1] == ":":
            cand = target[0].upper()
            if cand in optical_letters:
                drive_letter = cand
        if not drive_letter and cd_drives:
            drive_letter = cd_drives[0][0].upper()
        if not drive_letter:
            messagebox.showinfo(t("messageboxes.no_drive_title"), t("messageboxes.no_drive_msg"), parent=self)
            return

        self._log.log(t("messageboxes.ejecting").format(drive=drive_letter), "info")

        def do_eject_bg():
            ejected = False
            try:
                from ctypes import wintypes
                handle = ctypes.windll.kernel32.CreateFileW(
                    f"\\\\.\\{drive_letter}:", 0xC0000000, 0x03, None, 3, 0, None
                )
                if handle == ctypes.c_void_p(-1).value:
                    handle = ctypes.windll.kernel32.CreateFileW(f"\\\\.\\{drive_letter}:", 0x80000000, 0x03, None, 3, 0, None)
                if handle != ctypes.c_void_p(-1).value:
                    br = wintypes.DWORD(0)
                    ctypes.windll.kernel32.DeviceIoControl(handle, 0x00090018, None, 0, None, 0, ctypes.byref(br), None)
                    ctypes.windll.kernel32.DeviceIoControl(handle, 0x00090020, None, 0, None, 0, ctypes.byref(br), None)
                    res = ctypes.windll.kernel32.DeviceIoControl(handle, 0x2D4808, None, 0, None, 0, ctypes.byref(br), None)
                    ctypes.windll.kernel32.DeviceIoControl(handle, 0x0009001C, None, 0, None, 0, ctypes.byref(br), None)
                    ctypes.windll.kernel32.CloseHandle(handle)
                    if res:
                        ejected = True
                        self.after(0, lambda: self._log.log(t("log.eject_win32").format(drive=drive_letter), "success"))
            except Exception as e:
                self.after(0, lambda err=e: self._log.log(t("log.eject_win32_fail").format(err=err), "warning"))

            if not ejected:
                try:
                    ps_cmd = f"(New-Object -ComObject Shell.Application).Namespace(17).ParseName('{drive_letter}:').InvokeVerb('Eject')"
                    proc = subprocess.run(
                        ["powershell", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", ps_cmd],
                        env=get_subprocess_env(), capture_output=True, **get_subprocess_kwargs(),
                    )
                    if proc.returncode == 0:
                        ejected = True
                        self.after(0, lambda: self._log.log(t("log.eject_ps").format(drive=drive_letter), "success"))
                    else:
                        raise RuntimeError(proc.stderr.strip() if proc.stderr else "Eject verb failed")
                except Exception as e:
                    self.after(0, lambda err=e: (
                        self._log.log(t("log.eject_ps_fail").format(err=err), "error"),
                        messagebox.showwarning(t("messageboxes.eject_fail_title"), t("messageboxes.eject_fail_msg").format(drive=drive_letter, err=err), parent=self),
                    ))

            flush_optical_drive_cache(f"{drive_letter}:\\")
            self.after(0, self._clear_disc_info)

        threading.Thread(target=do_eject_bg, daemon=True).start()

    def _set_window_icon(self, window):
        set_window_icon(window)

    def _show_ffmpeg_warning(self):
        self._log.log(t("log.ffmpeg_dl"), "error")
        self._log.log(t("log.ffmpeg_hint"), "warning")

    def _toggle_console(self):
        win = self._ensure_log_window()
        if win.state() in ("withdrawn", "iconic"):
            if not self._log_window_positioned:
                position_window_on_parent(win, self, width=scale_val(740), height=scale_val(420))
                self._log_window_positioned = True
            else:
                win.deiconify()
            win.lift()
        else:
            win.withdraw()

    def _refresh_ui(self):
        self.title(t("header.title"))
        self._title_lbl.configure(text=t("header.title"))
        self._console_btn.configure(text=t("header.console"))
        if hasattr(self, "_clear_all_btn"):
            self._clear_all_btn.configure(text=t("header.clear_all"))
        if hasattr(self, "_clear_all_tip"):
            self._clear_all_tip.text = t("header.clear_all_tip")
        self._about_btn.configure(text=t("header.about"))
        self._batch_rename_btn.configure(text=t("header.batch_rename"))
        active_iso = getattr(self, "_active_iso_info", None)
        self._eject_btn.configure(text=t("header.dismount_iso") if active_iso is not None else t("header.eject_disc"))

        d = self._vcd_path.get()
        if active_iso is not None and d:
            self._detect_label.configure(
                text=t("drive.detected") if self._videos else t("drive.iso_selected"),
                fg=COLORS["cyan"] if self._videos else COLORS["success"],
            )
            icon_s = "📀" if self._source_type == "DVD" else "💿"
            self._drive_lbl.configure(text=f"{icon_s}  {active_iso.iso_name}")
            scan_key = "source.scan_dvd" if self._source_type == "DVD" else ("source.scan_vcd" if self._source_type == "VCD" else "source.scan")
            self._scan_btn.set_text(t(scan_key), icon="🔍")
            self._detected_drive_lbl.configure(text=t("drive.iso_label").format(drive=active_iso.drive_letter))
        elif d and self._get_source_kind() == "folder":
            disp_name = self._get_folder_display_name(d)
            self._detect_label.configure(
                text=t("drive.detected") if self._videos else t("drive.folder_selected"),
                fg=COLORS["cyan"] if self._videos else COLORS["success"],
            )
            if self._source_type == "DVD":
                self._drive_lbl.configure(text=f"📀  {disp_name}", fg=COLORS["success"])
                self._scan_btn.set_text(t("source.scan_dvd"), icon="🔍")
            elif self._source_type == "VCD":
                self._drive_lbl.configure(text=f"💿  {disp_name}", fg=COLORS["success"])
                self._scan_btn.set_text(t("source.scan_vcd"), icon="🔍")
            else:
                self._drive_lbl.configure(text=f"📁  {disp_name}")
                self._scan_btn.set_text(t("source.scan"), icon="🔍")
            self._detected_drive_lbl.configure(text="")
        elif d:
            dl = d[0].upper()
            det_k = "drive.detected" if self._videos else (f"drive.detect_{self._source_type.lower()}" if self._source_type in ("DVD", "VCD") else "drive.detect_disc")
            self._detect_label.configure(text=t(det_k), fg=COLORS["cyan"] if self._videos else COLORS["success"])
            hdr_k = f"header.{self._source_type.lower()}_on" if self._source_type in ("DVD", "VCD") else "header.disc_on"
            self._drive_lbl.configure(text=t(hdr_k).format(drive=dl))
            sc_k = f"source.scan_{self._source_type.lower()}" if self._source_type in ("DVD", "VCD") else "source.scan"
            self._scan_btn.set_text(t(sc_k), icon="🔍")
            self._detected_drive_lbl.configure(text=t("drive.drive_label").format(drive=dl))
        else:
            self._drive_lbl.configure(text=t("header.no_disc"))
            self._detect_label.configure(text=t("drive.insert_disc"))
            self._scan_btn.set_text(t("source.scan"), icon="🔍")

        self._source_section_lbl.configure(text=t("source.title"))
        self._browse_btn.set_text(t("source.browse"), icon="📁")
        self._browse_iso_btn.set_text(t("source.browse_iso"), icon="💿")
        self._sel_section_lbl.configure(text=t("selection.title"))
        if hasattr(self, "_sel_inv_btn"):
            self._sel_inv_btn.set_text(t("selection.invert"), icon="⇄")
        self._update_sel_count()

        self._format_section_lbl.configure(text=t("format.title"))
        self._video_mode_rb.configure(text=t("format.video_mode"))
        self._audio_mode_rb.configure(text=t("format.audio_mode"))
        self._both_mode_rb.configure(text=t("format.both_mode"))
        self._video_fmt_lbl.configure(text=t("format.video_lbl"))
        self._audio_fmt_lbl.configure(text=t("format.audio_lbl"))
        for fmt, lbl in self._fmt_desc_lbls.items():
            lbl.configure(text=t(f"format.{fmt.lower()}_desc"))
        for fmt, lbl in self._audio_desc_lbls.items():
            lbl.configure(text=t(f"format.{fmt.lower()}_desc"))

        self._dat_mode_lbl.configure(text=t("format.dat_mode_lbl"))
        self._dat_raw_rb.configure(text=t("format.dat_raw"))
        self._dat_mp4_rb.configure(text=t("format.dat_mp4"))
        self._res_title_lbl.configure(text=t("format.res_title"))
        self._res_orig_rb.configure(text=t("format.res_orig"))
        is_dvd = (self._source_type == "DVD") or any(v.get("disc_type") == "DVD" for v in self._videos)
        self._res_1080p_rb.configure(text=t("format.res_1080p_dvd") if is_dvd else t("format.res_1080p"))

        if hasattr(self, "_audio_track_lbl"):
            self._audio_track_lbl.configure(text=t("format.audio_track_lbl"))
        if hasattr(self, "_target_title_lbl"):
            self._target_title_lbl.configure(text=t("format.target_title_lbl"))
        if hasattr(self, "_subtitle_lbl"):
            self._subtitle_lbl.configure(text=t("format.subtitle_lbl"))
            self._sub_none_rb.configure(text=t("format.subtitle_none"))
            self._sub_soft_rb.configure(text=t("format.subtitle_soft"))
            self._sub_burn_rb.configure(text=t("format.subtitle_burn"))
        self._update_audio_track_selector()
        self._update_subtitle_selector()
        self._update_format_greyout()

        self._output_section_lbl.configure(text=t("output.title"))
        self._choose_folder_btn.set_text(t("output.choose"), icon="💾")
        self._dvd_title_folder_chk.configure(text=t("output.dvd_title_folder"))
        self._auto_open_chk.configure(text=t("output.auto_open"))
        self._dvd_timeline_chk.configure(text=t("output.dvd_timeline"))

        self._rip_btn.set_text(t("rip.start"), icon="⚡")
        self._stop_btn.set_text(t("rip.stop"), icon="⏹")

        self._content_title.configure(text=t("content.title"))
        total = len(self._videos)
        if total == 0:
            self._video_count_badge.configure(text=t("content.badge_empty"))
        elif self._source_type == "DVD":
            self._video_count_badge.configure(text=t("content.badge_titles").format(n=total))
        else:
            self._video_count_badge.configure(text=t("content.badge_tracks").format(n=total))

        if hasattr(self, "_empty_title_lbl") and self._empty_title_lbl.winfo_exists():
            self._empty_title_lbl.configure(text=t("content.empty_title"))
            self._empty_sub_lbl.configure(text=t("content.empty_sub"))

        if self._log_window and self._log_window.winfo_exists():
            self._console_title_lbl.configure(text=t("console.title"))
            self._console_clear_btn.configure(text=t("console.clear"))
            self._log_window.title(f"{t('console.title').strip()} — {t('header.title')}")

        if getattr(self, "_about_dialog", None) and self._about_dialog.winfo_exists():
            if hasattr(self._about_dialog, "update_lang"):
                self._about_dialog.update_lang()

    # ── Teardown & Exit Guard ──
    def destroy(self):
        if hasattr(self, "_poll_stop_event") and self._poll_stop_event is not None:
            self._poll_stop_event.set()
        for job_attr in ("_ui_drain_job", "_stale_check_job", "_poll_job", "_rebuild_ui_job", "_list_cfg_job", "_canvas_resize_job", "_left_content_job", "_right_content_job"):
            job = getattr(self, job_attr, None)
            if job:
                try:
                    self.after_cancel(job)
                except Exception:
                    pass
                setattr(self, job_attr, None)

        if getattr(self, "_drop_unhook", None):
            try:
                self._drop_unhook()
            except Exception:
                pass
            self._drop_unhook = None

        if hasattr(self, "_iso_manager") and self._iso_manager:
            try:
                self._iso_manager.dismount_all()
            except Exception:
                pass
        try:
            dvd_engine.clear_staged_dvd_sources()
        except Exception:
            pass

        if getattr(i18n, "_refresh_cb", None) == self._refresh_ui:
            i18n.set_refresh_callback(None)
        if getattr(i18n, "_scale_cb", None) == self._on_scale_changed:
            i18n.set_scale_callback(None)
        if getattr(i18n, "_theme_cb", None) == self._on_theme_changed:
            i18n.set_theme_callback(None)

        try:
            super().destroy()
        except Exception:
            pass

    def on_close(self):
        if getattr(self, "_ripping", False):
            if not messagebox.askyesno(
                t("messageboxes.close_ripping_title"),
                t("messageboxes.close_ripping_msg"),
                icon="warning",
                parent=self,
            ):
                return
            self._cancel_requested = True
            proc = getattr(self, "_current_proc", None)
            if proc and proc.poll() is None:
                try:
                    kill_process_tree(proc, force=True)
                except Exception:
                    pass

        try:
            is_max = (self.state() == "zoomed")
            geom = self.geometry() if not is_max else getattr(i18n, "window_geometry", "")
            i18n.update_workspace_prefs(save=True, window_geometry=geom, window_maximized=is_max)
        except Exception:
            try:
                i18n._save_config()
            except Exception:
                pass

        try:
            self._taskbar_progress.reset()
        except Exception:
            pass

        if getattr(self, "_log_window", None):
            try:
                if self._log_window.winfo_exists():
                    self._log_window.destroy()
            except Exception:
                pass

        if hasattr(self, "_poll_stop_event") and self._poll_stop_event is not None:
            self._poll_stop_event.set()
        if getattr(self, "_iso_manager", None):
            try:
                self._iso_manager.dismount_all()
            except Exception:
                pass
        try:
            dvd_engine.clear_staged_dvd_sources()
        except Exception:
            pass

        release_single_instance_lock()
        self.destroy()


# ─────────────────────────────────────────────
#  Entry point
# ─────────────────────────────────────────────
if __name__ == "__main__":
    enable_dpi_awareness()
    if not acquire_single_instance_lock():
        activate_existing_window()
        sys.exit(0)

    app = VCDRipperApp()
    app.protocol("WM_DELETE_WINDOW", app.on_close)
    app.mainloop()
