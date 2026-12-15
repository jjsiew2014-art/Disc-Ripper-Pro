"""
ui_dialogs.py - Extracted Top-Level Dialogs for Disc Ripper Pro
Provides DiscHealthModeDialog, DiscHealthProgressDialog, DiscHealthResultDialog,
SettingsDialog / open_settings_dialog, and BatchRenameDialog / open_batch_rename_dialog.
"""

import ctypes
import sys
import os
import tkinter as tk
from tkinter import ttk
from typing import Dict, List, Optional

import dvd_diagnostics
import dvd_engine
from dvd_engine import sanitize_filename
from i18n_manager import i18n, t
from ui_theme import (
    APP_NAME,
    APP_VERSION,
    COLORS,
    FONTS,
    font_point_size,
    scale_val,
    set_window_dark_mode,
)
from ui_widgets import AutoHideScrollbar, Tooltip
from win32_utils import (
    get_header_icon,
    get_monitor_work_area,
    position_window_on_parent,
    set_window_icon,
)


def _apply_dialog_dark_mode(win: tk.Toplevel) -> None:
    if sys.platform != "win32":
        return
    try:
        hwnd = ctypes.windll.user32.GetAncestor(win.winfo_id(), 2) or win.winfo_id()
        set_window_dark_mode(hwnd, i18n.get_effective_theme() == "dark")
    except Exception:
        pass


