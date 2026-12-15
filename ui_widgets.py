"""
ui_widgets.py - Reusable Custom Tk Widgets for Disc Ripper Pro
Provides Tooltip, AutoHideScrollbar, FlatButton, VideoCard, and LogConsole.
"""

from datetime import datetime
import os
from pathlib import Path
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import ttk
from typing import Callable, Dict, Iterable, List, Optional, Tuple

from dvd_engine import sanitize_filename
from i18n_manager import t
from ui_theme import COLORS, FONTS, scale_val
from win32_utils import position_window_on_parent, set_window_icon


# ─────────────────────────────────────────────
#  Tooltip helper
# ─────────────────────────────────────────────
class Tooltip:
    """Floating hover tooltip with theme support and automatic teardown."""

    def __init__(self, widget, text, delay_ms: int = 250):
        self.widget = widget
        self._text = text
        self._delay_ms = max(0, int(delay_ms))
        self.tip: Optional[tk.Toplevel] = None
        self._lbl: Optional[tk.Label] = None
        self._after_id = None
        widget.bind("<Enter>", self._schedule_show, add="+")
        widget.bind("<Leave>", self.hide, add="+")
        try:
            widget.bind("<Destroy>", lambda e: self.hide(), add="+")
        except Exception:
            pass

    def get_text(self) -> str:
        if callable(self._text):
            try:
                return str(self._text())
            except Exception:
                return ""
        return str(self._text) if self._text is not None else ""

    @property
    def text(self) -> str:
        return self.get_text()

    @text.setter
    def text(self, val):
        self._text = val
        if self.tip and self._lbl:
            try:
                self._lbl.configure(text=self.get_text())
            except Exception:
                pass

    def set_text(self, val):
        self.text = val

    def _schedule_show(self, _=None):
        self._cancel_pending()
        if self._delay_ms <= 0:
            self.show()
            return
        try:
            self._after_id = self.widget.after(self._delay_ms, self.show)
        except Exception:
            self.show()

    def _cancel_pending(self):
        if self._after_id is not None:
            try:
                self.widget.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None

    def show(self, _=None):
        self._after_id = None
        text = self.get_text()
        if self.tip or not text:
            return
        try:
            x = self.widget.winfo_rootx() + 10
            y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
            self.tip = tk.Toplevel(self.widget)
            self.tip.wm_overrideredirect(True)
            self.tip.wm_geometry(f"+{x}+{y}")
            self._lbl = tk.Label(
                self.tip,
                text=text,
                bg=COLORS["bg_hover"],
                fg=COLORS["text_primary"],
                font=FONTS["small"],
                padx=8,
                pady=4,
                relief="solid",
                bd=1,
                highlightthickness=0,
            )
            self._lbl.pack()
        except Exception:
            pass

    def hide(self, _=None):
        self._cancel_pending()
        if self.tip:
            try:
                self.tip.destroy()
            except Exception:
                pass
            self.tip = None
            self._lbl = None

    def update_theme(self):
        if self.tip and self._lbl:
            try:
                self._lbl.configure(
                    bg=COLORS["bg_hover"],
                    fg=COLORS["text_primary"],
                    font=FONTS["small"],
                )
            except Exception:
                pass


# ─────────────────────────────────────────────
#  Auto-hiding Scrollbar
# ─────────────────────────────────────────────
class AutoHideScrollbar(ttk.Scrollbar):
    """
    A ttk.Scrollbar with an optional stable_gutter mode (default True) that
    prevents sibling canvas width oscillation while hiding/showing scrollbars.
    """

    def __init__(self, *args, **kwargs):
        self._stable_gutter = bool(kwargs.pop("stable_gutter", True))
        super().__init__(*args, **kwargs)
        self._layout_mode: Optional[str] = None
        self._pack_kwargs: Dict = {}
        self._grid_kwargs: Dict = {}

    def grid(self, *args, **kwargs):
        self._layout_mode = "grid"
        if kwargs:
            self._grid_kwargs = dict(kwargs)
        return super().grid(*args, **kwargs)

    def pack(self, *args, **kwargs):
        self._layout_mode = "pack"
        if kwargs:
            self._pack_kwargs = dict(kwargs)
        return super().pack(*args, **kwargs)

    def set(self, first, last):
        super().set(first, last)
        if self._stable_gutter:
            return
        try:
            f_val = float(first)
            l_val = float(last)
        except Exception:
            return

        fits_all = (f_val <= 0.0 and l_val >= 1.0)
        mgr = self._layout_mode or self.winfo_manager()
        try:
            if fits_all:
                if mgr == "grid":
                    self.grid_remove()
                elif mgr == "pack":
                    self.pack_forget()
            else:
                if mgr == "grid":
                    if not self.winfo_ismapped():
                        super().grid(**self._grid_kwargs)
                elif mgr == "pack":
                    if not self.winfo_ismapped():
                        kw = dict(self._pack_kwargs) if self._pack_kwargs else {"side": "right", "fill": "y"}
                        super().pack(**kw)
        except Exception:
            pass


