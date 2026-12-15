"""
i18n_manager.py - Localization & Full Workspace Configuration Persistence
Part of Disc Ripper Pro
"""

import json
import os
import sys

from ui_theme import apply_theme_palette, get_windows_theme, set_scale_provider

# Minimal English fallback dictionary; external JSON files (en.json, zh-CN.json, zh-TW.json)
# serve as the authoritative translation source.
TRANSLATIONS = {
    "en": {
        "header": {
            "title": "Disc Ripper Pro",
            "console": "📋  Console",
            "clear_all": "🗑  Clear All",
            "clear_all_tip": "Clear loaded video files and progress",
            "about": "⚙  Setting",
            "batch_rename": "✏  Batch Rename",
            "eject_disc": "⏏  Eject Disc",
            "dismount_iso": "⏏  Dismount ISO",
            "no_disc": "⏺  No disc detected",
            "vcd_on": "💿  VCD on {drive}:",
            "dvd_on": "📀  DVD on {drive}:",
            "disc_on": "💿  Disc on {drive}:",
            "drive_no_disc": "💿  Drive {drive}: (no disc)",
            "drive_no_vcd": "💿  Drive {drive}: (no disc)",
        },
        "drive": {
            "detect_vcd": "VCD detected!",
            "detect_dvd": "DVD-Video detected!",
            "detect_disc": "Disc detected!",
            "detecting": "Drive detecting...",
            "detected": "Drive detected",
            "insert_vcd": "Insert a VCD/DVD disc,\nBrowse Folder, or Open ISO",
            "insert_disc": "Insert a VCD/DVD disc,\nBrowse Folder, or Open ISO",
            "folder_selected": "Disc folder selected",
            "mounting_iso": "Mounting ISO image...",
            "iso_selected": "ISO image mounted",
            "iso_label": "ISO  ({drive}:)",
            "drive_label": "Drive  {drive}:",
        },
        "source": {
            "title": "SOURCE",
            "browse": "Browse Folder",
            "browse_iso": "Open ISO File",
            "select_iso_title": "Select ISO Disc Image",
            "iso_filetype": "ISO Disc Image (*.iso)",
            "all_files": "All Files (*.*)",
            "scan": "Scan Disc",
            "scan_vcd": "Scan VCD",
            "scan_dvd": "Scan DVD",
        },
        "selection": {
            "title": "SELECTION",
            "all": "All",
            "none": "None",
            "invert": "Invert",
            "count": "{n} of {total} selected",
            "mode_title": "Complete Title",
            "mode_chapters": "Selected Chapters",
            "count_chapters": "{n} of {total} chapters selected",
            "count_dvd_hierarchical": "{titles} title(s) · {chapters} chapter(s) selected",
        },
        "rip": {
            "start": "Start Ripping",
            "stop": "Stop Ripping",
        },
        "content": {
            "title": "Video Files",
            "badge_empty": "0 items detected",
            "badge_tracks": "{n} tracks detected",
            "badge_titles": "{n} titles detected",
            "search_placeholder": "Filter titles or chapters...",
            "empty_title": "No disc loaded",
            "empty_sub": "Insert a VCD or DVD disc, drop a folder/ISO here, or click Browse",
            "rip_prog_proc": "Processing {idx}/{total}: {name}",
            "rip_prog_stop": "Stopped: {success}/{total} files saved",
            "rip_prog_done": "Completed: {success}/{total} files ripped",
        },
        "about": {
            "title": "Setting",
            "cat_appearance": "Appearance & Display",
            "cat_processing": "Processing Settings",
            "cat_diagnostics": "Diagnostics & System Information",
        },
        "messageboxes": {
            "btn_ok": "OK",
            "btn_eject": "Eject Disc",
            "dismount_iso_title": "Dismount ISO?",
            "dismount_iso_msg": "Successfully ripped {success} file(s)!\n\nWould you like to dismount the ISO image ({name}) now?",
            "done_title": "Ripping Complete",
            "done_msg": "Successfully ripped {success} file(s)!\n\nOutput saved to:\n{folder}",
        },
    }
}