# ─────────────────────────────────────────────────────────────
#  Disc Health Check Dialogs & Results UI
# ─────────────────────────────────────────────────────────────
class DiscHealthModeDialog(tk.Toplevel):
    """Dialog allowing user to choose between Quick Check and Thorough Read Test."""

    def __init__(self, parent, source_path: str, on_start):
        super().__init__(parent)
        self.withdraw()
        self.parent = parent
        self.source_path = source_path
        self.on_start = on_start
        self.selected_mode = tk.StringVar(value="quick")

        self.title(t("diagnostics.select_mode_title"))
        self.configure(bg=COLORS["bg_panel"])
        self.resizable(False, False)
        if hasattr(parent, "_set_window_icon"):
            parent._set_window_icon(self)
        else:
            set_window_icon(self)

        _apply_dialog_dark_mode(self)

        header = tk.Frame(self, bg=COLORS["bg_dark"])
        header.pack(side="top", fill="x")
        h_inner = tk.Frame(header, bg=COLORS["bg_dark"])
        h_inner.pack(fill="x", padx=scale_val(16), pady=scale_val(10))
        tk.Label(
            h_inner,
            text=f"🩺  {t('diagnostics.health_check')}",
            font=FONTS["header"],
            bg=COLORS["bg_dark"],
            fg=COLORS["text_primary"],
        ).pack(side="left")

        btn_box = tk.Frame(self, bg=COLORS["bg_panel"])
        btn_box.pack(side="bottom", fill="x", padx=scale_val(18), pady=(scale_val(12), scale_val(16)))

        def do_start():
            mode = self.selected_mode.get()
            self.destroy()
            if self.on_start:
                self.on_start(mode)

        btn_cancel = tk.Button(
            btn_box,
            text=t("diagnostics.cancel"),
            font=FONTS["small"],
            bg=COLORS["bg_panel"],
            fg=COLORS["text_secondary"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
            relief="flat",
            bd=0,
            padx=scale_val(16),
            pady=scale_val(6),
            cursor="hand2",
            command=self.destroy,
        )
        btn_cancel.pack(side="right", padx=(scale_val(10), 0))

        btn_fg = COLORS.get("btn_primary_fg", "#FFFFFF")
        btn_go = tk.Button(
            btn_box,
            text=t("diagnostics.start_check"),
            font=FONTS["small_bold"],
            bg=COLORS["accent"],
            fg=btn_fg,
            relief="flat",
            bd=0,
            padx=scale_val(18),
            pady=scale_val(6),
            cursor="hand2",
            activebackground=COLORS["accent_hover"],
            activeforeground=btn_fg,
            command=do_start,
        )
        btn_go.pack(side="right")

        src_frame = tk.Frame(self, bg=COLORS["bg_panel"])
        src_frame.pack(side="top", fill="x", padx=scale_val(18), pady=(scale_val(10), scale_val(6)))
        src_disp = dvd_diagnostics.mask_private_path(source_path) if dvd_diagnostics else source_path
        tk.Label(
            src_frame,
            text=f"Source:  {src_disp}",
            font=FONTS["small_bold"],
            bg=COLORS["bg_panel"],
            fg=COLORS["text_secondary"],
            anchor="w",
        ).pack(fill="x")

        opts_frame = tk.Frame(self, bg=COLORS["bg_panel"])
        opts_frame.pack(side="top", fill="both", expand=True, padx=scale_val(18), pady=scale_val(4))

        card_quick = tk.Frame(opts_frame, bg=COLORS["bg_card"], highlightbackground=COLORS["accent"], highlightthickness=1)
        card_quick.pack(fill="x", pady=(0, scale_val(8)))
        tk.Radiobutton(
            card_quick,
            text=t("diagnostics.mode_quick"),
            variable=self.selected_mode,
            value="quick",
            font=FONTS["small_bold"],
            bg=COLORS["bg_card"],
            fg=COLORS["text_primary"],
            selectcolor=COLORS["bg_card"],
            activebackground=COLORS["bg_card"],
            activeforeground=COLORS["text_primary"],
            cursor="hand2",
        ).pack(anchor="w", padx=scale_val(10), pady=(scale_val(6), 0))
        tk.Label(
            card_quick,
            text=t("diagnostics.mode_quick_desc"),
            font=FONTS["tiny"],
            bg=COLORS["bg_card"],
            fg=COLORS["text_secondary"],
            wraplength=scale_val(460),
            justify="left",
        ).pack(anchor="w", padx=(scale_val(32), scale_val(10)), pady=(0, scale_val(8)))

        card_thorough = tk.Frame(opts_frame, bg=COLORS["bg_card"], highlightbackground=COLORS["border"], highlightthickness=1)
        card_thorough.pack(fill="x", pady=(0, scale_val(6)))
        tk.Radiobutton(
            card_thorough,
            text=t("diagnostics.mode_thorough"),
            variable=self.selected_mode,
            value="thorough",
            font=FONTS["small_bold"],
            bg=COLORS["bg_card"],
            fg=COLORS["text_primary"],
            selectcolor=COLORS["bg_card"],
            activebackground=COLORS["bg_card"],
            activeforeground=COLORS["text_primary"],
            cursor="hand2",
        ).pack(anchor="w", padx=scale_val(10), pady=(scale_val(6), 0))
        tk.Label(
            card_thorough,
            text=t("diagnostics.mode_thorough_desc"),
            font=FONTS["tiny"],
            bg=COLORS["bg_card"],
            fg=COLORS["text_secondary"],
            wraplength=scale_val(460),
            justify="left",
        ).pack(anchor="w", padx=(scale_val(32), scale_val(10)), pady=(0, scale_val(8)))

        def on_mode_change(*_):
            is_q = self.selected_mode.get() == "quick"
            card_quick.configure(highlightbackground=COLORS["accent"] if is_q else COLORS["border"])
            card_thorough.configure(highlightbackground=COLORS["accent"] if not is_q else COLORS["border"])

        self.selected_mode.trace_add("write", on_mode_change)

        self.update_idletasks()
        w = max(scale_val(520), self.winfo_reqwidth())
        h = max(scale_val(370), self.winfo_reqheight())
        self.minsize(w, h)
        position_window_on_parent(self, parent, width=w, height=h, min_w=w, min_h=h)
        self.grab_set()


class DiscHealthProgressDialog(tk.Toplevel):
    """Modal dialog displaying active health check progress and cancellation."""

    def __init__(self, parent, mode_label: str, on_cancel):
        super().__init__(parent)
        self.withdraw()
        self.on_cancel = on_cancel
        self.title(t("diagnostics.health_check"))
        self.configure(bg=COLORS["bg_panel"])
        self.resizable(False, False)
        if hasattr(parent, "_set_window_icon"):
            parent._set_window_icon(self)
        else:
            set_window_icon(self)

        _apply_dialog_dark_mode(self)

        inner = tk.Frame(self, bg=COLORS["bg_panel"], padx=scale_val(20), pady=scale_val(16))
        inner.pack(fill="both", expand=True)

        tk.Label(
            inner,
            text=f"🩺  {t('diagnostics.health_check')}",
            font=FONTS["subheading"],
            bg=COLORS["bg_panel"],
            fg=COLORS["text_primary"],
        ).pack(anchor="w", pady=(0, scale_val(4)))

        tk.Label(
            inner,
            text=f"Mode: {mode_label}",
            font=FONTS["tiny"],
            bg=COLORS["bg_panel"],
            fg=COLORS["accent"],
        ).pack(anchor="w", pady=(0, scale_val(10)))

        self.lbl_stage = tk.Label(
            inner,
            text=t("diagnostics.running_check"),
            font=FONTS["small"],
            bg=COLORS["bg_panel"],
            fg=COLORS["text_secondary"],
        )
        self.lbl_stage.pack(anchor="w", pady=(0, scale_val(6)))

        self.pbar = ttk.Progressbar(inner, orient="horizontal", mode="determinate", maximum=100)
        self.pbar.pack(fill="x", pady=(0, scale_val(14)))

        self.btn_cancel = tk.Button(
            inner,
            text=t("diagnostics.cancel"),
            font=FONTS["small"],
            bg=COLORS["bg_panel"],
            fg=COLORS["text_secondary"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
            relief="flat",
            bd=0,
            padx=scale_val(16),
            pady=scale_val(4),
            cursor="hand2",
            command=self._do_cancel,
        )
        self.btn_cancel.pack(anchor="e")

        self.update_idletasks()
        w = max(scale_val(460), self.winfo_reqwidth())
        h = max(scale_val(210), self.winfo_reqheight())
        self.minsize(w, h)
        position_window_on_parent(self, parent, width=w, height=h, min_w=w, min_h=h)
        self.grab_set()

    def update_progress(self, pct: int, msg: str):
        try:
            self.lbl_stage.configure(text=msg)
            self.pbar["value"] = pct
            self.update_idletasks()
        except Exception:
            pass

    def _do_cancel(self):
        self.btn_cancel.configure(state="disabled", text=t("diagnostics.cancel"))
        if self.on_cancel:
            self.on_cancel()


class DiscHealthResultDialog(tk.Toplevel):
    """Dedicated diagnostic results dialog with findings, check results, and export."""

    def __init__(self, parent, report, on_proceed_rip=None, on_export_txt=None):
        super().__init__(parent)
        self.withdraw()
        self.parent = parent
        self.report = report
        self.on_proceed_rip = on_proceed_rip
        self.on_export_txt = on_export_txt
        self._cfg_job = None

        self.title(t("diagnostics.results_title"))
        self.configure(bg=COLORS["bg_panel"])
        self.resizable(True, True)
        if hasattr(parent, "_set_window_icon"):
            parent._set_window_icon(self)
        else:
            set_window_icon(self)

        _apply_dialog_dark_mode(self)

        st = report.overall_status
        if st == dvd_diagnostics.HealthStatus.GOOD:
            st_color, st_icon, st_text = COLORS["success"], "✓", t("diagnostics.status_good")
        elif st == dvd_diagnostics.HealthStatus.WARNINGS:
            st_color, st_icon, st_text = COLORS["warning"], "⚠️", t("diagnostics.status_warnings")
        elif st == dvd_diagnostics.HealthStatus.PROBLEMS:
            st_color, st_icon, st_text = COLORS["error"], "⛔", t("diagnostics.status_problems")
        else:
            st_color, st_icon, st_text = COLORS["text_secondary"], "❓", t("diagnostics.status_inconclusive")

        header = tk.Frame(self, bg=COLORS["bg_dark"])
        header.pack(fill="x")
        h_inner = tk.Frame(header, bg=COLORS["bg_dark"])
        h_inner.pack(fill="x", padx=scale_val(18), pady=scale_val(12))

        badge_box = tk.Frame(h_inner, bg=COLORS["bg_card"], highlightbackground=st_color, highlightthickness=2)
        badge_box.pack(side="left", padx=(0, scale_val(14)))
        tk.Label(
            badge_box, text=f" {st_icon} ", font=FONTS["emoji_32"], bg=COLORS["bg_card"], fg=st_color
        ).pack(side="left", padx=scale_val(6), pady=scale_val(4))

        h_text_box = tk.Frame(h_inner, bg=COLORS["bg_dark"])
        h_text_box.pack(side="left", fill="both", expand=True)

        row_t = tk.Frame(h_text_box, bg=COLORS["bg_dark"])
        row_t.pack(anchor="w")
        tk.Label(
            row_t, text=t("diagnostics.results_title"), font=FONTS["header"], bg=COLORS["bg_dark"], fg=COLORS["text_primary"]
        ).pack(side="left", padx=(0, scale_val(8)))
        tk.Label(
            row_t, text=f"[{st_text}]", font=FONTS["small_bold"], bg=COLORS["bg_dark"], fg=st_color
        ).pack(side="left")

        mode_str = t("diagnostics.mode_quick") if report.mode == "quick" else t("diagnostics.mode_thorough")
        src_disp = dvd_diagnostics.mask_private_path(report.source_path) if dvd_diagnostics else report.source_path
        meta_line = f"{mode_str}  •  {report.media_type}  •  {src_disp}  •  {report.duration_sec:.2f}s"
        tk.Label(
            h_text_box, text=meta_line, font=FONTS["tiny"], bg=COLORS["bg_dark"], fg=COLORS["text_secondary"]
        ).pack(anchor="w", pady=(scale_val(2), 0))

        tk.Frame(self, bg=COLORS["border"], height=1).pack(fill="x", padx=scale_val(18))

        # Grid scroll container with AutoHideScrollbar + 20ms debounced scrollregion
        scroll_box = tk.Frame(self, bg=COLORS["bg_panel"])
        scroll_box.pack(side="top", fill="both", expand=True, padx=scale_val(18), pady=scale_val(8))
        scroll_box.grid_rowconfigure(0, weight=1)
        scroll_box.grid_columnconfigure(0, weight=1)

        canvas = tk.Canvas(scroll_box, bg=COLORS["bg_panel"], highlightthickness=0, yscrollincrement=scale_val(18))
        scrollbar = AutoHideScrollbar(scroll_box, orient="vertical", command=canvas.yview)
        scroll_content = tk.Frame(canvas, bg=COLORS["bg_panel"])
        canvas_win = canvas.create_window((0, 0), window=scroll_content, anchor="nw")
        _last_sr = [None]

        def _update_scrollregion():
            self._cfg_job = None
            try:
                if canvas.winfo_exists():
                    bb = canvas.bbox("all")
                    if bb and bb != _last_sr[0]:
                        _last_sr[0] = bb
                        canvas.configure(scrollregion=bb)
            except Exception:
                pass

        def _on_content_cfg(_e=None):
            if self._cfg_job:
                try:
                    self.after_cancel(self._cfg_job)
                except Exception:
                    pass
            self._cfg_job = self.after(30, _update_scrollregion)

        scroll_content.bind("<Configure>", _on_content_cfg)
        canvas.bind("<Configure>", lambda e: canvas.itemconfig(canvas_win, width=e.width))
        canvas.configure(yscrollcommand=scrollbar.set)

        canvas.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")

        def _on_mousewheel(e):
            if not e.delta:
                return
            try:
                yv = canvas.yview()
                if yv[0] <= 0.0 and yv[1] >= 1.0:
                    return
                step = -1 if e.delta > 0 else 1
                units = 3 * max(1, abs(e.delta) // 120) if abs(e.delta) >= 120 else 1
                canvas.yview_scroll(step * units, "units")
            except Exception:
                pass

        self.bind("<MouseWheel>", _on_mousewheel)

        card_px = scale_val(14)
        card_py = scale_val(8)

        # Card 1: Summary
        c_summary = tk.Frame(scroll_content, bg=COLORS["bg_card"], highlightbackground=COLORS["border"], highlightthickness=1)
        c_summary.pack(fill="x", pady=(0, card_py))
        tk.Label(
            c_summary, text=f"📝  {t('diagnostics.summary')}", font=FONTS["small_bold"], bg=COLORS["bg_card"], fg=COLORS["accent"]
        ).pack(anchor="w", padx=card_px, pady=(scale_val(8), scale_val(4)))
        tk.Label(
            c_summary, text=report.summary, font=FONTS["small"], bg=COLORS["bg_card"], fg=COLORS["text_primary"],
            wraplength=scale_val(560), justify="left",
        ).pack(anchor="w", padx=card_px, pady=(0, scale_val(10)))

        # Card 2: Checks Performed
        c_checks = tk.Frame(scroll_content, bg=COLORS["bg_card"], highlightbackground=COLORS["border"], highlightthickness=1)
        c_checks.pack(fill="x", pady=(0, card_py))
        tk.Label(
            c_checks, text=f"📋  {t('diagnostics.checks_performed')}", font=FONTS["small_bold"],
            bg=COLORS["bg_card"], fg=COLORS["accent"],
        ).pack(anchor="w", padx=card_px, pady=(scale_val(8), scale_val(6)))

        status_badges = {
            dvd_diagnostics.CheckStatus.PASSED: (COLORS["success"], " [PASS] "),
            dvd_diagnostics.CheckStatus.WARNING: (COLORS["warning"], " [WARN] "),
            dvd_diagnostics.CheckStatus.FAILED: (COLORS["error"], " [FAIL] "),
            dvd_diagnostics.CheckStatus.NOT_TESTED: (COLORS["text_secondary"], " [SKIP] "),
        }
        for chk in report.checks:
            row_chk = tk.Frame(c_checks, bg=COLORS["bg_card"])
            row_chk.pack(fill="x", padx=card_px, pady=scale_val(2))
            c_fg, c_txt = status_badges.get(chk.status, (COLORS["text_muted"], " [INCL] "))
            tk.Label(
                row_chk, text=c_txt, font=FONTS["mono"], bg=COLORS["bg_panel"], fg=c_fg,
                highlightbackground=COLORS["border"], highlightthickness=1,
            ).pack(side="left", padx=(0, scale_val(8)))
            dur_str = f"({chk.duration_sec:.2f}s) " if chk.duration_sec > 0 else ""
            tk.Label(
                row_chk, text=f"{chk.name} {dur_str}— {chk.details}", font=FONTS["small"],
                bg=COLORS["bg_card"], fg=COLORS["text_secondary"], anchor="w",
            ).pack(side="left", fill="x", expand=True)
        tk.Frame(c_checks, height=scale_val(8), bg=COLORS["bg_card"]).pack()

        # Card 3: Findings
        c_findings = tk.Frame(scroll_content, bg=COLORS["bg_card"], highlightbackground=COLORS["border"], highlightthickness=1)
        c_findings.pack(fill="x", pady=(0, card_py))
        tk.Label(
            c_findings, text=f"🔍  {t('diagnostics.findings')}", font=FONTS["small_bold"],
            bg=COLORS["bg_card"], fg=COLORS["accent"],
        ).pack(anchor="w", padx=card_px, pady=(scale_val(8), scale_val(6)))

        if not report.findings:
            row_nf = tk.Frame(c_findings, bg=COLORS["bg_card"])
            row_nf.pack(fill="x", padx=card_px, pady=(0, scale_val(10)))
            tk.Label(
                row_nf, text=f"✓  {t('diagnostics.no_findings')}", font=FONTS["small"],
                bg=COLORS["bg_card"], fg=COLORS["success"],
            ).pack(anchor="w")
        else:
            for f in report.findings:
                box_f = tk.Frame(c_findings, bg=COLORS["bg_panel"], highlightbackground=COLORS["border"], highlightthickness=1)
                box_f.pack(fill="x", padx=card_px, pady=(0, scale_val(6)))
                if f.severity == dvd_diagnostics.FindingSeverity.ERROR:
                    f_fg, f_tag = COLORS["error"], "ERROR"
                elif f.severity == dvd_diagnostics.FindingSeverity.WARNING:
                    f_fg, f_tag = COLORS["warning"], "WARNING"
                else:
                    f_fg, f_tag = COLORS["accent"], "INFO"

                t_row = tk.Frame(box_f, bg=COLORS["bg_panel"])
                t_row.pack(fill="x", padx=scale_val(10), pady=(scale_val(6), scale_val(2)))
                tk.Label(t_row, text=f"[{f_tag}]", font=FONTS["mono_bold"], bg=COLORS["bg_panel"], fg=f_fg).pack(
                    side="left", padx=(0, scale_val(6))
                )
                tk.Label(
                    t_row, text=f.title, font=FONTS["small_bold"], bg=COLORS["bg_panel"], fg=COLORS["text_primary"]
                ).pack(side="left")
                tk.Label(
                    box_f, text=f.explanation, font=FONTS["small"], bg=COLORS["bg_panel"], fg=COLORS["text_secondary"],
                    wraplength=scale_val(540), justify="left",
                ).pack(anchor="w", padx=scale_val(10), pady=(0, scale_val(2)))
                if f.location or f.evidence:
                    det_txt = (f"Location: {f.location}  " if f.location else "") + (f"Evidence: {f.evidence}" if f.evidence else "")
                    tk.Label(
                        box_f, text=det_txt, font=FONTS["tiny"], bg=COLORS["bg_panel"], fg=COLORS["text_muted"],
                        wraplength=scale_val(540), justify="left",
                    ).pack(anchor="w", padx=scale_val(10), pady=(0, scale_val(2)))
                if f.recommended_action:
                    tk.Label(
                        box_f, text=f"Action: {f.recommended_action}", font=FONTS["tiny_bold"], bg=COLORS["bg_panel"],
                        fg=COLORS["accent"], wraplength=scale_val(540), justify="left",
                    ).pack(anchor="w", padx=scale_val(10), pady=(0, scale_val(6)))

        # Card 4: Recommended Next Steps
        c_steps = tk.Frame(scroll_content, bg=COLORS["bg_card"], highlightbackground=COLORS["border"], highlightthickness=1)
        c_steps.pack(fill="x", pady=(0, card_py))
        tk.Label(
            c_steps, text=f"💡  {t('diagnostics.recommended_steps')}", font=FONTS["small_bold"],
            bg=COLORS["bg_card"], fg=COLORS["accent"],
        ).pack(anchor="w", padx=card_px, pady=(scale_val(8), scale_val(6)))
        for step in report.recommended_next_steps:
            tk.Label(
                c_steps, text=f"•  {step}", font=FONTS["small"], bg=COLORS["bg_card"], fg=COLORS["text_primary"],
                wraplength=scale_val(560), justify="left",
            ).pack(anchor="w", padx=card_px, pady=(0, scale_val(4)))
        tk.Frame(c_steps, height=scale_val(6), bg=COLORS["bg_card"]).pack()

        # Footer
        footer = tk.Frame(self, bg=COLORS["bg_panel"])
        footer.pack(fill="x", padx=scale_val(18), pady=(scale_val(8), scale_val(14)))
        tk.Button(
            footer,
            text=f"📄  {t('diagnostics.export_txt_btn')}",
            font=FONTS["small"],
            bg=COLORS["bg_panel"],
            fg=COLORS["success"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
            relief="flat",
            bd=0,
            padx=scale_val(14),
            pady=scale_val(5),
            cursor="hand2",
            activebackground=COLORS["bg_hover"],
            activeforeground=COLORS["success"],
            command=self._do_export_txt,
        ).pack(side="left")

        tk.Button(
            footer,
            text=t("diagnostics.close"),
            font=FONTS["small"],
            bg=COLORS["bg_panel"],
            fg=COLORS["text_secondary"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
            relief="flat",
            bd=0,
            padx=scale_val(14),
            pady=scale_val(5),
            cursor="hand2",
            command=self.destroy,
        ).pack(side="right", padx=(scale_val(8), 0))

        btn_fg = COLORS.get("btn_primary_fg", "#FFFFFF")
        tk.Button(
            footer,
            text=f"🎬  {t('diagnostics.proceed_rip')}",
            font=FONTS["small_bold"],
            bg=COLORS["accent"],
            fg=btn_fg,
            relief="flat",
            bd=0,
            padx=scale_val(16),
            pady=scale_val(5),
            cursor="hand2",
            activebackground=COLORS["accent_hover"],
            activeforeground=btn_fg,
            command=self._do_proceed_rip,
        ).pack(side="right")

        self.update_idletasks()
        w = scale_val(640)
        _mx1, mon_y1, _mx2, mon_y2 = get_monitor_work_area(parent)
        h = min(scale_val(680), (mon_y2 - mon_y1) - 80)
        self.minsize(scale_val(540), scale_val(480))
        position_window_on_parent(self, parent, width=w, height=h, min_w=scale_val(540), min_h=scale_val(480))
        self.grab_set()

    def _do_export_txt(self):
        if self.on_export_txt:
            self.on_export_txt(report=self.report, dlg_parent=self)

    def _do_proceed_rip(self):
        self.destroy()
        if self.on_proceed_rip:
            self.on_proceed_rip(self.report)


# ─────────────────────────────────────────────────────────────
#  Settings / About Dialog
# ─────────────────────────────────────────────────────────────
class SettingsDialog(tk.Toplevel):
    """Scrollable Studio Settings & Diagnostics dialog with live theme/language/scale updates."""

    def __init__(self, app):
        super().__init__(app)
        self.withdraw()
        self.app = app
        self._scroll_cfg_job = None
        self.update_theme = lambda: None
        self.update_lang = lambda: None
        self.update_scale = lambda: None

        def _on_destroy(event):
            if event.widget == self:
                app._about_dialog = None
                if getattr(app, "_rebuild_ui_job", None):
                    try:
                        app.after_cancel(app._rebuild_ui_job)
                    except Exception:
                        pass
                    app._rebuild_ui_job = None
                    app._rebuild_ui()

        self.bind("<Destroy>", _on_destroy)
        self.title(t("about.title"))
        self.configure(bg=COLORS["bg_panel"])
        self.resizable(True, True)
        if hasattr(app, "_set_window_icon"):
            app._set_window_icon(self)
        else:
            set_window_icon(self)
        _apply_dialog_dark_mode(self)

        self._build_dialog_body(rebuild=False)
        self.grab_set()

    def _build_dialog_body(self, rebuild: bool = False):
        app = self.app
        if rebuild:
            for c in self.winfo_children():
                c.destroy()

        card_px = scale_val(16)
        card_py = (scale_val(8), 0)
        inner_px = scale_val(14)
        row_py = scale_val(4)
        lbl_col_w = scale_val(170)

        def format_path_display(p, max_len=44):
            if not p:
                return "—"
            if len(p) <= max_len:
                return p
            drive, rest = os.path.splitdrive(p)
            parts = [seg for seg in rest.replace("/", "\\").split("\\") if seg]
            if len(parts) >= 2:
                short = f"{drive}\\{parts[0]}\\...\\{parts[-1]}"
                if len(short) <= max_len:
                    return short
                short2 = f"...\\{parts[-2]}\\{parts[-1]}"
                if len(short2) <= max_len:
                    return short2
            return os.path.basename(p)

        # ── Top Header Banner ──
        header_frame = tk.Frame(self, bg=COLORS["bg_dark"])
        header_frame.pack(side="top", fill="x")
        header_inner = tk.Frame(header_frame, bg=COLORS["bg_dark"])
        header_inner.pack(fill="x", padx=card_px, pady=scale_val(10))

        header_icon = get_header_icon(scale_val(44))
        if header_icon:
            lbl_img = tk.Label(header_inner, image=header_icon, bg=COLORS["bg_dark"])
            lbl_img.image = header_icon
            lbl_img.pack(side="left", padx=(0, scale_val(14)))
        else:
            lbl_img = tk.Label(
                header_inner, text="💿", font=FONTS["emoji_32"], bg=COLORS["bg_dark"], fg=COLORS["text_primary"]
            )
            lbl_img.pack(side="left", padx=(0, scale_val(14)))
        self.lbl_img = lbl_img

        header_text = tk.Frame(header_inner, bg=COLORS["bg_dark"])
        header_text.pack(side="left", fill="y")
        title_row = tk.Frame(header_text, bg=COLORS["bg_dark"])
        title_row.pack(anchor="w")

        lbl_app_name = tk.Label(
            title_row, text=APP_NAME, font=FONTS["heading"], bg=COLORS["bg_dark"], fg=COLORS["text_primary"]
        )
        lbl_app_name.pack(side="left")
        lbl_version = tk.Label(
            title_row, text=f"v{APP_VERSION}", font=FONTS["badge"], bg=COLORS["bg_dark"], fg=COLORS["accent"]
        )
        lbl_version.pack(side="left", padx=(scale_val(8), 0), pady=(scale_val(4), 0))
        lbl_author = tk.Label(
            header_text, text="Developed by jjsiew2014-art", font=FONTS["tiny"],
            bg=COLORS["bg_dark"], fg=COLORS["text_secondary"],
        )
        lbl_author.pack(anchor="w", pady=(1, 0))

        header_sep = tk.Frame(self, bg=COLORS["border"], height=1)
        header_sep.pack(side="top", fill="x", padx=card_px)

        # ── Fixed Footer ──
        footer_frame = tk.Frame(self, bg=COLORS["bg_panel"])
        footer_frame.pack(side="bottom", fill="x")
        lbl_license = tk.Label(
            footer_frame, text=t("about.license"), font=FONTS["small"], bg=COLORS["bg_panel"], fg=COLORS["text_secondary"]
        )
        lbl_license.pack(side="top", pady=(scale_val(4), 0))

        btn_fg = COLORS.get("btn_primary_fg", "#FFFFFF")
        btn_close = tk.Button(
            footer_frame,
            text=t("about.close"),
            font=FONTS["body_bold"],
            bg=COLORS["accent"],
            fg=btn_fg,
            relief="flat",
            bd=0,
            padx=scale_val(36),
            pady=scale_val(6),
            cursor="hand2",
            activebackground=COLORS["accent_hover"],
            activeforeground=btn_fg,
            command=self.destroy,
        )
        btn_close.pack(side="top", pady=(scale_val(4), scale_val(10)))

        # ── Scrollable Body Canvas ──
        body_wrap = tk.Frame(self, bg=COLORS["bg_panel"])
        body_wrap.pack(side="top", fill="both", expand=True)
        body_wrap.grid_rowconfigure(0, weight=1)
        body_wrap.grid_columnconfigure(0, weight=1)

        scroll_canvas = tk.Canvas(body_wrap, bg=COLORS["bg_panel"], highlightthickness=0, yscrollincrement=scale_val(18))
        scroll_vsb = AutoHideScrollbar(body_wrap, orient="vertical", command=scroll_canvas.yview)
        scroll_canvas.configure(yscrollcommand=scroll_vsb.set)
        scroll_canvas.grid(row=0, column=0, sticky="nsew")
        scroll_vsb.grid(row=0, column=1, sticky="ns")

        scroll_inner = tk.Frame(scroll_canvas, bg=COLORS["bg_panel"])
        scroll_win = scroll_canvas.create_window((0, 0), window=scroll_inner, anchor="nw")
        _last_dlg_sr = [None]

        def _update_sr():
            self._scroll_cfg_job = None
            try:
                if scroll_canvas.winfo_exists():
                    bb = scroll_canvas.bbox("all")
                    if bb and bb != _last_dlg_sr[0]:
                        _last_dlg_sr[0] = bb
                        scroll_canvas.configure(scrollregion=bb)
            except Exception:
                pass

        def _on_inner_cfg(_e=None):
            if self._scroll_cfg_job:
                try:
                    self.after_cancel(self._scroll_cfg_job)
                except Exception:
                    pass
            self._scroll_cfg_job = self.after(30, _update_sr)

        def _on_dlg_canvas_cfg(e):
            scroll_canvas.itemconfig(scroll_win, width=e.width)
            if hasattr(self, "lbl_diag_help") and self.lbl_diag_help.winfo_exists():
                self.lbl_diag_help.configure(wraplength=max(scale_val(260), e.width - scale_val(260)))

        scroll_inner.bind("<Configure>", _on_inner_cfg)
        scroll_canvas.bind("<Configure>", _on_dlg_canvas_cfg)

        def _on_dlg_mw(e):
            if not e.delta:
                return
            try:
                yv = scroll_canvas.yview()
                if yv[0] <= 0.0 and yv[1] >= 1.0:
                    return
                step = -1 if e.delta > 0 else 1
                units = 3 * max(1, abs(e.delta) // 120) if abs(e.delta) >= 120 else 1
                scroll_canvas.yview_scroll(step * units, "units")
            except Exception:
                pass

        self.bind("<MouseWheel>", _on_dlg_mw)

        is_busy_job = bool(getattr(app, "_ripping", False) or getattr(app, "_scanning", False))
        all_rows: List[tk.Frame] = []
        all_titles: List[tk.Label] = []
        all_btn_frames: List[tk.Frame] = []
        segmented_groups: List[tuple] = []  # (dict_of_btns, getter_fn)

        def make_segmented_row(parent_card, title_text: str, options: List[tuple], current_fn, on_select, pad_bottom=None):
            row = tk.Frame(parent_card, bg=COLORS["bg_card"])
            row.pack(fill="x", padx=inner_px, pady=(row_py, pad_bottom if pad_bottom is not None else row_py))
            row.grid_columnconfigure(0, weight=0, minsize=lbl_col_w)
            row.grid_columnconfigure(1, weight=1)
            all_rows.append(row)

            lbl_t = tk.Label(
                row, text=title_text, font=FONTS["small"], bg=COLORS["bg_card"], fg=COLORS["text_secondary"], anchor="w"
            )
            lbl_t.grid(row=0, column=0, sticky="w")
            all_titles.append(lbl_t)

            btn_frame = tk.Frame(row, bg=COLORS["bg_card"])
            btn_frame.grid(row=0, column=1, sticky="ew")
            all_btn_frames.append(btn_frame)

            btns: Dict[object, tk.Button] = {}
            tips: Dict[object, Tooltip] = {}
            cur_val = current_fn()
            for idx, opt in enumerate(options):
                key, label = opt[0], opt[1]
                tip_fn = opt[2] if len(opt) > 2 else None
                btn_frame.grid_columnconfigure(idx, weight=1, uniform=f"seg_{id(btn_frame)}")
                is_act = (cur_val == key)
                b_bg = COLORS["accent"] if is_act else COLORS["bg_panel"]
                b_fg = COLORS.get("btn_primary_fg", "#FFFFFF") if is_act else COLORS["text_secondary"]
                b_border = COLORS["accent"] if is_act else COLORS["border"]
                b = tk.Button(
                    btn_frame,
                    text=label,
                    font=FONTS["small_bold"] if is_act else FONTS["small"],
                    bg=b_bg,
                    fg=b_fg,
                    highlightbackground=b_border,
                    highlightthickness=1,
                    relief="flat",
                    bd=0,
                    padx=scale_val(2),
                    pady=scale_val(3),
                    cursor="hand2" if not is_busy_job else "",
                    state="normal" if not is_busy_job else "disabled",
                    activebackground=COLORS["accent_hover"] if is_act else COLORS["bg_hover"],
                    activeforeground=b_fg if is_act else COLORS["text_primary"],
                    command=lambda k=key: on_select(k),
                )
                b.grid(row=0, column=idx, sticky="ew", padx=(0, scale_val(4) if idx < len(options) - 1 else 0))
                btns[key] = b
                if tip_fn is not None:
                    tips[key] = Tooltip(b, tip_fn)

            segmented_groups.append((btns, current_fn))
            return row, lbl_t, btn_frame, btns, tips

        def style_segmented_group(btns, active_key):
            for k, btn in btns.items():
                is_act = (k == active_key)
                b_fg = COLORS.get("btn_primary_fg", "#FFFFFF") if is_act else COLORS["text_secondary"]
                btn.configure(
                    bg=COLORS["accent"] if is_act else COLORS["bg_panel"],
                    fg=b_fg,
                    highlightbackground=COLORS["accent"] if is_act else COLORS["border"],
                    font=FONTS["small_bold"] if is_act else FONTS["small"],
                    activebackground=COLORS["accent_hover"] if is_act else COLORS["bg_hover"],
                    activeforeground=b_fg if is_act else COLORS["text_primary"],
                )

        # ── Category A: Appearance & Display ──
        card_appearance = tk.Frame(
            scroll_inner, bg=COLORS["bg_card"], highlightbackground=COLORS["border"], highlightthickness=1
        )
        card_appearance.pack(fill="x", padx=card_px, pady=card_py)
        lbl_cat_a = tk.Label(
            card_appearance, text=f"🎨  {t('about.cat_appearance')}", font=FONTS["small_bold"],
            bg=COLORS["bg_card"], fg=COLORS["accent"], anchor="w",
        )
        lbl_cat_a.pack(fill="x", padx=inner_px, pady=(scale_val(6), scale_val(4)))

        def set_lang(lk):
            i18n.switch(lk)
            # i18n.switch invokes app._refresh_ui() which calls update_lang(); ensure direct update if no callback
            if getattr(i18n, "_refresh_cb", None) is None:
                update_dlg_lang()

        def set_appearance(mode):
            i18n.switch_theme(mode)
            style_segmented_group(theme_buttons, i18n.theme)

        def set_scale(sk):
            i18n.switch_scale(sk)
            style_segmented_group(scale_buttons, i18n.scale)

        row_language, lbl_lang_title, _, lang_buttons, _ = make_segmented_row(
            card_appearance, t("language.title"),
            [("en", "English"), ("zh_CN", "简体中文"), ("zh_TW", "繁體中文")],
            lambda: i18n.lang, set_lang,
        )
        row_appearance, lbl_appearance_title, _, theme_buttons, _ = make_segmented_row(
            card_appearance, t("appearance.title"),
            [("system", t("appearance.system")), ("light", t("appearance.light")), ("dark", t("appearance.dark"))],
            lambda: i18n.theme, set_appearance,
        )
        row_scale, lbl_scale_title, _, scale_buttons, _ = make_segmented_row(
            card_appearance, t("scale.title"),
            [("100%", t("scale.100")), ("125%", t("scale.125")), ("150%", t("scale.150"))],
            lambda: i18n.scale, set_scale, pad_bottom=scale_val(6),
        )

        # ── Category B: Processing Settings ──
        card_processing = tk.Frame(
            scroll_inner, bg=COLORS["bg_card"], highlightbackground=COLORS["border"], highlightthickness=1
        )
        card_processing.pack(fill="x", padx=card_px, pady=card_py)
        lbl_cat_b = tk.Label(
            card_processing, text=f"⚙️  {t('about.cat_processing')}", font=FONTS["small_bold"],
            bg=COLORS["bg_card"], fg=COLORS["accent"], anchor="w",
        )
        lbl_cat_b.pack(fill="x", padx=inner_px, pady=(scale_val(6), scale_val(4)))

        def set_fps_mode(fk):
            i18n.switch_fps_mode(fk)
            style_segmented_group(fps_buttons, i18n.fps_mode)
            if hasattr(app, "_log"):
                app._log.log(f"Ripping FPS mode set to {fk}", "info")

        def set_priority(pk):
            i18n.switch_priority(pk)
            style_segmented_group(priority_buttons, i18n.priority)
            if hasattr(app, "_log"):
                app._log.log(f"Process priority set to {pk}", "info")

        def set_dvd_scanner(sk):
            i18n.switch_dvd_scanner(sk)
            style_segmented_group(scanner_buttons, getattr(i18n, "dvd_scanner", "auto"))
            if hasattr(app, "_log"):
                app._log.log(f"DVD scanner engine set to {sk}", "info")

        def set_deinterlace(val):
            i18n.switch_deinterlace(val)
            style_segmented_group(deint_buttons, getattr(i18n, "deinterlace", "auto"))

        def set_quality(val):
            i18n.switch_video_quality(val)
            style_segmented_group(quality_buttons, getattr(i18n, "video_quality", "high"))

        def set_hw_encoder(val):
            i18n.switch_hw_encoder(val)
            style_segmented_group(hw_buttons, getattr(i18n, "hw_encoder", "cpu"))

        def set_overwrite_policy(val):
            i18n.switch_overwrite_policy(val)
            style_segmented_group(overwrite_buttons, getattr(i18n, "overwrite_policy", "rename"))

        def set_notification(nv):
            i18n.switch_notification(nv)
            style_segmented_group(notification_buttons, getattr(i18n, "notification", True))

        _, lbl_fps_mode_title, _, fps_buttons, _ = make_segmented_row(
            card_processing, t("fps_mode.title"),
            [("Passthrough", t("fps_mode.passthrough")), ("CFR", t("fps_mode.cfr"))],
            lambda: i18n.fps_mode, set_fps_mode,
        )
        _, lbl_priority_title, _, priority_buttons, _ = make_segmented_row(
            card_processing, t("priority.title"),
            [("Low", t("priority.low")), ("Medium", t("priority.medium")), ("High", t("priority.high"))],
            lambda: i18n.priority, set_priority,
        )
        _, lbl_scanner_title, _, scanner_buttons, scanner_tips = make_segmented_row(
            card_processing, t("dvd_scanner.title"),
            [
                ("auto", t("dvd_scanner.auto"), lambda: t("dvd_scanner.auto_tip")),
                ("direct_ifo", t("dvd_scanner.direct_ifo"), lambda: t("dvd_scanner.direct_ifo_tip")),
                ("handbrake", t("dvd_scanner.handbrake"), lambda: t("dvd_scanner.handbrake_tip")),
            ],
            lambda: getattr(i18n, "dvd_scanner", "auto"), set_dvd_scanner,
        )
        self.scanner_buttons = scanner_buttons
        self.scanner_tips = scanner_tips

        _, lbl_deint_title, _, deint_buttons, _ = make_segmented_row(
            card_processing, t("settings.deinterlace_title"),
            [
                ("auto", t("settings.deinterlace_auto")),
                ("on", t("settings.deinterlace_on")),
                ("off", t("settings.deinterlace_off")),
            ],
            lambda: getattr(i18n, "deinterlace", "auto"), set_deinterlace,
        )
        _, lbl_quality_title, _, quality_buttons, _ = make_segmented_row(
            card_processing, t("settings.quality_title"),
            [
                ("high", t("settings.quality_high")),
                ("balanced", t("settings.quality_balanced")),
                ("compact", t("settings.quality_compact")),
            ],
            lambda: getattr(i18n, "video_quality", "high"), set_quality,
        )

        avail_hw = getattr(app, "_available_hw_encoders", {}) or {}

        def _hw_label(k: str, base_lbl: str) -> str:
            if k in ("cpu", "auto"):
                return base_lbl
            return f"{base_lbl} ✓" if avail_hw.get(k) else base_lbl

        _, lbl_hw_title, _, hw_buttons, _ = make_segmented_row(
            card_processing, t("settings.hw_encoder_title"),
            [
                ("cpu", "CPU"),
                ("auto", "Auto"),
                ("nvenc", _hw_label("nvenc", "NVENC")),
                ("qsv", _hw_label("qsv", "QSV")),
                ("amf", _hw_label("amf", "AMF")),
            ],
            lambda: getattr(i18n, "hw_encoder", "cpu"), set_hw_encoder,
        )
        _, lbl_overwrite_title, _, overwrite_buttons, _ = make_segmented_row(
            card_processing, t("settings.overwrite_title"),
            [
                ("rename", t("settings.overwrite_rename")),
                ("skip", t("settings.overwrite_skip")),
                ("overwrite", t("settings.overwrite_overwrite")),
            ],
            lambda: getattr(i18n, "overwrite_policy", "rename"), set_overwrite_policy,
        )
        _, lbl_notification_title, notification_btn_frame, notification_buttons, _ = make_segmented_row(
            card_processing, t("notification.title"),
            [(True, t("notification.enabled")), (False, t("notification.disabled"))],
            lambda: getattr(i18n, "notification", True), set_notification, pad_bottom=scale_val(6),
        )
        tip_notification = Tooltip(notification_btn_frame, lambda: t("notification.tip"))
        self.notification_buttons = notification_buttons
        self.tip_notification = tip_notification

        # ── Category C: Diagnostics & System Information ──
        card_diagnostics = tk.Frame(
            scroll_inner, bg=COLORS["bg_card"], highlightbackground=COLORS["border"], highlightthickness=1
        )
        card_diagnostics.pack(fill="x", padx=card_px, pady=(scale_val(8), scale_val(10)))
        lbl_cat_c = tk.Label(
            card_diagnostics, text=f"🛠️  {t('about.cat_diagnostics')}", font=FONTS["small_bold"],
            bg=COLORS["bg_card"], fg=COLORS["accent"], anchor="w",
        )
        lbl_cat_c.pack(fill="x", padx=inner_px, pady=(scale_val(6), scale_val(4)))

        row_diag = tk.Frame(card_diagnostics, bg=COLORS["bg_card"])
        row_diag.pack(fill="x", padx=inner_px, pady=row_py)
        row_diag.grid_columnconfigure(0, weight=0, minsize=lbl_col_w)
        row_diag.grid_columnconfigure(1, weight=1)
        all_rows.append(row_diag)

        lbl_diag_title = tk.Label(
            row_diag, text=t("diagnostics.title"), font=FONTS["small"], bg=COLORS["bg_card"], fg=COLORS["text_secondary"], anchor="w"
        )
        lbl_diag_title.grid(row=0, column=0, sticky="nw", pady=(scale_val(4), 0))
        diag_action_box = tk.Frame(row_diag, bg=COLORS["bg_card"])
        diag_action_box.grid(row=0, column=1, sticky="ew")
        btn_action_row = tk.Frame(diag_action_box, bg=COLORS["bg_card"])
        btn_action_row.pack(fill="x")
        btn_action_row.grid_columnconfigure(0, weight=4)
        btn_action_row.grid_columnconfigure(1, weight=5)

        is_health_busy = getattr(app, "_health_checking", False)
        health_init_text = f"⏳  {t('diagnostics.running_check')}" if is_health_busy else f"🩺  {t('diagnostics.health_check')}"
        btn_health_check = tk.Button(
            btn_action_row,
            text=health_init_text,
            font=FONTS["small_bold"],
            bg=COLORS["bg_panel"],
            fg=COLORS["text_primary"] if not (app._ripping or is_health_busy) else COLORS["text_muted"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
            relief="flat",
            bd=0,
            padx=scale_val(6),
            pady=scale_val(4),
            cursor="hand2" if not (app._ripping or is_health_busy) else "",
            state="normal" if not (app._ripping or is_health_busy) else "disabled",
            activebackground=COLORS["bg_hover"],
            activeforeground=COLORS["text_primary"],
            command=lambda: app._open_health_check(parent_dlg=self),
        )
        btn_health_check.grid(row=0, column=0, sticky="ew", padx=(0, scale_val(6)))
        self.btn_health_check = btn_health_check
        self.btn_diag_scan = btn_health_check

        btn_export_txt = tk.Button(
            btn_action_row,
            text=f"📄  {t('diagnostics.export_report')}",
            font=FONTS["small"],
            bg=COLORS["bg_panel"],
            fg=COLORS["success"],
            highlightbackground=COLORS["border"],
            highlightthickness=1,
            relief="flat",
            bd=0,
            padx=scale_val(6),
            pady=scale_val(4),
            cursor="hand2",
            activebackground=COLORS["bg_hover"],
            activeforeground=COLORS["success"],
            command=lambda: app._export_diagnostic_report_txt(dlg_parent=self),
        )
        btn_export_txt.grid(row=0, column=1, sticky="ew")
        self.btn_export_txt = btn_export_txt
        self.btn_export_zip = btn_export_txt

        lbl_diag_help = tk.Label(
            diag_action_box,
            text=t("diagnostics.health_check_tip"),
            font=FONTS["tiny"],
            bg=COLORS["bg_card"],
            fg=COLORS["text_secondary"],
            wraplength=scale_val(420),
            justify="left",
            anchor="w",
        )
        lbl_diag_help.pack(fill="x", pady=(scale_val(3), scale_val(2)))
        self.lbl_diag_help = lbl_diag_help

        sep_diag = tk.Frame(card_diagnostics, bg=COLORS["border"], height=1)
        sep_diag.pack(fill="x", padx=inner_px, pady=(scale_val(6), scale_val(6)))

        def copy_path_handler(path_to_copy, btn_target, tip_target, orig_tip_text):
            if not path_to_copy:
                return
            try:
                self.clipboard_clear()
                self.clipboard_append(path_to_copy)
                self.update()
            except Exception:
                pass
            btn_target.configure(text="✓", fg=COLORS["success"])
            if tip_target:
                tip_target.text = t("about.copied")

            def _restore_btn():
                try:
                    if btn_target.winfo_exists():
                        btn_target.configure(text="📋", fg=COLORS["accent"])
                        if tip_target:
                            tip_target.text = orig_tip_text
                except Exception:
                    pass

            self.after(1500, _restore_btn)

        # FFmpeg entry
        ff_path = getattr(app, "_ffmpeg", None)
        ff_ready = bool(ff_path and os.path.isfile(ff_path))
        ff_header = tk.Frame(card_diagnostics, bg=COLORS["bg_card"])
        ff_header.pack(fill="x", padx=inner_px, pady=(scale_val(2), scale_val(1)))
        lbl_ffmpeg_title = tk.Label(
            ff_header, text=t("about.ffmpeg"), font=FONTS["small_bold"], bg=COLORS["bg_card"], fg=COLORS["text_primary"]
        )
        lbl_ffmpeg_title.pack(side="left")
        lbl_ffmpeg_status = tk.Label(
            ff_header,
            text=t("about.ready") if ff_ready else t("about.not_found"),
            font=FONTS["small_bold"],
            bg=COLORS["bg_card"],
            fg=COLORS["success"] if ff_ready else COLORS["error"],
        )
        lbl_ffmpeg_status.pack(side="right")

        ff_path_frame = tk.Frame(
            card_diagnostics, bg=COLORS["bg_panel"], highlightbackground=COLORS["border"], highlightthickness=1
        )
        ff_path_frame.pack(fill="x", padx=inner_px, pady=(0, scale_val(6)))
        lbl_path_ffmpeg = tk.Label(
            ff_path_frame,
            text=format_path_display(ff_path),
            font=FONTS["mono"],
            bg=COLORS["bg_panel"],
            fg=COLORS["text_secondary"] if ff_ready else COLORS["text_muted"],
            anchor="w",
        )
        lbl_path_ffmpeg.pack(side="left", fill="x", expand=True, padx=(scale_val(8), scale_val(4)), pady=scale_val(2))
        if ff_ready:
            Tooltip(lbl_path_ffmpeg, ff_path)

        btn_copy_ffmpeg = tk.Button(
            ff_path_frame,
            text="📋",
            font=FONTS["small"],
            width=3,
            bg=COLORS["bg_hover"],
            fg=COLORS["accent"] if ff_ready else COLORS["text_muted"],
            relief="flat",
            bd=0,
            padx=2,
            pady=1,
            cursor="hand2" if ff_ready else "",
            state="normal" if ff_ready else "disabled",
            activebackground=COLORS["bg_hover"],
            activeforeground=COLORS["accent_hover"],
            command=lambda: copy_path_handler(app._ffmpeg, btn_copy_ffmpeg, tip_copy_ffmpeg, t("about.copy_ffmpeg_tip")),
        )
        btn_copy_ffmpeg.pack(side="right", padx=(0, scale_val(4)), pady=scale_val(2))
        tip_copy_ffmpeg = Tooltip(btn_copy_ffmpeg, t("about.copy_ffmpeg_tip"))

        # HandBrakeCLI entry
        hb_path = getattr(app, "_handbrake", None)
        hb_ready = bool(hb_path and os.path.isfile(hb_path))
        if hb_ready and not getattr(app, "_handbrake_version", None):
            try:
                app._handbrake_version = dvd_engine.get_handbrake_version(hb_path)
            except Exception:
                pass
        hb_ver = getattr(app, "_handbrake_version", None)
        hb_status_init = (f"{t('about.ready')} ({hb_ver})" if hb_ver else t("about.ready")) if hb_ready else t("about.not_found")

        hb_header = tk.Frame(card_diagnostics, bg=COLORS["bg_card"])
        hb_header.pack(fill="x", padx=inner_px, pady=(scale_val(2), scale_val(1)))
        lbl_hb_title = tk.Label(
            hb_header, text=t("about.handbrake"), font=FONTS["small_bold"], bg=COLORS["bg_card"], fg=COLORS["text_primary"]
        )
        lbl_hb_title.pack(side="left")
        lbl_hb_status = tk.Label(
            hb_header,
            text=hb_status_init,
            font=FONTS["small_bold"],
            bg=COLORS["bg_card"],
            fg=COLORS["success"] if hb_ready else COLORS["error"],
        )
        lbl_hb_status.pack(side="right")

        hb_path_frame = tk.Frame(
            card_diagnostics, bg=COLORS["bg_panel"], highlightbackground=COLORS["border"], highlightthickness=1
        )
        hb_path_frame.pack(fill="x", padx=inner_px, pady=(0, scale_val(8)))
        lbl_path_hb = tk.Label(
            hb_path_frame,
            text=format_path_display(hb_path),
            font=FONTS["mono"],
            bg=COLORS["bg_panel"],
            fg=COLORS["text_secondary"] if hb_ready else COLORS["text_muted"],
            anchor="w",
        )
        lbl_path_hb.pack(side="left", fill="x", expand=True, padx=(scale_val(8), scale_val(4)), pady=scale_val(2))
        if hb_ready:
            Tooltip(lbl_path_hb, hb_path)

        btn_copy_hb = tk.Button(
            hb_path_frame,
            text="📋",
            font=FONTS["small"],
            width=3,
            bg=COLORS["bg_hover"],
            fg=COLORS["accent"] if hb_ready else COLORS["text_muted"],
            relief="flat",
            bd=0,
            padx=2,
            pady=1,
            cursor="hand2" if hb_ready else "",
            state="normal" if hb_ready else "disabled",
            activebackground=COLORS["bg_hover"],
            activeforeground=COLORS["accent_hover"],
            command=lambda: copy_path_handler(app._handbrake, btn_copy_hb, tip_copy_hb, t("about.copy_hb_tip")),
        )
        btn_copy_hb.pack(side="right", padx=(0, scale_val(4)), pady=scale_val(2))
        tip_copy_hb = Tooltip(btn_copy_hb, t("about.copy_hb_tip"))

        def update_path_labels(_event=None):
            try:
                pw = max(ff_path_frame.winfo_width(), hb_path_frame.winfo_width())
                if pw > 60:
                    avail = max(100, pw - scale_val(46))
                    pt = font_point_size(FONTS["mono"], default=10)
                    char_w = 8.2 * (pt / 10.0)
                    max_c = max(24, int(avail / max(4.0, char_w)))
                    lbl_path_ffmpeg.configure(text=format_path_display(app._ffmpeg, max_len=max_c))
                    lbl_path_hb.configure(text=format_path_display(app._handbrake, max_len=max_c))
            except Exception:
                pass

        self.bind("<Configure>", lambda e: self.after_idle(update_path_labels) if e.widget == self else None)

        def apply_dialog_geometry(is_initial=False):
            self.update_idletasks()
            base_w = scale_val(760)
            base_h = scale_val(780)
            min_w = scale_val(640)
            min_h = scale_val(560)

            try:
                mon_x1, mon_y1, mon_x2, mon_y2 = get_monitor_work_area(app if is_initial else self)
                screen_w = mon_x2 - mon_x1
                screen_h = mon_y2 - mon_y1
            except Exception:
                mon_x1, mon_y1, mon_x2, mon_y2 = 0, 0, 1920, 1080
                screen_w, screen_h = 1920, 1080

            dw = min(base_w, max(min_w, screen_w - 40))
            dh = min(base_h, max(min_h, screen_h - 60))
            self.minsize(min(min_w, dw), min(min_h, dh))

            if is_initial:
                position_window_on_parent(self, app, width=dw, height=dh, min_w=min(min_w, dw), min_h=min(min_h, dh))
            else:
                try:
                    cx = self.winfo_x() + self.winfo_width() // 2
                    cy = self.winfo_y() + self.winfo_height() // 2
                    nx = max(mon_x1, min(mon_x2 - dw, cx - dw // 2))
                    ny = max(mon_y1, min(mon_y2 - dh, cy - dh // 2))
                    self.geometry(f"{dw}x{dh}+{nx}+{ny}")
                except Exception:
                    self.geometry(f"{dw}x{dh}")
            try:
                self.deiconify()
            except Exception:
                pass

        apply_dialog_geometry(is_initial=not rebuild)

        def update_dlg_lang():
            self.title(t("about.title"))
            lbl_cat_a.configure(text=f"🎨  {t('about.cat_appearance')}")
            lbl_cat_b.configure(text=f"⚙️  {t('about.cat_processing')}")
            lbl_cat_c.configure(text=f"🛠️  {t('about.cat_diagnostics')}")

            lbl_lang_title.configure(text=t("language.title"))
            lbl_appearance_title.configure(text=t("appearance.title"))
            lbl_scale_title.configure(text=t("scale.title"))
            lbl_fps_mode_title.configure(text=t("fps_mode.title"))
            lbl_priority_title.configure(text=t("priority.title"))
            lbl_scanner_title.configure(text=t("dvd_scanner.title"))
            lbl_deint_title.configure(text=t("settings.deinterlace_title"))
            lbl_quality_title.configure(text=t("settings.quality_title"))
            lbl_hw_title.configure(text=t("settings.hw_encoder_title"))
            lbl_overwrite_title.configure(text=t("settings.overwrite_title"))
            lbl_notification_title.configure(text=t("notification.title"))
            lbl_diag_title.configure(text=t("diagnostics.title"))
            lbl_ffmpeg_title.configure(text=t("about.ffmpeg"))
            lbl_hb_title.configure(text=t("about.handbrake"))

            theme_buttons["system"].configure(text=t("appearance.system"))
            theme_buttons["light"].configure(text=t("appearance.light"))
            theme_buttons["dark"].configure(text=t("appearance.dark"))
            scale_buttons["100%"].configure(text=t("scale.100"))
            scale_buttons["125%"].configure(text=t("scale.125"))
            scale_buttons["150%"].configure(text=t("scale.150"))
            priority_buttons["Low"].configure(text=t("priority.low"))
            priority_buttons["Medium"].configure(text=t("priority.medium"))
            priority_buttons["High"].configure(text=t("priority.high"))
            fps_buttons["Passthrough"].configure(text=t("fps_mode.passthrough"))
            fps_buttons["CFR"].configure(text=t("fps_mode.cfr"))
            scanner_buttons["auto"].configure(text=t("dvd_scanner.auto"))
            scanner_buttons["direct_ifo"].configure(text=t("dvd_scanner.direct_ifo"))
            scanner_buttons["handbrake"].configure(text=t("dvd_scanner.handbrake"))
            for sm_k, tip in scanner_tips.items():
                tip.text = t(f"dvd_scanner.{sm_k}_tip")
            deint_buttons["auto"].configure(text=t("settings.deinterlace_auto"))
            deint_buttons["on"].configure(text=t("settings.deinterlace_on"))
            deint_buttons["off"].configure(text=t("settings.deinterlace_off"))
            quality_buttons["high"].configure(text=t("settings.quality_high"))
            quality_buttons["balanced"].configure(text=t("settings.quality_balanced"))
            quality_buttons["compact"].configure(text=t("settings.quality_compact"))
            hw_buttons["cpu"].configure(text="CPU")
            hw_buttons["auto"].configure(text="Auto")
            overwrite_buttons["rename"].configure(text=t("settings.overwrite_rename"))
            overwrite_buttons["skip"].configure(text=t("settings.overwrite_skip"))
            overwrite_buttons["overwrite"].configure(text=t("settings.overwrite_overwrite"))
            notification_buttons[True].configure(text=t("notification.enabled"))
            notification_buttons[False].configure(text=t("notification.disabled"))
            tip_notification.text = t("notification.tip")

            is_busy = getattr(app, "_health_checking", False)
            btn_health_check.configure(
                text=f"⏳  {t('diagnostics.running_check')}" if is_busy else f"🩺  {t('diagnostics.health_check')}",
                state="disabled" if (app._ripping or is_busy) else "normal",
            )
            btn_export_txt.configure(text=f"📄  {t('diagnostics.export_report')}")
            lbl_diag_help.configure(text=t("diagnostics.health_check_tip"))
            tip_copy_ffmpeg.text = t("about.copy_ffmpeg_tip")
            tip_copy_hb.text = t("about.copy_hb_tip")

            ff_ok = bool(app._ffmpeg and os.path.isfile(app._ffmpeg))
            lbl_ffmpeg_status.configure(text=t("about.ready") if ff_ok else t("about.not_found"))
            hb_ok = bool(app._handbrake and os.path.isfile(app._handbrake))
            hb_v = getattr(app, "_handbrake_version", None)
            lbl_hb_status.configure(text=(f"{t('about.ready')} ({hb_v})" if hb_v else t("about.ready")) if hb_ok else t("about.not_found"))
            lbl_license.configure(text=t("about.license"))
            btn_close.configure(text=t("about.close"))
            style_segmented_group(lang_buttons, i18n.lang)
            update_path_labels()

        def update_dlg_theme():
            try:
                self.configure(bg=COLORS["bg_panel"])
                body_wrap.configure(bg=COLORS["bg_panel"])
                scroll_canvas.configure(bg=COLORS["bg_panel"])
                scroll_inner.configure(bg=COLORS["bg_panel"])
            except Exception:
                pass
            _apply_dialog_dark_mode(self)
            for w in (header_frame, header_inner, header_text, title_row):
                w.configure(bg=COLORS["bg_dark"])
            lbl_img.configure(bg=COLORS["bg_dark"], fg=COLORS["text_primary"])
            lbl_app_name.configure(bg=COLORS["bg_dark"], fg=COLORS["text_primary"])
            lbl_version.configure(bg=COLORS["bg_dark"], fg=COLORS["accent"])
            lbl_author.configure(bg=COLORS["bg_dark"], fg=COLORS["text_secondary"])
            header_sep.configure(bg=COLORS["border"])

            for c_card in (card_appearance, card_processing, card_diagnostics):
                c_card.configure(bg=COLORS["bg_card"], highlightbackground=COLORS["border"])
            for cat_lbl in (lbl_cat_a, lbl_cat_b, lbl_cat_c):
                cat_lbl.configure(bg=COLORS["bg_card"], fg=COLORS["accent"])
            for r in all_rows:
                r.configure(bg=COLORS["bg_card"])
            for cf in (*all_btn_frames, diag_action_box, btn_action_row):
                cf.configure(bg=COLORS["bg_card"])
            for tl in (*all_titles, lbl_diag_title):
                tl.configure(bg=COLORS["bg_card"], fg=COLORS["text_secondary"])
            for btn_dict, getter in segmented_groups:
                style_segmented_group(btn_dict, getter())

            is_busy = getattr(app, "_health_checking", False)
            btn_health_check.configure(
                bg=COLORS["bg_panel"],
                fg=COLORS["text_primary"] if not (app._ripping or is_busy) else COLORS["text_muted"],
                highlightbackground=COLORS["border"],
                activebackground=COLORS["bg_hover"],
                activeforeground=COLORS["text_primary"],
            )
            btn_export_txt.configure(
                bg=COLORS["bg_panel"],
                fg=COLORS["success"],
                highlightbackground=COLORS["border"],
                activebackground=COLORS["bg_hover"],
                activeforeground=COLORS["success"],
            )
            lbl_diag_help.configure(bg=COLORS["bg_card"], fg=COLORS["text_secondary"])
            sep_diag.configure(bg=COLORS["border"])

            ff_ok = bool(app._ffmpeg and os.path.isfile(app._ffmpeg))
            ff_header.configure(bg=COLORS["bg_card"])
            lbl_ffmpeg_title.configure(bg=COLORS["bg_card"], fg=COLORS["text_primary"])
            lbl_ffmpeg_status.configure(bg=COLORS["bg_card"], fg=COLORS["success"] if ff_ok else COLORS["error"])
            ff_path_frame.configure(bg=COLORS["bg_panel"], highlightbackground=COLORS["border"])
            lbl_path_ffmpeg.configure(bg=COLORS["bg_panel"], fg=COLORS["text_secondary"] if ff_ok else COLORS["text_muted"])
            btn_copy_ffmpeg.configure(bg=COLORS["bg_hover"], fg=COLORS["accent"] if ff_ok else COLORS["text_muted"])

            hb_ok = bool(app._handbrake and os.path.isfile(app._handbrake))
            hb_header.configure(bg=COLORS["bg_card"])
            lbl_hb_title.configure(bg=COLORS["bg_card"], fg=COLORS["text_primary"])
            lbl_hb_status.configure(bg=COLORS["bg_card"], fg=COLORS["success"] if hb_ok else COLORS["error"])
            hb_path_frame.configure(bg=COLORS["bg_panel"], highlightbackground=COLORS["border"])
            lbl_path_hb.configure(bg=COLORS["bg_panel"], fg=COLORS["text_secondary"] if hb_ok else COLORS["text_muted"])
            btn_copy_hb.configure(bg=COLORS["bg_hover"], fg=COLORS["accent"] if hb_ok else COLORS["text_muted"])

            footer_frame.configure(bg=COLORS["bg_panel"])
            lbl_license.configure(bg=COLORS["bg_panel"], fg=COLORS["text_secondary"])
            c_fg = COLORS.get("btn_primary_fg", "#FFFFFF")
            btn_close.configure(bg=COLORS["accent"], fg=c_fg, activebackground=COLORS["accent_hover"], activeforeground=c_fg)
            for tip in (tip_copy_ffmpeg, tip_copy_hb, tip_notification, *scanner_tips.values()):
                if hasattr(tip, "update_theme"):
                    tip.update_theme()
            update_path_labels()

        def update_dlg_scale():
            lbl_col = scale_val(170)
            scroll_canvas.configure(yscrollincrement=scale_val(18))
            h_icon = get_header_icon(scale_val(44))
            if h_icon and hasattr(self, "lbl_img"):
                self.lbl_img.configure(image=h_icon)
                self.lbl_img.image = h_icon
            for r in all_rows:
                r.grid_columnconfigure(0, weight=0, minsize=lbl_col)
            style_segmented_group(scale_buttons, i18n.scale)
            apply_dialog_geometry(is_initial=False)
            update_path_labels()

        self.update_theme = update_dlg_theme
        self.update_lang = update_dlg_lang
        self.update_scale = update_dlg_scale


def open_settings_dialog(app) -> SettingsDialog:
    """Open or focus the singleton SettingsDialog attached to app._about_dialog."""
    existing = getattr(app, "_about_dialog", None)
    if existing and existing.winfo_exists():
        existing.lift()
        existing.focus_force()
        return existing
    dlg = SettingsDialog(app)
    app._about_dialog = dlg
    return dlg


# ─────────────────────────────────────────────────────────────
#  Batch Rename Dialog
# ─────────────────────────────────────────────────────────────
class BatchRenameDialog(tk.Toplevel):
    """Unified Batch Rename dialog supporting VCD tracks and DVD titles/chapters with debounced preview."""

    def __init__(self, app):
        super().__init__(app)
        self.withdraw()
        self.app = app
        app._batch_rename_dialog = self

        self._focus_job = None
        self._preview_job = None
        self._cfg_job = None

        def _on_dlg_destroy(event):
            if event.widget == self:
                app._batch_rename_dialog = None
                for attr in ("_focus_job", "_preview_job", "_cfg_job"):
                    job = getattr(self, attr, None)
                    if job:
                        try:
                            self.after_cancel(job)
                        except Exception:
                            pass
                        setattr(self, attr, None)

        self.bind("<Destroy>", _on_dlg_destroy)
        self.title(t("batch.title"))
        self.configure(bg=COLORS["bg_panel"])
        if hasattr(app, "_set_window_icon"):
            app._set_window_icon(self)
        else:
            set_window_icon(self)
        _apply_dialog_dark_mode(self)

        tk.Label(
            self, text=t("batch.header"), font=FONTS["heading"], bg=COLORS["bg_panel"], fg=COLORS["text_primary"]
        ).pack(padx=24, pady=(20, 4), anchor="w")
        tk.Label(
            self, text=t("batch.inst"), font=FONTS["body"], bg=COLORS["bg_panel"], fg=COLORS["text_secondary"]
        ).pack(padx=24, pady=(0, 8), anchor="w")

        # Sequential section
        seq_frame = tk.Frame(self, bg=COLORS["bg_card"], highlightbackground=COLORS["border"], highlightthickness=1)
        seq_frame.pack(fill="x", padx=24, pady=(0, 10))

        seq_enabled = tk.BooleanVar(value=getattr(app, "_batch_seq_enabled", False))
        base_var = tk.StringVar(value=getattr(app, "_batch_base_name", "Track"))
        start_var = tk.StringVar(value=getattr(app, "_batch_start_index", "1"))

        def _save_batch_state(*_):
            app._batch_seq_enabled = seq_enabled.get()
            app._batch_base_name = base_var.get()
            app._batch_start_index = start_var.get()

        seq_enabled.trace_add("write", _save_batch_state)
        base_var.trace_add("write", _save_batch_state)
        start_var.trace_add("write", _save_batch_state)

        tk.Checkbutton(
            seq_frame,
            text=t("batch.seq_enable"),
            variable=seq_enabled,
            font=FONTS["body"],
            bg=COLORS["bg_card"],
            fg=COLORS["accent"],
            activebackground=COLORS["bg_card"],
            activeforeground=COLORS["accent"],
            selectcolor=COLORS["bg_dark"],
            cursor="hand2",
        ).pack(anchor="w", padx=12, pady=(10, 6))

        cfg_row = tk.Frame(seq_frame, bg=COLORS["bg_card"])
        cfg_row.pack(fill="x", padx=12, pady=(0, 10))
        tk.Label(cfg_row, text=t("batch.seq_base"), font=FONTS["small"], bg=COLORS["bg_card"], fg=COLORS["text_secondary"]).pack(
            side="left", padx=(0, 4)
        )
        input_bg = COLORS.get("bg_input", COLORS["bg_dark"])
        base_ent = tk.Entry(
            cfg_row, textvariable=base_var, font=FONTS["body"], bg=input_bg, fg=COLORS["text_primary"],
            insertbackground=COLORS["accent"], relief="flat", bd=4, width=14,
        )
        base_ent.pack(side="left", padx=(0, 14))

        tk.Label(cfg_row, text=t("batch.seq_start"), font=FONTS["small"], bg=COLORS["bg_card"], fg=COLORS["text_secondary"]).pack(
            side="left", padx=(0, 4)
        )
        start_ent = tk.Entry(
            cfg_row, textvariable=start_var, font=FONTS["body"], bg=input_bg, fg=COLORS["text_primary"],
            insertbackground=COLORS["accent"], relief="flat", bd=4, width=5,
        )
        start_ent.pack(side="left")

        # Collect items (VCD tracks vs DVD titles + chapters with separate sequential counters)
        batch_items = []
        title_counter = 0
        if getattr(app, "_source_type", "NONE") == "DVD":
            for t_idx, v in enumerate(app._videos):
                t_num = v.get("title_number", t_idx + 1)
                t_stem = v.get("custom_stem") or f"Title_{t_num:02d}"
                chaps = v.get("chapters_data", [])
                ch_pad = 3 if len(chaps) > 99 else 2
                batch_items.append({
                    "type": "title",
                    "title_idx": t_idx,
                    "chapter_num": None,
                    "tag": t("batch.tag_title"),
                    "label": t("batch.title_item").format(n=t_num),
                    "current_stem": t_stem,
                    "target": v,
                    "seq_offset": title_counter,
                    "seq_pad": 2,
                })
                title_counter += 1
                for ch_pos, ch in enumerate(chaps):
                    c_num = int(ch.get("chapter_number", 1))
                    c_stem = ch.get("custom_stem") or ch.get("name") or f"Chapter {c_num:02d}"
                    batch_items.append({
                        "type": "chapter",
                        "title_idx": t_idx,
                        "chapter_num": c_num,
                        "tag": t("batch.tag_chapter"),
                        "label": f"  T{t_num:02d} Ch {c_num:02d}:",
                        "current_stem": c_stem,
                        "target": ch,
                        "parent_title": v,
                        "seq_offset": ch_pos,
                        "seq_pad": ch_pad,
                    })
        else:
            tr_pad = 3 if len(app._videos) > 99 else 2
            for i, info in enumerate(app._videos):
                current_stem = info.get("custom_stem") or os.path.splitext(info["filename"])[0]
                batch_items.append({
                    "type": "track",
                    "title_idx": i,
                    "chapter_num": None,
                    "tag": t("batch.tag_track"),
                    "label": t("batch.track").format(n=i + 1),
                    "current_stem": current_stem,
                    "target": info,
                    "seq_offset": i,
                    "seq_pad": tr_pad,
                })

        # Scrollable list (grid + AutoHideScrollbar)
        scroll_frame = tk.Frame(self, bg=COLORS["bg_panel"])
        scroll_frame.pack(fill="both", expand=True, padx=24, pady=(0, 8))
        scroll_frame.grid_rowconfigure(0, weight=1)
        scroll_frame.grid_columnconfigure(0, weight=1)

        canvas = tk.Canvas(scroll_frame, bg=COLORS["bg_panel"], highlightthickness=0)
        canvas._can_scroll = True
        vsb = AutoHideScrollbar(scroll_frame, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=vsb.set)
        canvas.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")

        inner = tk.Frame(canvas, bg=COLORS["bg_panel"])
        canvas_win = canvas.create_window((0, 0), window=inner, anchor="nw")

        def _update_sr():
            self._cfg_job = None
            try:
                if canvas.winfo_exists():
                    canvas.configure(scrollregion=canvas.bbox("all"))
            except Exception:
                pass

        inner.bind(
            "<Configure>",
            lambda _e: (
                self.after_cancel(self._cfg_job) if self._cfg_job else None,
                setattr(self, "_cfg_job", self.after(20, _update_sr)),
            ),
        )
        canvas.bind("<Configure>", lambda e: canvas.itemconfig(canvas_win, width=e.width))

        total = len(batch_items)
        entry_vars: List[tk.StringVar] = []
        suffix_vars: List[tk.StringVar] = []
        preview_labels: List[tk.Label] = []
        manual_widgets = []
        seq_widgets = []
        row_widgets = []

        def _scroll_to_row(idx):
            try:
                if idx < 0 or idx >= len(row_widgets):
                    return
                r = row_widgets[idx]
                inner.update_idletasks()
                canvas.update_idletasks()
                r_y = r.winfo_y()
                r_h = r.winfo_height()
                canv_h = canvas.winfo_height()
                bbox = canvas.bbox("all")
                if not bbox or canv_h <= 0:
                    return
                total_h = bbox[3] - bbox[1]
                if total_h <= canv_h:
                    return
                yview = canvas.yview()
                vis_top = yview[0] * total_h
                vis_bot = vis_top + canv_h
                r_bot = r_y + r_h
                if r_bot > vis_bot:
                    canvas.yview_moveto(max(0.0, min(total_h - canv_h, r_bot - canv_h + scale_val(12)) / total_h))
                elif r_y < vis_top:
                    canvas.yview_moveto(min(1.0, max(0, r_y - scale_val(12)) / total_h))
            except Exception:
                pass

        def _on_enter_track(_event, idx):
            if not seq_enabled.get():
                if idx + 1 < total:
                    next_ent = manual_widgets[idx + 1][2]
                    next_ent.focus_set()
                    next_ent.selection_range(0, "end")
                    next_ent.icursor("end")
                    _scroll_to_row(idx + 1)
                elif hasattr(self, "_apply_btn") and self._apply_btn:
                    self._apply_btn.focus_set()
            else:
                if idx + 1 < total:
                    next_ent = seq_widgets[idx + 1][3]
                    next_ent.focus_set()
                    next_ent.selection_range(0, "end")
                    next_ent.icursor("end")
                    _scroll_to_row(idx + 1)
                elif hasattr(self, "_apply_btn") and self._apply_btn:
                    self._apply_btn.focus_set()
            return "break"

        def _on_shift_enter_track(_event, idx):
            if not seq_enabled.get():
                if idx > 0:
                    prev_ent = manual_widgets[idx - 1][2]
                    prev_ent.focus_set()
                    prev_ent.selection_range(0, "end")
                    prev_ent.icursor("end")
                    _scroll_to_row(idx - 1)
            else:
                if idx > 0:
                    prev_ent = seq_widgets[idx - 1][3]
                    prev_ent.focus_set()
                    prev_ent.selection_range(0, "end")
                    prev_ent.icursor("end")
                    _scroll_to_row(idx - 1)
                else:
                    start_ent.focus_set()
                    start_ent.selection_range(0, "end")
                    start_ent.icursor("end")
            return "break"

        base_ent.bind(
            "<Return>",
            lambda _e: (start_ent.focus_set(), start_ent.selection_range(0, "end"), start_ent.icursor("end"), "break")[-1],
        )

        def _on_enter_start(_event):
            if seq_widgets:
                first_suf = seq_widgets[0][3]
                first_suf.focus_set()
                first_suf.selection_range(0, "end")
                first_suf.icursor("end")
                _scroll_to_row(0)
            elif hasattr(self, "_apply_btn") and self._apply_btn:
                self._apply_btn.focus_set()
            return "break"

        start_ent.bind("<Return>", _on_enter_start)

        for i, item in enumerate(batch_items):
            row = tk.Frame(inner, bg=COLORS["bg_card"], highlightbackground=COLORS["border"], highlightthickness=1)
            row.pack(fill="x", pady=3)
            row_widgets.append(row)

            tag_color = COLORS["cyan"] if item["type"] in ("title", "track") else COLORS["accent"]
            tag_lbl = tk.Label(
                row, text=item["tag"], font=FONTS["small_bold"], bg=COLORS["bg_card"], fg=tag_color, width=9, anchor="w"
            )
            trk_lbl = tk.Label(
                row, text=item["label"], font=FONTS["badge"], bg=COLORS["bg_card"], fg=COLORS["text_primary"], width=13, anchor="w"
            )

            name_var = tk.StringVar(value=item["current_stem"])
            entry_vars.append(name_var)
            name_ent = tk.Entry(
                row, textvariable=name_var, font=FONTS["body"], bg=input_bg, fg=COLORS["text_primary"],
                insertbackground=COLORS["accent"], relief="flat", bd=4, width=20,
            )
            name_ent.bind("<Return>", lambda e, idx=i: _on_enter_track(e, idx))
            name_ent.bind("<Shift-Return>", lambda e, idx=i: _on_shift_enter_track(e, idx))
            name_ent.bind("<FocusIn>", lambda _e, idx=i: _scroll_to_row(idx))
            manual_widgets.append((tag_lbl, trk_lbl, name_ent))

            try:
                start_idx_init = int(start_var.get())
            except ValueError:
                start_idx_init = 1
            num_text = str(start_idx_init + item["seq_offset"]).zfill(item["seq_pad"])
            num_lbl = tk.Label(row, text=num_text, font=FONTS["badge"], bg=COLORS["bg_card"], fg=COLORS["cyan"], width=5)
            suf_lbl = tk.Label(row, text=t("batch.seq_suffix"), font=FONTS["small"], bg=COLORS["bg_card"], fg=COLORS["text_muted"])
            suf_var = tk.StringVar(value="")
            suffix_vars.append(suf_var)
            suf_ent = tk.Entry(
                row, textvariable=suf_var, font=FONTS["body"], bg=input_bg, fg=COLORS["text_primary"],
                insertbackground=COLORS["accent"], relief="flat", bd=4, width=16,
            )
            suf_ent.bind("<Return>", lambda e, idx=i: _on_enter_track(e, idx))
            suf_ent.bind("<Shift-Return>", lambda e, idx=i: _on_shift_enter_track(e, idx))
            suf_ent.bind("<FocusIn>", lambda _e, idx=i: _scroll_to_row(idx))
            seq_widgets.append((tag_lbl, num_lbl, suf_lbl, suf_ent))

            prev_lbl = tk.Label(
                row, text="", font=FONTS["mono"], bg=COLORS["bg_card"], fg=COLORS["text_secondary"], anchor="w", width=26
            )
            prev_lbl.pack(side="right", padx=(6, 12), pady=6)
            preview_labels.append(prev_lbl)

        def _compute_stem(i: int, start_idx: int, base: str, is_seq: bool) -> str:
            item = batch_items[i]
            num_str = str(start_idx + item["seq_offset"]).zfill(item["seq_pad"])
            if is_seq:
                suf = suffix_vars[i].get().strip()
                if item["type"] == "chapter":
                    if base and suf:
                        return f"{base} Ch {num_str} - {suf}"
                    if base:
                        return f"{base} Ch {num_str}"
                if base and suf:
                    return f"{base} {num_str} - {suf}"
                if base:
                    return f"{base} {num_str}"
                if suf:
                    return f"{num_str} - {suf}"
                return num_str
            return entry_vars[i].get().strip() or item["current_stem"]

        def _update_previews(*_):
            self._preview_job = None
            try:
                start_idx = int(start_var.get())
            except ValueError:
                start_idx = 1
            base = base_var.get().strip()
            is_seq = seq_enabled.get()

            for i in range(total):
                item = batch_items[i]
                num_str = str(start_idx + item["seq_offset"]).zfill(item["seq_pad"])
                seq_widgets[i][1].configure(text=num_str)
                p_stem = _compute_stem(i, start_idx, base, is_seq)
                clean = sanitize_filename(p_stem, fallback=f"Item_{i+1}")
                preview_labels[i].configure(text=f"→ {clean}")

        def _schedule_previews(*_):
            if self._preview_job:
                try:
                    self.after_cancel(self._preview_job)
                except Exception:
                    pass
            self._preview_job = self.after(40, _update_previews)

        def _toggle_mode(*_):
            is_seq = seq_enabled.get()
            cur_focus = None
            try:
                cur_focus = self.focus_get()
            except Exception:
                pass
            active_idx = None
            for idx in range(total):
                if cur_focus in (manual_widgets[idx][2], seq_widgets[idx][3]):
                    active_idx = idx
                    break

            for i in range(total):
                tag_m, trk_lbl, name_ent = manual_widgets[i]
                tag_s, num_lbl, suf_lbl, suf_ent = seq_widgets[i]
                for w in (tag_m, trk_lbl, name_ent, tag_s, num_lbl, suf_lbl, suf_ent):
                    w.pack_forget()
                if is_seq:
                    tag_s.pack(side="left", padx=(10, 4), pady=6)
                    num_lbl.pack(side="left", padx=(0, 6), pady=6)
                    suf_lbl.pack(side="left", padx=(0, 4), pady=6)
                    suf_ent.pack(side="left", fill="x", expand=True, padx=(0, 8), pady=6)
                else:
                    tag_m.pack(side="left", padx=(10, 4), pady=6)
                    trk_lbl.pack(side="left", padx=(0, 6), pady=6)
                    name_ent.pack(side="left", fill="x", expand=True, padx=(0, 8), pady=6)

            state = "normal" if is_seq else "disabled"
            base_ent.configure(state=state)
            start_ent.configure(state=state)
            _update_previews()

            if active_idx is not None:
                try:
                    target_ent = seq_widgets[active_idx][3] if is_seq else manual_widgets[active_idx][2]
                    target_ent.focus_set()
                    target_ent.selection_range(0, "end")
                except Exception:
                    pass

        seq_enabled.trace_add("write", _toggle_mode)
        base_var.trace_add("write", _schedule_previews)
        start_var.trace_add("write", _schedule_previews)
        for var in entry_vars:
            var.trace_add("write", _schedule_previews)
        for var in suffix_vars:
            var.trace_add("write", _schedule_previews)

        _toggle_mode()

        btn_row = tk.Frame(self, bg=COLORS["bg_panel"])
        btn_row.pack(fill="x", padx=24, pady=(4, 20))

        def apply_all():
            is_seq = seq_enabled.get()
            base = base_var.get().strip()
            try:
                start_idx = int(start_var.get())
            except ValueError:
                start_idx = 1

            for i, item in enumerate(batch_items):
                raw_stem = _compute_stem(i, start_idx, base, is_seq) if is_seq else entry_vars[i].get().strip()
                fallback_prefix = "Title" if item["type"] == "title" else ("Chapter" if item["type"] == "chapter" else "Track")
                clean_stem = sanitize_filename(raw_stem, fallback=f"{fallback_prefix}_{i+1}")

                if item["type"] in ("title", "track"):
                    item["target"]["custom_stem"] = clean_stem
                    card_idx = item["title_idx"]
                    if card_idx < len(app._cards):
                        app._cards[card_idx].set_custom_name(clean_stem)
                elif item["type"] == "chapter":
                    item["target"]["custom_stem"] = clean_stem
                    item["target"]["name"] = clean_stem
                    card_idx = item["title_idx"]
                    c_num = item["chapter_num"]
                    if card_idx < len(app._cards):
                        app._cards[card_idx].update_chapter_name_display(c_num, clean_stem)

            if hasattr(app, "_log"):
                app._log.log(t("log.batch_renamed").format(total=total), "success")
            self.destroy()

        btn_fg = COLORS.get("btn_primary_fg", "#FFFFFF")
        apply_btn = tk.Button(
            btn_row,
            text=t("batch.apply_all"),
            font=FONTS["body"],
            bg=COLORS["accent"],
            fg=btn_fg,
            activebackground=COLORS["accent_hover"],
            activeforeground=btn_fg,
            relief="flat",
            bd=0,
            padx=20,
            pady=8,
            cursor="hand2",
            command=apply_all,
        )
        apply_btn.pack(side="left", padx=(0, 8))
        apply_btn.bind("<Return>", lambda _e: apply_all())
        self._apply_btn = apply_btn

        cancel_btn = tk.Button(
            btn_row,
            text=t("batch.cancel"),
            font=FONTS["body"],
            bg=COLORS["bg_card"],
            fg=COLORS["text_secondary"],
            activebackground=COLORS["bg_hover"],
            activeforeground=COLORS["text_primary"],
            relief="flat",
            bd=0,
            padx=20,
            pady=8,
            cursor="hand2",
            command=self.destroy,
        )
        cancel_btn.pack(side="left")
        cancel_btn.bind("<Return>", lambda _e: self.destroy())
        self._cancel_btn = cancel_btn

        self.bind("<Escape>", lambda _e: self.destroy())

        self._manual_widgets = manual_widgets
        self._seq_widgets = seq_widgets
        self._base_ent = base_ent
        self._start_ent = start_ent
        self._seq_enabled = seq_enabled
        self._entry_vars = entry_vars
        self._suffix_vars = suffix_vars
        self._scroll_to_row = _scroll_to_row
        self._on_enter_track = _on_enter_track
        self._on_shift_enter_track = _on_shift_enter_track

        def _focus_initial():
            self._focus_job = None
            try:
                if seq_enabled.get():
                    base_ent.focus_set()
                    base_ent.selection_range(0, "end")
                    base_ent.icursor("end")
                elif manual_widgets:
                    manual_widgets[0][2].focus_set()
                    manual_widgets[0][2].selection_range(0, "end")
                    manual_widgets[0][2].icursor("end")
            except Exception:
                pass

        self._focus_job = self.after(60, _focus_initial)

        position_window_on_parent(
            self,
            app,
            width=scale_val(760),
            height=scale_val(600),
            min_w=scale_val(600),
            min_h=scale_val(480),
        )
        self.grab_set()


def open_batch_rename_dialog(app) -> BatchRenameDialog:
    return BatchRenameDialog(app)