# ─────────────────────────────────────────────
#  Flat Button
# ─────────────────────────────────────────────
class FlatButton(tk.Frame):
    """Styled frame-based flat button with hover, active, disabled, and theme states."""

    def __init__(
        self,
        parent,
        text: str,
        command: Optional[Callable] = None,
        style: str = "primary",
        icon: str = "",
        width: Optional[int] = None,
        font=None,
        padx: Optional[int] = None,
        pady: Optional[int] = None,
        **kwargs,
    ):
        self._style = style
        bg, bg_h, fg = self._resolve_style_colors(style)
        if style == "ghost":
            super().__init__(
                parent,
                bg=bg,
                cursor="hand2",
                highlightthickness=1,
                highlightbackground=COLORS["border"],
                **kwargs,
            )
        else:
            super().__init__(parent, bg=bg, cursor="hand2", **kwargs)

        self._fg = fg
        self._bg = bg
        self._bg_h = bg_h
        self._active = False
        self._enabled = True
        self._command = command

        label_text = f"{icon}  {text}" if (icon and text) else (icon or text)
        self._lbl = tk.Label(
            self,
            text=label_text,
            font=font if font is not None else FONTS["subhead"],
            bg=bg,
            fg=fg,
            padx=scale_val(14) if padx is None else padx,
            pady=scale_val(10) if pady is None else pady,
        )
        self._lbl.pack(fill="both", expand=True)
        if width:
            self.configure(width=width)

        self._bind_interactive()

    @staticmethod
    def _resolve_style_colors(style: str) -> Tuple[str, str, str]:
        p_fg = COLORS.get("btn_primary_fg", "#FFFFFF")
        styles = {
            "primary": (COLORS["accent"], COLORS["accent_hover"], p_fg),
            "ghost": (COLORS["bg_card"], COLORS["bg_hover"], COLORS["text_primary"]),
            "danger": (COLORS["error"], "#DC2626", p_fg),
            "success": (COLORS["success"], "#16A34A", p_fg),
        }
        return styles.get(style, styles["primary"])

    def _bind_interactive(self):
        for w in (self, self._lbl):
            w.bind("<Enter>", self._on_enter)
            w.bind("<Leave>", self._on_leave)
            w.bind("<Button-1>", self._on_click)
            w.configure(cursor="hand2")

    def _unbind_interactive(self):
        for w in (self, self._lbl):
            w.unbind("<Enter>")
            w.unbind("<Leave>")
            w.unbind("<Button-1>")
            w.configure(cursor="")

    def _on_enter(self, _=None):
        if not self._enabled:
            return
        self.configure(bg=self._bg_h)
        self._lbl.configure(bg=self._bg_h)

    def _on_leave(self, _=None):
        if not self._enabled:
            return
        self.configure(bg=self._bg)
        self._lbl.configure(bg=self._bg)

    def _on_click(self, _=None):
        if self._enabled and self._command:
            self._command()

    def configure_state(self, enabled: bool = True):
        self._enabled = bool(enabled)
        if self._enabled:
            cur_fg = COLORS["accent"] if self._active else self._fg
            self.configure(bg=self._bg)
            self._lbl.configure(bg=self._bg, fg=cur_fg)
            if self._style == "ghost":
                border = COLORS["accent"] if self._active else COLORS["border"]
                self.configure(highlightbackground=border)
            self._bind_interactive()
        else:
            dis_bg = COLORS["bg_panel"] if self._style != "ghost" else COLORS["bg_card"]
            self.configure(bg=dis_bg)
            self._lbl.configure(bg=dis_bg, fg=COLORS["text_muted"])
            if self._style == "ghost":
                self.configure(highlightbackground=COLORS["border"])
            self._unbind_interactive()

    def set_text(self, text: str, icon: str = ""):
        label_text = f"{icon}  {text}" if icon else text
        self._lbl.configure(text=label_text)

    def set_active(self, active: bool = True):
        self._active = bool(active)
        if self._enabled:
            cur_fg = COLORS["accent"] if self._active else self._fg
            self._lbl.configure(fg=cur_fg)
        if self._style == "ghost":
            border_col = COLORS["accent"] if self._active else COLORS["border"]
            self.configure(highlightbackground=border_col)

    def is_active(self) -> bool:
        return bool(self._active)

    def apply_theme(self):
        bg, bg_h, fg = self._resolve_style_colors(self._style)
        self._bg = bg
        self._bg_h = bg_h
        self._fg = fg
        if self._enabled:
            self.configure(bg=bg)
            cur_fg = COLORS["accent"] if self._active else fg
            self._lbl.configure(bg=bg, fg=cur_fg)
            if self._style == "ghost":
                border = COLORS["accent"] if self._active else COLORS["border"]
                self.configure(highlightthickness=1, highlightbackground=border)
        else:
            dis_bg = COLORS["bg_panel"] if self._style != "ghost" else COLORS["bg_card"]
            self.configure(bg=dis_bg)
            self._lbl.configure(bg=dis_bg, fg=COLORS["text_muted"])
            if self._style == "ghost":
                self.configure(highlightthickness=1, highlightbackground=COLORS["border"])