_WORKSPACE_DEFAULTS = {
    "output_folder": "",
    "output_format": "MP4",
    "output_mode": "video",
    "audio_format": "WAV",
    "dat_rename_mp4": True,
    "use_1080p": False,
    "auto_open_folder": True,
    "dvd_title_folder": False,
    "dvd_timeline": False,
    "deinterlace": "auto",
    "video_quality": "high",
    "hw_encoder": "cpu",
    "overwrite_policy": "rename",
    "last_browse_dir": "",
    "last_iso_dir": "",
    "window_geometry": "",
    "window_maximized": False,
}


class I18n:
    def __init__(self):
        self.lang = "en"
        self.theme = "system"
        self.scale = "100%"
        self.priority = "High"
        self.fps_mode = "Passthrough"
        self.dvd_scanner = "auto"
        self.notification = True

        # Pro processing & workspace persistence
        for k, v in _WORKSPACE_DEFAULTS.items():
            setattr(self, k, v)

        self._refresh_cb = None
        self._theme_cb = None
        self._scale_cb = None
        self._priority_cb = None
        self._fps_mode_cb = None
        self._dvd_scanner_cb = None
        self._notification_cb = None
        self._encoding_cb = None
        self._load_config()

    @staticmethod
    def _get_config_path(*args, for_write=False, **kwargs):
        if args and isinstance(args[0], bool):
            for_write = args[0]
        exe_dir = (
            os.path.dirname(sys.executable)
            if getattr(sys, "frozen", False)
            else os.path.dirname(os.path.abspath(__file__))
        )
        portable_cfg = os.path.join(exe_dir, "config.json")
        local_appdata = os.environ.get("LOCALAPPDATA", os.path.expanduser("~"))
        appdata_dir = os.path.join(local_appdata, "Disc Ripper Pro")
        appdata_cfg = os.path.join(appdata_dir, "config.json")

        exe_dir_writable = False
        try:
            if os.path.exists(portable_cfg):
                with open(portable_cfg, "a"):
                    pass
                exe_dir_writable = True
            else:
                test_file = os.path.join(exe_dir, f".write_test_{os.getpid()}")
                with open(test_file, "w") as tf:
                    tf.write("1")
                os.remove(test_file)
                exe_dir_writable = True
        except Exception:
            exe_dir_writable = False

        if exe_dir_writable:
            return portable_cfg
        if not for_write:
            if os.path.exists(appdata_cfg):
                return appdata_cfg
            if os.path.exists(portable_cfg):
                return portable_cfg
            return appdata_cfg
        try:
            os.makedirs(appdata_dir, exist_ok=True)
        except Exception:
            pass
        return appdata_cfg

    @staticmethod
    def _load_locale_files():
        exe_dir = (
            os.path.dirname(sys.executable)
            if getattr(sys, "frozen", False)
            else os.path.dirname(os.path.abspath(__file__))
        )
        meipass = getattr(sys, "_MEIPASS", None)
        for lang_code, fname in (("en", "en.json"), ("zh_CN", "zh-CN.json"), ("zh_TW", "zh-TW.json")):
            l_path = os.path.join(exe_dir, fname)
            if not os.path.exists(l_path) and meipass:
                l_path = os.path.join(meipass, fname)
            if os.path.exists(l_path):
                try:
                    with open(l_path, "r", encoding="utf-8") as lf:
                        loaded = json.load(lf)
                    if isinstance(loaded, dict):
                        if lang_code in TRANSLATIONS:
                            for section, s_data in loaded.items():
                                if isinstance(s_data, dict) and isinstance(TRANSLATIONS[lang_code].get(section), dict):
                                    TRANSLATIONS[lang_code][section].update(s_data)
                                else:
                                    TRANSLATIONS[lang_code][section] = s_data
                        else:
                            TRANSLATIONS[lang_code] = loaded
                except Exception:
                    pass
        if "zh_CN" in TRANSLATIONS:
            TRANSLATIONS["zh-CN"] = TRANSLATIONS["zh_CN"]
        if "zh_TW" in TRANSLATIONS:
            TRANSLATIONS["zh-TW"] = TRANSLATIONS["zh_TW"]

    def _load_config(self):
        try:
            self._load_locale_files()
            cfg_path = self._get_config_path(for_write=False)
            if os.path.exists(cfg_path):
                with open(cfg_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if not isinstance(data, dict):
                    return
                if "lang" in data:
                    l = str(data.get("lang", "")).strip()
                    if l.lower() in ("zh-cn", "zh_cn", "cn", "zh"):
                        l = "zh_CN"
                    elif l.lower() in ("zh-tw", "zh_tw", "tw", "hk"):
                        l = "zh_TW"
                    elif l.lower() in ("en", "en_us", "en-us", "en_gb", "en-gb"):
                        l = "en"
                    if l in TRANSLATIONS:
                        self.lang = l
                if "theme" in data and data["theme"] in ("system", "light", "dark"):
                    self.theme = data["theme"]
                if "scale" in data:
                    s_val = str(data.get("scale", "")).strip()
                    s_val = {"1.0": "100%", "1": "100%", "100": "100%", "1.25": "125%", "125": "125%", "1.5": "150%", "1.50": "150%", "150": "150%"}.get(s_val, s_val)
                    if s_val in ("100%", "125%", "150%"):
                        self.scale = s_val
                if "priority" in data and data["priority"] in ("Low", "Medium", "High"):
                    self.priority = data["priority"]
                if "fps_mode" in data and data["fps_mode"] in ("CFR", "Passthrough"):
                    self.fps_mode = data["fps_mode"]
                if "dvd_scanner" in data and data["dvd_scanner"] in ("auto", "handbrake", "direct_ifo"):
                    self.dvd_scanner = data["dvd_scanner"]
                if "notification" in data:
                    self.notification = bool(data["notification"])

                # Load workspace preferences safely
                if isinstance(data.get("output_folder"), str):
                    self.output_folder = data["output_folder"]
                if data.get("output_format") in ("DAT", "MPG", "MP4", "MOV"):
                    self.output_format = data["output_format"]
                if data.get("output_mode") in ("video", "audio", "both"):
                    self.output_mode = data["output_mode"]
                if data.get("audio_format") in ("WAV", "MP3"):
                    self.audio_format = data["audio_format"]
                for b_key in ("dat_rename_mp4", "use_1080p", "auto_open_folder", "dvd_title_folder", "dvd_timeline", "window_maximized"):
                    if b_key in data:
                        setattr(self, b_key, bool(data[b_key]))
                if data.get("deinterlace") in ("auto", "on", "off"):
                    self.deinterlace = data["deinterlace"]
                if data.get("video_quality") in ("high", "balanced", "compact"):
                    self.video_quality = data["video_quality"]
                if data.get("hw_encoder") in ("cpu", "auto", "nvenc", "qsv", "amf"):
                    self.hw_encoder = data["hw_encoder"]
                if data.get("overwrite_policy") in ("rename", "skip", "overwrite"):
                    self.overwrite_policy = data["overwrite_policy"]
                for s_key in ("last_browse_dir", "last_iso_dir", "window_geometry"):
                    if isinstance(data.get(s_key), str):
                        setattr(self, s_key, data[s_key])
        except Exception:
            pass

    def _save_config(self):
        cfg_path = None
        data = {}
        try:
            cfg_path = self._get_config_path(for_write=True)
            parent_dir = os.path.dirname(os.path.abspath(cfg_path))
            os.makedirs(parent_dir, exist_ok=True)
            if os.path.exists(cfg_path):
                try:
                    with open(cfg_path, "r", encoding="utf-8") as f:
                        loaded = json.load(f)
                    if isinstance(loaded, dict):
                        data = loaded
                except Exception:
                    data = {}
            data["lang"] = self.lang
            data["theme"] = self.theme
            data["scale"] = self.scale
            data["priority"] = self.priority
            data["fps_mode"] = self.fps_mode
            data["dvd_scanner"] = getattr(self, "dvd_scanner", "auto")
            data["notification"] = bool(getattr(self, "notification", True))
            for k, default in _WORKSPACE_DEFAULTS.items():
                val = getattr(self, k, default)
                data[k] = val

            tmp_path = cfg_path + ".tmp"
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            if os.path.exists(cfg_path):
                os.replace(tmp_path, cfg_path)
            else:
                os.rename(tmp_path, cfg_path)
        except Exception:
            if cfg_path:
                try:
                    with open(cfg_path, "w", encoding="utf-8") as f:
                        json.dump(data, f, indent=2, ensure_ascii=False)
                except Exception:
                    pass

    def update_workspace_prefs(self, save: bool = True, **kwargs) -> None:
        changed = False
        for k, v in kwargs.items():
            if k in _WORKSPACE_DEFAULTS and getattr(self, k, None) != v:
                setattr(self, k, v)
                changed = True
        if changed and save:
            self._save_config()

    def t(self, key, **kwargs):
        keys = key.split(".")
        val = TRANSLATIONS.get(self.lang, TRANSLATIONS.get("en", {}))
        found = True
        for k in keys:
            if isinstance(val, dict) and k in val:
                val = val[k]
            else:
                found = False
                break
        if not found:
            val = TRANSLATIONS.get("en", {})
            for k in keys:
                if isinstance(val, dict) and k in val:
                    val = val[k]
                else:
                    return key
        if kwargs and isinstance(val, str):
            try:
                return val.format(**kwargs)
            except Exception:
                pass
        return val

    def switch(self, lang):
        if lang == "zh-TW":
            lang = "zh_TW"
        elif lang == "zh-CN":
            lang = "zh_CN"
        if lang in TRANSLATIONS:
            self.lang = lang
            self._save_config()
            if self._refresh_cb:
                try:
                    self._refresh_cb()
                except Exception:
                    pass

    def switch_theme(self, theme):
        if theme in ("system", "light", "dark"):
            self.theme = theme
            self._save_config()
            apply_theme_palette(self.get_effective_theme())
            if self._theme_cb:
                self._theme_cb()

    def get_scale_factor(self):
        return {"100%": 1.0, "125%": 1.25, "150%": 1.5}.get(self.scale, 1.0)

    def switch_scale(self, scale):
        if scale in ("100%", "125%", "150%"):
            self.scale = scale
            self._save_config()
            if self._scale_cb:
                self._scale_cb(self.get_scale_factor())

    def get_effective_theme(self):
        if self.theme == "system":
            return get_windows_theme()
        return self.theme

    def set_refresh_callback(self, cb):
        self._refresh_cb = cb

    def set_theme_callback(self, cb):
        self._theme_cb = cb

    def set_scale_callback(self, cb):
        self._scale_cb = cb

    def switch_priority(self, priority):
        if priority in ("Low", "Medium", "High"):
            self.priority = priority
            self._save_config()
            if self._priority_cb:
                try:
                    self._priority_cb(self.priority)
                except Exception:
                    pass

    def set_priority_callback(self, cb):
        self._priority_cb = cb

    def switch_fps_mode(self, mode):
        if mode in ("CFR", "Passthrough"):
            self.fps_mode = mode
            self._save_config()
            if self._fps_mode_cb:
                try:
                    self._fps_mode_cb(self.fps_mode)
                except Exception:
                    pass

    def set_fps_mode_callback(self, cb):
        self._fps_mode_cb = cb

    def switch_dvd_scanner(self, scanner):
        if scanner in ("auto", "handbrake", "direct_ifo"):
            self.dvd_scanner = scanner
            self._save_config()
            if self._dvd_scanner_cb:
                try:
                    self._dvd_scanner_cb(self.dvd_scanner)
                except Exception:
                    pass

    def set_dvd_scanner_callback(self, cb):
        self._dvd_scanner_cb = cb

    def switch_notification(self, enabled):
        self.notification = bool(enabled)
        self._save_config()
        if self._notification_cb:
            try:
                self._notification_cb(self.notification)
            except Exception:
                pass

    def set_notification_callback(self, cb):
        self._notification_cb = cb

    def switch_deinterlace(self, mode):
        if mode in ("auto", "on", "off"):
            self.deinterlace = mode
            self._save_config()

    def switch_video_quality(self, quality):
        if quality in ("high", "balanced", "compact"):
            self.video_quality = quality
            self._save_config()

    def switch_hw_encoder(self, encoder):
        if encoder in ("cpu", "auto", "nvenc", "qsv", "amf"):
            self.hw_encoder = encoder
            self._save_config()

    def switch_overwrite_policy(self, policy):
        if policy in ("rename", "skip", "overwrite"):
            self.overwrite_policy = policy
            self._save_config()


i18n = I18n()
set_scale_provider(i18n.get_scale_factor)
apply_theme_palette(i18n.get_effective_theme())


def t(key, **kwargs):
    return i18n.t(key, **kwargs)
