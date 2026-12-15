"""
rip_pipeline.py - Progress/ETA Parsers & Thread-Safe Coalescing UI Event Queue
Part of Disc Ripper Pro
"""

import queue
import re
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple


@dataclass
class FFmpegProgress:
    frame: Optional[int] = None
    fps: Optional[float] = None
    speed: Optional[float] = None
    time_secs: Optional[float] = None
    size_kb: Optional[int] = None


@dataclass
class HandBrakeProgress:
    task_idx: int = 1
    task_total: int = 1
    pct: float = 0.0
    fps: Optional[float] = None
    avg_fps: Optional[float] = None
    eta_str: Optional[str] = None


_FF_FRAME_RE = re.compile(r"frame=\s*(\d+)")
_FF_FPS_RE = re.compile(r"fps=\s*([\d\.]+)")
_FF_SPEED_RE = re.compile(r"speed=\s*([\d\.]+)x")
_FF_TIME_RE = re.compile(r"time=(\d+):(\d+):(\d+\.?\d*)")
_FF_SIZE_RE = re.compile(r"size=\s*(\d+)kB")

_HB_PROG_RE = re.compile(
    r"Encoding:\s+task\s+(\d+)\s+of\s+(\d+),\s+([\d\.]+)\s*%"
    r"(?:.*?\(([\d\.]+)\s*fps,\s*avg\s*([\d\.]+)\s*fps,\s*ETA\s*([^\)]+)\))?"
)


def parse_ffmpeg_progress(line: str) -> Optional[FFmpegProgress]:
    """Parse an FFmpeg stderr progress line into structured metrics."""
    if not line or ("frame=" not in line and "speed=" not in line and not ("size=" in line and "time=" in line)):
        return None
    fm = _FF_FRAME_RE.search(line)
    fpsm = _FF_FPS_RE.search(line)
    spm = _FF_SPEED_RE.search(line)
    tm = _FF_TIME_RE.search(line)
    sm = _FF_SIZE_RE.search(line)

    t_secs = None
    if tm:
        h, m, s = tm.groups()
        t_secs = int(h) * 3600 + int(m) * 60 + float(s)

    return FFmpegProgress(
        frame=int(fm.group(1)) if fm else None,
        fps=float(fpsm.group(1)) if fpsm else None,
        speed=float(spm.group(1)) if spm else None,
        time_secs=t_secs,
        size_kb=int(sm.group(1)) if sm else None,
    )


def parse_handbrake_progress(line: str) -> Optional[HandBrakeProgress]:
    """Parse a HandBrakeCLI Encoding line including fps, avg fps, and ETA."""
    if not line or "Encoding:" not in line:
        return None
    m = _HB_PROG_RE.search(line)
    if not m:
        return None
    return HandBrakeProgress(
        task_idx=max(1, int(m.group(1))),
        task_total=max(1, int(m.group(2))),
        pct=float(m.group(3)),
        fps=float(m.group(4)) if m.group(4) else None,
        avg_fps=float(m.group(5)) if m.group(5) else None,
        eta_str=m.group(6).strip() if m.group(6) else None,
    )


def format_eta(seconds: float) -> str:
    """Format a duration in seconds as MM:SS or HH:MM:SS."""
    if seconds is None or seconds < 0:
        return "--:--"
    secs = int(round(seconds))
    h, rem = divmod(secs, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h:d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def format_hb_eta(eta_raw: Optional[str]) -> str:
    """Convert HandBrake '00h02m15s' into '2:15' or '1:02:15'."""
    if not eta_raw:
        return ""
    m = re.match(r"^(\d+)h(\d+)m(\d+)s$", eta_raw.strip())
    if not m:
        return eta_raw.strip()
    h, mn, s = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if h > 0:
        return f"{h:d}:{mn:02d}:{s:02d}"
    return f"{mn:02d}:{s:02d}"


class UIEventQueue:
    """
    Thread-safe queue for worker threads -> main Tk thread UI updates.
    - Coalesces rapid progress updates so only the latest progress event per drain runs.
    - Batches log entries into a single Text widget transaction per 33ms tick.
    - Rate-limits noisy warning/error lines (max_errors_per_sec) so scratched discs
      cannot flood the Tk event loop.
    """

    def __init__(self, max_errors_per_sec: int = 5):
        self._q: "queue.Queue[Tuple[str, Any]]" = queue.Queue()
        self._max_errors_per_sec = max_errors_per_sec
        self._err_window_start = 0.0
        self._err_window_count = 0
        self._suppressed_errors = 0

    def push_log(self, msg: str, tag: str = "info", is_noisy_error: bool = False) -> None:
        if is_noisy_error:
            now = time.monotonic()
            if now - self._err_window_start >= 1.0:
                if self._suppressed_errors > 0:
                    self._q.put(("log", (f"... ({self._suppressed_errors} repetitive stream warnings suppressed)", "warning")))
                    self._suppressed_errors = 0
                self._err_window_start = now
                self._err_window_count = 0
            self._err_window_count += 1
            if self._err_window_count > self._max_errors_per_sec:
                self._suppressed_errors += 1
                return
        self._q.put(("log", (msg, tag)))

    def push_progress(self, payload: Dict[str, Any]) -> None:
        self._q.put(("progress", payload))

    def push_card_status(self, card_idx: int, chapter_num: Optional[int], status: str, detail: str = "", output_path: Optional[str] = None) -> None:
        self._q.put(("card_status", (card_idx, chapter_num, status, detail, output_path)))

    def push_call(self, fn: Callable[[], None]) -> None:
        self._q.put(("call", fn))

    def drain(
        self,
        on_logs: Optional[Callable[[List[Tuple[str, str]]], None]] = None,
        on_progress: Optional[Callable[[Dict[str, Any]], None]] = None,
        on_card_status: Optional[Callable[[int, Optional[int], str, str, Optional[str]], None]] = None,
    ) -> int:
        """
        Drain all pending events. Progress events are coalesced to the latest one.
        Returns total raw items drained.
        """
        logs: List[Tuple[str, str]] = []
        latest_progress: Optional[Dict[str, Any]] = None
        card_statuses: List[Tuple[int, Optional[int], str, str, Optional[str]]] = []
        calls: List[Callable[[], None]] = []
        count = 0

        while True:
            try:
                kind, payload = self._q.get_nowait()
            except queue.Empty:
                break
            count += 1
            if kind == "log":
                logs.append(payload)
            elif kind == "progress":
                latest_progress = payload
            elif kind == "card_status":
                card_statuses.append(payload)
            elif kind == "call":
                calls.append(payload)

        if logs and on_logs:
            on_logs(logs)
        if latest_progress is not None and on_progress:
            on_progress(latest_progress)
        if card_statuses and on_card_status:
            for item in card_statuses:
                on_card_status(*item)
        for fn in calls:
            try:
                fn()
            except Exception:
                pass
        return count