# ─────────────────────────────────────────────
#  Video Card Widget (Track / Title + Lazy Chapters)
# ─────────────────────────────────────────────
class VideoCard(tk.Frame):
    """High-performance card displaying a VCD track or DVD title with lazy chapter rows and status badges."""

    AUTO_COLLAPSE_THRESHOLD = 12

    def __init__(
        self,
        parent,
        info: dict,
        index: int,
        on_toggle: Callable,
        on_chapter_toggle: Optional[Callable] = None,
        on_shift_toggle: Optional[Callable] = None,
        on_shift_chapter_toggle: Optional[Callable] = None,
        **kwargs,
    ):
        super().__init__(
            parent,
            bg=COLORS["bg_card"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
            padx=scale_val(14),
            pady=scale_val(10),
            **kwargs,
        )
        self.info = info
        self.index = index
        self.on_toggle = on_toggle
        self.on_chapter_toggle = on_chapter_toggle
        self.on_shift_toggle = on_shift_toggle
        self.on_shift_chapter_toggle = on_shift_chapter_toggle

        self._selected = False
        self._is_hovered = False
        self._chapters_expanded = False
        self._chapters_built = False
        self._chap_batch_job = None
        self._chapter_vars: Dict[int, tk.BooleanVar] = {}
        self._chapter_name_labels: Dict[int, tk.Label] = {}
        self._chapter_status_labels: Dict[int, tk.Label] = {}
        self._chapter_reveal_btns: Dict[int, tk.Button] = {}
        self._chapter_rows: List[tk.Frame] = []
        self._chapter_header_frame: Optional[tk.Frame] = None
        self._selected_chapter_count = 0

        self._status = ""
        self._status_detail = ""
        self._output_path: Optional[str] = None
        self._reveal_btn: Optional[tk.Button] = None

        # Pre-populate lightweight chapter BooleanVars without instantiating Tk rows yet
        for ch in self.info.get("chapters_data", []):
            c_num = int(ch.get("chapter_number", 1))
            self._chapter_vars[c_num] = tk.BooleanVar(value=False)

        self._build_header()
        self._bind_all()

    def _build_header(self):
        # Left checkbox container
        self._chk_var = tk.BooleanVar(value=False)
        self._chk_frame = tk.Frame(self, bg=COLORS["bg_card"])
        self._chk_frame.pack(side="left", anchor="n", padx=(0, scale_val(12)), pady=(scale_val(2), 0))

        self._chk = tk.Checkbutton(
            self._chk_frame,
            variable=self._chk_var,
            bg=COLORS["bg_card"],
            activebackground=COLORS["bg_hover"],
            fg=COLORS["accent"],
            selectcolor=COLORS["bg_card"],
            cursor="hand2",
            relief="flat",
            bd=0,
        )
        self._chk.bind("<ButtonRelease-1>", self._on_main_chk_click)
        self._chk.pack()

        # Right content container
        self._content_frame = tk.Frame(self, bg=COLORS["bg_card"])
        self._content_frame.pack(side="left", fill="both", expand=True)

        # Row 1: filename + status pill + reveal button + size pill + rename button
        self._row1 = tk.Frame(self._content_frame, bg=COLORS["bg_card"])
        self._row1.pack(fill="x")

        display_name = self.info.get("custom_stem") or self.info.get("filename", "Track")
        icon = "📀" if self.info.get("disc_type") == "DVD" else "📼"
        self._filename_lbl = tk.Label(
            self._row1,
            text=f"{icon}  {display_name}",
            font=FONTS["subhead"],
            bg=COLORS["bg_card"],
            fg=COLORS["text_primary"],
            anchor="w",
        )
        self._filename_lbl.pack(side="left", fill="x", expand=True)

        # Rename button (far right)
        self._rename_btn = tk.Button(
            self._row1,
            text="✏",
            font=FONTS["small_bold"],
            bg=COLORS["bg_card"],
            fg=COLORS.get("rename_btn", "#38BDF8"),
            relief="flat",
            bd=0,
            padx=scale_val(6),
            pady=0,
            cursor="hand2",
            activebackground=COLORS["bg_hover"],
            activeforeground=COLORS.get("rename_btn_hover", "#7DD3FC"),
            command=self._on_rename,
        )
        self._rename_btn.pack(side="right", padx=(scale_val(4), 0))
        Tooltip(self._rename_btn, lambda: t("rename.title"))

        # Size pill
        size_mb = self.info.get("size_mb")
        size_txt = f"{size_mb:.0f} MB" if isinstance(size_mb, (int, float)) and size_mb > 0 else "—"
        self._size_lbl = tk.Label(
            self._row1,
            text=size_txt,
            font=FONTS["badge"],
            bg=COLORS["accent_dim"],
            fg=COLORS.get("badge_fg", COLORS["text_primary"]),
            padx=scale_val(8),
            pady=scale_val(2),
        )
        self._size_lbl.pack(side="right", padx=(scale_val(6), 0))

        # Status badge (hidden until status set)
        self._status_lbl = tk.Label(
            self._row1,
            text="",
            font=FONTS["tiny"],
            bg=COLORS["bg_card"],
            fg=COLORS["text_secondary"],
            padx=scale_val(7),
            pady=scale_val(2),
        )
        self._status_tip = Tooltip(self._status_lbl, "")

        # Row 2: metadata + chapters toggle (packed right-first so button is never clipped)
        self._row2 = tk.Frame(self._content_frame, bg=COLORS["bg_card"])
        self._row2.pack(fill="x", pady=(scale_val(4), 0))

        chapters_data = self.info.get("chapters_data", [])
        if self.info.get("disc_type") == "DVD" and len(chapters_data) > 1:
            auto_expand = len(chapters_data) <= self.AUTO_COLLAPSE_THRESHOLD
            arrow = "▲" if auto_expand else "▼"
            self._expand_btn = tk.Button(
                self._row2,
                text=f"📑 {len(chapters_data)} Chapters {arrow}",
                font=FONTS["small_bold"],
                bg=COLORS["bg_hover"],
                fg=COLORS["accent"],
                relief="flat",
                bd=0,
                padx=scale_val(8),
                pady=scale_val(2),
                cursor="hand2",
                activebackground=COLORS["bg_dark"],
                activeforeground=COLORS["accent"],
                command=self._toggle_chapters,
            )
            self._expand_btn.pack(side="right", padx=(scale_val(8), 0))

        meta_parts = self._format_metadata_parts()
        self._meta_lbl = tk.Label(
            self._row2,
            text="  ·  ".join(meta_parts),
            font=FONTS["small"],
            bg=COLORS["bg_card"],
            fg=COLORS["text_secondary"],
            anchor="w",
            justify="left",
        )
        self._meta_lbl.pack(side="left", fill="x", expand=True)

        # Chapter container
        if self.info.get("disc_type") == "DVD" and len(chapters_data) > 1:
            self._chapters_container = tk.Frame(self._content_frame, bg=COLORS["bg_card"])
            if len(chapters_data) <= self.AUTO_COLLAPSE_THRESHOLD:
                self.expand_chapters(True)

    def _format_metadata_parts(self) -> List[str]:
        parts: List[str] = []
        dur_str = self.info.get("duration_str")
        if dur_str:
            parts.append(f"⏱ {dur_str}")
        else:
            dur = self.info.get("duration", 0)
            if dur:
                m, s = divmod(int(dur), 60)
                h, m = divmod(m, 60)
                parts.append(f"⏱ {h}:{m:02d}:{s:02d}" if h else f"⏱ {m:02d}:{s:02d}")
        w = self.info.get("width")
        h = self.info.get("height")
        if w and h:
            parts.append(f"📐 {w}×{h}")
        if self.info.get("disc_type") == "DVD":
            ch_count = self.info.get("chapter_count") or len(self.info.get("chapters_data", []))
            if ch_count:
                parts.append(f"📑 {ch_count} ch")
            a_cnt = len(self.info.get("audio_tracks", [])) or len(self.info.get("audio_streams", []))
            if a_cnt:
                parts.append(f"🔊 {a_cnt} audio")
            sub_cnt = len(self.info.get("subtitle_tracks", []))
            if sub_cnt:
                parts.append(f"💬 {sub_cnt} sub")
        else:
            if self.info.get("codec"):
                parts.append(f"🎞 {self.info['codec']}")
            if self.info.get("fps"):
                parts.append(f"{self.info['fps']}")
        return parts

    def _on_main_chk_click(self, event):
        shift_held = bool(getattr(event, "state", 0) & 0x0001)
        # Toggle occurs natively right before/during ButtonRelease-1; defer so _chk_var reflects new state
        def _after_toggle():
            val = bool(self._chk_var.get())
            if shift_held and self.on_shift_toggle:
                self._selected = val
                self._update_highlight()
                self.on_shift_toggle(self.index, val)
            else:
                self._toggle()
        self.after_idle(_after_toggle)

    def _cancel_chapter_batch(self):
        if self._chap_batch_job is not None:
            try:
                self.after_cancel(self._chap_batch_job)
            except Exception:
                pass
            self._chap_batch_job = None

    def _render_chapter_row(self, ch: dict):
        c_num = int(ch.get("chapter_number", 1))
        c_dur = float(ch.get("duration", 0.0))
        is_valid_timing = bool(ch.get("is_valid_timing", True)) and (c_dur > 0.0)
        if c_num not in self._chapter_vars:
            self._chapter_vars[c_num] = tk.BooleanVar(value=False)
        var = self._chapter_vars[c_num]

        row = tk.Frame(self._chapters_container, bg=COLORS["bg_card"], padx=scale_val(8), pady=scale_val(3))
        row.pack(fill="x")
        self._chapter_rows.append(row)

        cb = tk.Checkbutton(
            row,
            variable=var,
            bg=COLORS["bg_card"],
            activebackground=COLORS["bg_hover"],
            fg=COLORS["accent"],
            selectcolor=COLORS["bg_card"],
            cursor="hand2" if is_valid_timing else "arrow",
            relief="flat",
            bd=0,
        )
        if not is_valid_timing:
            cb.configure(state="disabled")
        else:
            cb.bind("<ButtonRelease-1>", lambda e, cn=c_num: self._on_chapter_chk_click(e, cn))
        cb.pack(side="left")

        display_name = ch.get("custom_stem") or ch.get("name") or f"Chapter {c_num:02d}"
        name_lbl = tk.Label(
            row,
            text=display_name,
            font=FONTS["small_bold"],
            bg=COLORS["bg_card"],
            fg=COLORS["text_primary"] if is_valid_timing else COLORS["text_muted"],
        )
        name_lbl.pack(side="left", padx=(scale_val(6), scale_val(10)))
        self._chapter_name_labels[c_num] = name_lbl

        range_text = f"{ch.get('start_str', '0:00')} → {ch.get('end_str', '')}"
        range_lbl = tk.Label(
            row,
            text=range_text,
            font=FONTS["mono"],
            bg=COLORS["bg_card"],
            fg=COLORS["text_secondary"],
        )
        range_lbl.pack(side="left", padx=scale_val(8))

        if is_valid_timing:
            ch_rename_btn = tk.Button(
                row,
                text="✏",
                font=FONTS["small_bold"],
                bg=COLORS["bg_card"],
                fg=COLORS.get("rename_btn", "#38BDF8"),
                relief="flat",
                bd=0,
                cursor="hand2",
                activebackground=COLORS["bg_hover"],
                activeforeground=COLORS.get("rename_btn_hover", "#7DD3FC"),
                command=lambda cn=c_num: self._on_rename_chapter(cn),
            )
            ch_rename_btn.pack(side="right", padx=(scale_val(4), scale_val(6)))

        st_lbl = tk.Label(
            row, text="", font=FONTS["tiny"], bg=COLORS["bg_card"], fg=COLORS["text_muted"], padx=scale_val(4)
        )
        self._chapter_status_labels[c_num] = st_lbl

        if not is_valid_timing:
            dur_lbl = tk.Label(
                row, text="⏱ Invalid Timing (0.0s)",
                font=FONTS["small"], bg=COLORS["bg_card"], fg=COLORS["warning"],
            )
        else:
            dur_lbl = tk.Label(
                row, text=f"⏱ {ch.get('duration_str', '')}",
                font=FONTS["small"], bg=COLORS["bg_card"], fg=COLORS["accent"],
            )
        dur_lbl.pack(side="right", padx=scale_val(6))

    def _build_chapters(self):
        if not hasattr(self, "_chapters_container"):
            return
        if self._chapters_built and self._chapter_rows:
            return

        self._cancel_chapter_batch()
        for w in self._chapters_container.winfo_children():
            w.destroy()
        self._chapter_rows.clear()
        self._chapter_name_labels.clear()
        self._chapter_status_labels.clear()
        self._chapter_reveal_btns.clear()

        chapters = self.info.get("chapters_data", [])
        if not chapters:
            return

        header = tk.Frame(self._chapters_container, bg=COLORS["bg_dark"], padx=scale_val(8), pady=scale_val(4))
        header.pack(fill="x", pady=(scale_val(4), scale_val(2)))
        self._chapter_header_frame = header
        tk.Label(
            header, text="Chapter", font=FONTS["badge"],
            bg=COLORS["bg_dark"], fg=COLORS["text_secondary"],
        ).pack(side="left", padx=(scale_val(28), scale_val(10)))
        tk.Label(
            header, text="Time Range", font=FONTS["badge"],
            bg=COLORS["bg_dark"], fg=COLORS["text_secondary"],
        ).pack(side="left", padx=scale_val(10))
        tk.Label(
            header, text="Duration", font=FONTS["badge"],
            bg=COLORS["bg_dark"], fg=COLORS["text_secondary"],
        ).pack(side="right", padx=scale_val(10))

        chunk_size = 15
        for ch in chapters[:chunk_size]:
            self._render_chapter_row(ch)
        self._chapters_built = True

        if len(chapters) > chunk_size:
            def _render_next(start_idx: int):
                self._chap_batch_job = None
                try:
                    if not self.winfo_exists() or not self._chapters_expanded:
                        return
                except Exception:
                    return
                end_idx = start_idx + chunk_size
                for ch in chapters[start_idx:end_idx]:
                    self._render_chapter_row(ch)
                if end_idx < len(chapters):
                    self._chap_batch_job = self.after(1, lambda: _render_next(end_idx))

            self._chap_batch_job = self.after(1, lambda: _render_next(chunk_size))

    def _on_chapter_chk_click(self, event, c_num: int):
        shift_held = bool(getattr(event, "state", 0) & 0x0001)

        def _after_toggle():
            if shift_held and self.on_shift_chapter_toggle:
                val = bool(self._chapter_vars[c_num].get())
                if val:
                    self._chk_var.set(False)
                    self._selected = False
                self._recompute_selected_chapter_count()
                self._update_highlight()
                self.on_shift_chapter_toggle(self.index, c_num, val)
            else:
                self._on_chapter_cb(c_num)

        self.after_idle(_after_toggle)

    def _toggle_chapters(self):
        self.expand_chapters(not self._chapters_expanded)

    def toggle_chapters(self, expand: bool = True):
        self.expand_chapters(expand)

    def expand_chapters(self, expand: bool = True):
        if not hasattr(self, "_chapters_container") or not self.info.get("chapters_data"):
            return
        chaps = self.info.get("chapters_data", [])
        if expand and not self._chapters_expanded:
            if not self._chapters_built:
                self._build_chapters()
            self._chapters_container.pack(fill="x", pady=(scale_val(6), 0))
            self._chapters_expanded = True
            if hasattr(self, "_expand_btn"):
                self._expand_btn.configure(text=f"📑 {len(chaps)} Chapters ▲")
        elif not expand and self._chapters_expanded:
            self._cancel_chapter_batch()
            self._chapters_container.pack_forget()
            self._chapters_expanded = False
            if hasattr(self, "_expand_btn"):
                self._expand_btn.configure(text=f"📑 {len(chaps)} Chapters ▼")

    def _recompute_selected_chapter_count(self) -> int:
        self._selected_chapter_count = sum(1 for v in self._chapter_vars.values() if v.get())
        return self._selected_chapter_count

    def _update_highlight(self):
        is_sel = self._selected or (self._selected_chapter_count > 0)
        if is_sel:
            self._is_hovered = False
        border = COLORS["accent"] if is_sel else COLORS["border"]
        bg = COLORS.get("bg_card_selected", COLORS["bg_card"]) if is_sel else COLORS["bg_card"]
        self._set_header_surface_bg(bg, border)

    def _set_header_surface_bg(self, bg: str, border: str):
        self.configure(bg=bg, highlightbackground=border)
        for w in (
            getattr(self, "_chk_frame", None),
            getattr(self, "_content_frame", None),
            getattr(self, "_row1", None),
            getattr(self, "_row2", None),
            getattr(self, "_filename_lbl", None),
            getattr(self, "_meta_lbl", None),
        ):
            if w is not None:
                try:
                    w.configure(bg=bg)
                except Exception:
                    pass
        if hasattr(self, "_chk"):
            try:
                self._chk.configure(bg=bg, selectcolor=bg)
            except Exception:
                pass
        if hasattr(self, "_rename_btn"):
            try:
                self._rename_btn.configure(bg=bg)
            except Exception:
                pass

    def _on_chapter_cb(self, c_num: int):
        val = bool(self._chapter_vars[c_num].get())
        if val:
            self._chk_var.set(False)
            self._selected = False
        self._recompute_selected_chapter_count()
        self._update_highlight()
        if self.on_chapter_toggle:
            self.on_chapter_toggle(self.index, c_num, val)

    def _bind_all(self):
        # Bind Enter/Leave only on outer card to avoid child boundary flicker
        self.bind("<Enter>", self._hover_on, add="+")
        self.bind("<Leave>", self._hover_off, add="+")
        self.bind("<Destroy>", lambda _e: self._cancel_chapter_batch(), add="+")

    def _hover_on(self, _=None):
        if self._selected or self._selected_chapter_count > 0 or self._is_hovered:
            return
        self._is_hovered = True
        self._set_header_surface_bg(COLORS["bg_hover"], COLORS["border_accent"])

    def _hover_off(self, event=None):
        if not self._is_hovered:
            return
        if event is not None and hasattr(event, "x_root") and hasattr(event, "y_root"):
            try:
                rx, ry = self.winfo_rootx(), self.winfo_rooty()
                rw, rh = self.winfo_width(), self.winfo_height()
                if rx <= event.x_root < rx + rw and ry <= event.y_root < ry + rh:
                    return
            except Exception:
                pass
        self._is_hovered = False
        if not (self._selected or self._selected_chapter_count > 0):
            self._set_header_surface_bg(COLORS["bg_card"], COLORS["border"])

    def _toggle(self):
        self._selected = bool(self._chk_var.get())
        if self._selected:
            self.clear_all_chapters(notify=False)
        self._update_highlight()
        self.on_toggle(self.index, self._selected)

    def set_selected(self, val: bool):
        self._chk_var.set(bool(val))
        self._selected = bool(val)
        self._update_highlight()

    def set_title_selected(self, val: bool):
        self.set_selected(val)

    def clear_all_chapters(self, notify: bool = True):
        for c_num, var in self._chapter_vars.items():
            if var.get():
                var.set(False)
                if notify and self.on_chapter_toggle:
                    self.on_chapter_toggle(self.index, c_num, False)
        self._selected_chapter_count = 0
        self._update_highlight()

    def select_all_chapters(self, notify: bool = False):
        chaps_data = {int(c.get("chapter_number", 1)): c for c in self.info.get("chapters_data", [])}
        if not self._chapter_vars and chaps_data:
            for c_num in chaps_data:
                self._chapter_vars[c_num] = tk.BooleanVar(value=False)

        self._chk_var.set(False)
        self._selected = False
        count = 0
        for c_num, var in self._chapter_vars.items():
            ch = chaps_data.get(c_num, {})
            c_dur = float(ch.get("duration", 0.0))
            is_valid = bool(ch.get("is_valid_timing", True)) and (c_dur > 0.0)
            if not is_valid:
                var.set(False)
                continue
            if not var.get():
                var.set(True)
                if notify and self.on_chapter_toggle:
                    self.on_chapter_toggle(self.index, c_num, True)
            count += 1
        self._selected_chapter_count = count
        self._update_highlight()

    def set_chapter_selected(self, c_num: int, val: bool):
        if c_num not in self._chapter_vars and self.info.get("chapters_data"):
            self._chapter_vars[c_num] = tk.BooleanVar(value=False)
        if c_num in self._chapter_vars:
            self._chapter_vars[c_num].set(bool(val))
        self._recompute_selected_chapter_count()
        self._update_highlight()

    def set_status(self, status: str, detail: str = "", output_path: Optional[str] = None):
        """Update visual status pill for this title/track card."""
        self._status = status or ""
        self._status_detail = detail or ""
        self._output_path = output_path
        if not hasattr(self, "_status_lbl"):
            return

        if not self._status:
            self._status_lbl.pack_forget()
            if self._reveal_btn is not None:
                self._reveal_btn.pack_forget()
            return

        badge_cfg = {
            "queued": ("⏳ Queued", COLORS["bg_hover"], COLORS["text_secondary"]),
            "ripping": (detail or "⚡ Ripping...", COLORS["accent_dim"], COLORS["accent"]),
            "done": ("✓ Done", COLORS.get("success_dim", COLORS["bg_hover"]), COLORS["success"]),
            "error": ("✗ Error", COLORS.get("error_dim", COLORS["bg_hover"]), COLORS["error"]),
            "skipped": ("↷ Skipped", COLORS.get("warning_dim", COLORS["bg_hover"]), COLORS["warning"]),
        }
        txt, bg_c, fg_c = badge_cfg.get(self._status, (self._status, COLORS["bg_hover"], COLORS["text_secondary"]))
        self._status_lbl.configure(text=txt, bg=bg_c, fg=fg_c)
        self._status_lbl.pack(side="right", padx=(scale_val(6), 0), before=self._size_lbl)
        if hasattr(self, "_status_tip"):
            self._status_tip.text = detail or txt

        if self._status == "done" and output_path and os.path.exists(output_path):
            if self._reveal_btn is None:
                self._reveal_btn = tk.Button(
                    self._row1,
                    text="📂",
                    font=FONTS["small"],
                    bg=COLORS["bg_card"],
                    fg=COLORS["accent"],
                    relief="flat",
                    bd=0,
                    padx=scale_val(4),
                    pady=0,
                    cursor="hand2",
                    activebackground=COLORS["bg_hover"],
                    command=lambda: self._reveal_file(self._output_path),
                )
                Tooltip(self._reveal_btn, lambda: t("output.open_folder"))
            self._reveal_btn.pack(side="right", padx=(scale_val(4), 0), before=self._rename_btn)
        elif self._reveal_btn is not None:
            self._reveal_btn.pack_forget()

    def set_chapter_status(self, c_num: int, status: str, detail: str = "", output_path: Optional[str] = None):
        """Update visual status pill for a specific chapter row if built."""
        if c_num not in self._chapter_status_labels:
            return
        lbl = self._chapter_status_labels[c_num]
        if not status:
            lbl.pack_forget()
            return
        badge_cfg = {
            "queued": ("⏳", COLORS["text_muted"]),
            "ripping": ("⚡", COLORS["accent"]),
            "done": ("✓", COLORS["success"]),
            "error": ("✗", COLORS["error"]),
            "skipped": ("↷", COLORS["warning"]),
        }
        txt, fg_c = badge_cfg.get(status, (status, COLORS["text_secondary"]))
        lbl.configure(text=txt, fg=fg_c, bg=COLORS["bg_card"])
        lbl.pack(side="right", padx=scale_val(4))

    @staticmethod
    def _reveal_file(path: Optional[str]):
        if not path:
            return
        try:
            if sys.platform == "win32" and os.path.isfile(path):
                subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
            elif os.path.exists(path):
                os.startfile(os.path.dirname(path) if os.path.isfile(path) else path)
        except Exception:
            pass

    @property
    def video_info(self) -> dict:
        return self.info

    @property
    def selected(self) -> bool:
        return bool(self._chk_var.get())

    def is_selected(self) -> bool:
        return self.selected

    def are_any_chapters_selected(self) -> bool:
        return self._recompute_selected_chapter_count() > 0

    def set_custom_name(self, name: str):
        clean = sanitize_filename(name, fallback=self.info.get("filename", "Title"))
        self.info["custom_stem"] = clean
        self.info["filename"] = clean
        icon = "📀" if self.info.get("disc_type") == "DVD" else "📼"
        if hasattr(self, "_filename_lbl"):
            self._filename_lbl.configure(text=f"{icon}  {clean}")

    def apply_theme(self):
        """Re-apply theme colors in-place without destroying existing chapter rows."""
        self._update_highlight()
        if hasattr(self, "_filename_lbl"):
            self._filename_lbl.configure(fg=COLORS["text_primary"])
        if hasattr(self, "_size_lbl"):
            self._size_lbl.configure(
                bg=COLORS["accent_dim"],
                fg=COLORS.get("badge_fg", COLORS["text_primary"]),
            )
        if hasattr(self, "_meta_lbl"):
            self._meta_lbl.configure(fg=COLORS["text_secondary"])
        if hasattr(self, "_chk"):
            self._chk.configure(activebackground=COLORS["bg_hover"], fg=COLORS["accent"])
        if hasattr(self, "_rename_btn"):
            self._rename_btn.configure(
                fg=COLORS.get("rename_btn", "#38BDF8"),
                activebackground=COLORS["bg_hover"],
                activeforeground=COLORS.get("rename_btn_hover", "#7DD3FC"),
            )
        if hasattr(self, "_expand_btn"):
            self._expand_btn.configure(
                bg=COLORS["bg_hover"],
                fg=COLORS["accent"],
                activebackground=COLORS["bg_dark"],
                activeforeground=COLORS["accent"],
            )
        if self._status:
            self.set_status(self._status, self._status_detail, self._output_path)

        if hasattr(self, "_chapters_container"):
            self._chapters_container.configure(bg=COLORS["bg_card"])
        if self._chapter_header_frame is not None:
            try:
                self._chapter_header_frame.configure(bg=COLORS["bg_dark"])
                for lbl in self._chapter_header_frame.winfo_children():
                    lbl.configure(bg=COLORS["bg_dark"], fg=COLORS["text_secondary"])
            except Exception:
                pass
        for r in self._chapter_rows:
            try:
                r.configure(bg=COLORS["bg_card"])
                for child in r.winfo_children():
                    if isinstance(child, tk.Checkbutton):
                        child.configure(
                            bg=COLORS["bg_card"],
                            activebackground=COLORS["bg_hover"],
                            fg=COLORS["accent"],
                            selectcolor=COLORS["bg_card"],
                        )
                    elif isinstance(child, tk.Button):
                        child.configure(
                            bg=COLORS["bg_card"],
                            fg=COLORS.get("rename_btn", "#38BDF8"),
                            activebackground=COLORS["bg_hover"],
                            activeforeground=COLORS.get("rename_btn_hover", "#7DD3FC"),
                        )
                    elif isinstance(child, tk.Label):
                        child.configure(bg=COLORS["bg_card"])
            except Exception:
                pass
        for name_lbl in self._chapter_name_labels.values():
            try:
                name_lbl.configure(fg=COLORS["text_primary"])
            except Exception:
                pass

    def _on_rename(self):
        """Inline rename dialog — let user pick a new output stem for this file."""
        parent_top = self.winfo_toplevel()
        dlg = tk.Toplevel(parent_top)
        dlg.withdraw()
        dlg.title(t("rename.title"))
        dlg.configure(bg=COLORS["bg_panel"])
        dlg.resizable(False, False)
        set_window_icon(dlg)

        stem = self.info.get("custom_stem") or Path(self.info["filename"]).stem
        self._rename_inst_lbl = tk.Label(
            dlg,
            text=t("rename.inst"),
            font=FONTS["body"],
            bg=COLORS["bg_panel"],
            fg=COLORS["text_secondary"],
        )
        self._rename_inst_lbl.pack(padx=24, pady=(20, 6), anchor="w")

        entry_var = tk.StringVar(value=stem)
        entry = tk.Entry(
            dlg,
            textvariable=entry_var,
            font=FONTS["body"],
            width=36,
            bg=COLORS.get("bg_input", COLORS["bg_card"]),
            fg=COLORS["text_primary"],
            insertbackground=COLORS["accent"],
            relief="flat",
            bd=6,
        )
        entry.pack(padx=24, pady=(0, 4))
        entry.select_range(0, "end")
        entry.focus_set()

        btn_row = tk.Frame(dlg, bg=COLORS["bg_panel"])
        btn_row.pack(padx=24, pady=(8, 20), fill="x")

        def apply():
            new_stem = entry_var.get().strip()
            if new_stem:
                clean_stem = sanitize_filename(new_stem, fallback=stem)
                self.set_custom_name(clean_stem)
            dlg.destroy()

        btn_fg = COLORS.get("btn_primary_fg", "#FFFFFF")
        self._rename_apply_btn = tk.Button(
            btn_row,
            text=t("rename.apply"),
            font=FONTS["body"],
            bg=COLORS["accent"],
            fg=btn_fg,
            activebackground=COLORS["accent_hover"],
            activeforeground=btn_fg,
            relief="flat",
            bd=0,
            padx=20,
            pady=6,
            cursor="hand2",
            command=apply,
        )
        self._rename_apply_btn.pack(side="left", padx=(0, 8))
        self._rename_cancel_btn = tk.Button(
            btn_row,
            text=t("rename.cancel"),
            font=FONTS["body"],
            bg=COLORS["bg_card"],
            fg=COLORS["text_secondary"],
            activebackground=COLORS["bg_hover"],
            activeforeground=COLORS["text_primary"],
            relief="flat",
            bd=0,
            padx=20,
            pady=6,
            cursor="hand2",
            command=dlg.destroy,
        )
        self._rename_cancel_btn.pack(side="left")

        dlg.bind("<Return>", lambda e: apply())
        dlg.bind("<Escape>", lambda e: dlg.destroy())

        position_window_on_parent(dlg, parent_top)
        dlg.grab_set()

    def _on_rename_chapter(self, c_num: int):
        """Single-item rename dialog for an individual chapter."""
        ch = None
        for item in self.info.get("chapters_data", []):
            if int(item.get("chapter_number", 1)) == c_num:
                ch = item
                break
        if not ch:
            return

        parent_top = self.winfo_toplevel()
        dlg = tk.Toplevel(parent_top)
        dlg.withdraw()
        dlg.title(t("rename.chapter_title"))
        dlg.configure(bg=COLORS["bg_panel"])
        dlg.resizable(False, False)
        set_window_icon(dlg)

        current_name = ch.get("custom_stem") or ch.get("name") or f"Chapter {c_num:02d}"
        tk.Label(
            dlg,
            text=t("rename.chapter_inst"),
            font=FONTS["body"],
            bg=COLORS["bg_panel"],
            fg=COLORS["text_secondary"],
        ).pack(padx=24, pady=(20, 6), anchor="w")

        entry_var = tk.StringVar(value=current_name)
        entry = tk.Entry(
            dlg,
            textvariable=entry_var,
            font=FONTS["body"],
            width=36,
            bg=COLORS.get("bg_input", COLORS["bg_card"]),
            fg=COLORS["text_primary"],
            insertbackground=COLORS["accent"],
            relief="flat",
            bd=6,
        )
        entry.pack(padx=24, pady=(0, 4))
        entry.select_range(0, "end")
        entry.focus_set()

        btn_row = tk.Frame(dlg, bg=COLORS["bg_panel"])
        btn_row.pack(padx=24, pady=(8, 20), fill="x")

        def apply():
            new_stem = entry_var.get().strip()
            if new_stem:
                clean_stem = sanitize_filename(new_stem, fallback=f"Chapter_{c_num:02d}")
                ch["custom_stem"] = clean_stem
                ch["name"] = clean_stem
                self.update_chapter_name_display(c_num, clean_stem)
            dlg.destroy()

        btn_fg = COLORS.get("btn_primary_fg", "#FFFFFF")
        tk.Button(
            btn_row,
            text=t("rename.apply"),
            font=FONTS["body"],
            bg=COLORS["accent"],
            fg=btn_fg,
            activebackground=COLORS["accent_hover"],
            activeforeground=btn_fg,
            relief="flat",
            bd=0,
            padx=20,
            pady=6,
            cursor="hand2",
            command=apply,
        ).pack(side="left", padx=(0, 8))
        tk.Button(
            btn_row,
            text=t("rename.cancel"),
            font=FONTS["body"],
            bg=COLORS["bg_card"],
            fg=COLORS["text_secondary"],
            activebackground=COLORS["bg_hover"],
            activeforeground=COLORS["text_primary"],
            relief="flat",
            bd=0,
            padx=20,
            pady=6,
            cursor="hand2",
            command=dlg.destroy,
        ).pack(side="left")

        dlg.bind("<Return>", lambda e: apply())
        dlg.bind("<Escape>", lambda e: dlg.destroy())

        position_window_on_parent(dlg, parent_top)
        dlg.grab_set()

    def update_chapter_name_display(self, c_num: int, new_name: str):
        for ch in self.info.get("chapters_data", []):
            if int(ch.get("chapter_number", 1)) == c_num:
                ch["custom_stem"] = new_name
                ch["name"] = new_name
                break
        if c_num in self._chapter_name_labels:
            try:
                self._chapter_name_labels[c_num].configure(text=new_name)
            except Exception:
                pass


# ─────────────────────────────────────────────
#  Log Console Widget (Bounded Ring Buffer)
# ─────────────────────────────────────────────
class LogConsole(tk.Frame):
    """Scrollable log text console capped at max_lines with batched insert support."""

    def __init__(self, parent, max_lines: int = 2000, **kwargs):
        super().__init__(parent, bg=COLORS["bg_dark"], **kwargs)
        self._max_lines = max(200, int(max_lines))
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)

        self._text = tk.Text(
            self,
            bg=COLORS["bg_dark"],
            fg=COLORS["text_secondary"],
            font=FONTS["mono"],
            relief="flat",
            bd=0,
            state="disabled",
            wrap="word",
            height=3,
            insertbackground=COLORS["accent"],
        )
        sb = AutoHideScrollbar(self, orient="vertical", command=self._text.yview)
        self._text.configure(yscrollcommand=sb.set)
        self._text.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")

        self._configure_tags()

    def _configure_tags(self):
        self._text.tag_configure("info", foreground=COLORS["text_secondary"])
        self._text.tag_configure("success", foreground=COLORS["success"])
        self._text.tag_configure("warning", foreground=COLORS["warning"])
        self._text.tag_configure("error", foreground=COLORS["error"])
        self._text.tag_configure("accent", foreground=COLORS["accent"])

    def apply_theme(self):
        self.configure(bg=COLORS["bg_dark"])
        self._text.configure(
            bg=COLORS["bg_dark"],
            fg=COLORS["text_secondary"],
            insertbackground=COLORS["accent"],
        )
        self._configure_tags()

    @staticmethod
    def _format_entry(message: str, level: str) -> str:
        ts = datetime.now().strftime("%H:%M:%S")
        icons = {"info": "●", "success": "✓", "warning": "⚠", "error": "✗", "accent": "►"}
        icon = icons.get(level, "●")
        safe_msg = str(message).encode("utf-8", errors="replace").decode("utf-8")
        return f"[{ts}]  {icon}  {safe_msg}\n"

    def _trim_excess_lines(self):
        try:
            end_index = self._text.index("end-1c")
            line_count = int(end_index.split(".")[0])
            if line_count > self._max_lines:
                drop_to = line_count - self._max_lines + 1
                self._text.delete("1.0", f"{drop_to}.0")
        except Exception:
            pass

    def log(self, message, level: str = "info"):
        if threading.current_thread() is not threading.main_thread():
            try:
                self.after(0, lambda m=message, l=level: self.log(m, l))
            except Exception:
                pass
            return
        line = self._format_entry(message, level)
        try:
            self._text.configure(state="normal")
            self._text.insert("end", line, level)
            self._trim_excess_lines()
            self._text.see("end")
            self._text.configure(state="disabled")
        except Exception:
            pass

    def log_batch(self, entries: Iterable[Tuple[str, str]]):
        """Insert multiple (message, level) pairs in one Tk text lock cycle."""
        batch = list(entries)
        if not batch:
            return
        if threading.current_thread() is not threading.main_thread():
            try:
                self.after(0, lambda b=batch: self.log_batch(b))
            except Exception:
                pass
            return
        try:
            self._text.configure(state="normal")
            for msg, lvl in batch:
                self._text.insert("end", self._format_entry(msg, lvl), lvl)
            self._trim_excess_lines()
            self._text.see("end")
            self._text.configure(state="disabled")
        except Exception:
            pass

    def clear(self):
        if threading.current_thread() is not threading.main_thread():
            try:
                self.after(0, self.clear)
            except Exception:
                pass
            return
        try:
            self._text.configure(state="normal")
            self._text.delete("1.0", "end")
            self._text.configure(state="disabled")
        except Exception:
            pass
