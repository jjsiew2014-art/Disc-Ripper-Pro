"""
iso_handler.py - Windows Native ISO Disc Image Mounting & Lifecycle Manager
Part of Disc Ripper Pro

Provides Unicode-safe mounting and dismounting of .iso disc images via
Windows' built-in Storage PowerShell cmdlets (Mount-DiskImage / Get-DiskImage /
Dismount-DiskImage) without requiring administrator privileges or third-party
Python dependencies.
"""

import json
import os
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional


class IsoMountError(RuntimeError):
    """Raised when mounting or dismounting an ISO image fails."""


@dataclass
class IsoMountInfo:
    """Represents a mounted ISO image and its assigned virtual drive."""
    iso_path: str
    drive_letter: str
    mount_root: str
    mounted_by_app: bool = True

    @property
    def iso_name(self) -> str:
        return Path(self.iso_path).name

    @property
    def iso_stem(self) -> str:
        return Path(self.iso_path).stem


def _get_subprocess_kwargs() -> Dict[str, Any]:
    """Return Windows-safe subprocess kwargs that suppress console windows."""
    try:
        import dvd_engine
        return dvd_engine.get_subprocess_kwargs()
    except Exception:
        kwargs: Dict[str, Any] = {}
        if sys.platform == "win32":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        return kwargs


def is_iso_file(path: Optional[str]) -> bool:
    """Return True if path points to an existing .iso file."""
    if not path:
        return False
    try:
        p = Path(path)
        return p.is_file() and p.suffix.lower() == ".iso"
    except Exception:
        return False


def find_iso_files_in_dir(folder: Optional[str]) -> List[str]:
    """Return a sorted list of .iso file paths directly inside folder."""
    if not folder:
        return []
    isos: List[str] = []
    try:
        p = Path(folder)
        if not p.is_dir():
            return []
        with os.scandir(p) as it:
            for entry in it:
                try:
                    if entry.is_file() and entry.name.lower().endswith(".iso"):
                        isos.append(str(Path(entry.path).resolve()))
                except OSError:
                    pass
    except OSError:
        return []
    isos.sort(key=lambda s: Path(s).name.lower())
    return isos


def _parse_json_from_stdout(stdout: str) -> Optional[Dict[str, Any]]:
    """Extract the JSON object emitted by the PowerShell helper script."""
    if not stdout:
        return None
    for line in reversed(stdout.splitlines()):
        stripped = line.strip()
        if stripped.startswith("{") and stripped.endswith("}"):
            try:
                data = json.loads(stripped)
                if isinstance(data, dict):
                    return data
            except json.JSONDecodeError:
                continue
    return None


def _run_powershell_for_iso(script: str, iso_path: str, timeout: float = 20.0) -> subprocess.CompletedProcess:
    """Execute a PowerShell snippet with DRP_ISO_PATH passed safely via env."""
    env = os.environ.copy()
    env["DRP_ISO_PATH"] = os.path.abspath(iso_path)
    cmd = [
        "powershell.exe",
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy", "Bypass",
        "-Command", script,
    ]
    kwargs = _get_subprocess_kwargs()
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env=env,
        **kwargs,
    )


_MOUNT_PS_SCRIPT = r"""
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$ErrorActionPreference = 'Stop'
$p = [System.IO.Path]::GetFullPath($env:DRP_ISO_PATH)
if (-not (Test-Path -LiteralPath $p -PathType Leaf)) {
    throw "ISO file not found: $p"
}
$already = $false
$img = $null
try {
    $img = Get-DiskImage -ImagePath $p -ErrorAction SilentlyContinue
} catch {
    $img = $null
}
if ($img -and $img.Attached) {
    $already = $true
} else {
    $img = Mount-DiskImage -ImagePath $p -PassThru -ErrorAction Stop
    $already = $false
}
$dl = $null
for ($i = 0; $i -lt 25; $i++) {
    try {
        $cur = Get-DiskImage -ImagePath $p -ErrorAction SilentlyContinue
        if ($cur) {
            $vol = $cur | Get-Volume -ErrorAction SilentlyContinue | Where-Object { $_.DriveLetter } | Select-Object -First 1
            if ($vol -and $vol.DriveLetter) {
                $dl = [string]$vol.DriveLetter
                break
            }
        }
    } catch {
    }
    Start-Sleep -Milliseconds 200
}
@{ drive_letter = $dl; already_mounted = $already } | ConvertTo-Json -Compress
""".strip()

_DISMOUNT_PS_SCRIPT = r"""
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$ErrorActionPreference = 'Stop'
$p = [System.IO.Path]::GetFullPath($env:DRP_ISO_PATH)
$img = $null
try {
    $img = Get-DiskImage -ImagePath $p -ErrorAction SilentlyContinue
} catch {
    $img = $null
}
if ($img -and $img.Attached) {
    Dismount-DiskImage -ImagePath $p -ErrorAction Stop | Out-Null
    @{ dismounted = $true } | ConvertTo-Json -Compress
} else {
    @{ dismounted = $false } | ConvertTo-Json -Compress
}
""".strip()


class IsoManager:
    """
    Tracks and manages ISO mounts for the application lifecycle.

    Guarantees that switching ISOs, ejecting, clearing disc state, or exiting
    the application cleanly dismounts any virtual drive mounted by the app.
    """

    def __init__(self):
        self._lock = threading.RLock()
        self._active_mount: Optional[IsoMountInfo] = None

    @property
    def active_mount(self) -> Optional[IsoMountInfo]:
        with self._lock:
            return self._active_mount

    def is_mount_active(self, mount_info: Optional[IsoMountInfo] = None) -> bool:
        """Return True if the specified (or active) ISO mount root is accessible."""
        info = mount_info or self.active_mount
        if not info:
            return False
        try:
            p = Path(info.mount_root)
            return p.exists() and p.is_dir()
        except OSError:
            return False

    def mount_iso(self, iso_path: str, timeout: float = 25.0) -> IsoMountInfo:
        """
        Mount an .iso file on Windows and return its IsoMountInfo.

        If another ISO is currently mounted by the app, it is dismounted first.
        If the requested ISO is already mounted in Windows, its existing drive
        letter is reused with mounted_by_app=False.
        """
        if sys.platform != "win32":
            raise IsoMountError("ISO mounting is only supported on Windows.")

        if not iso_path or not is_iso_file(iso_path):
            raise IsoMountError(f"ISO file does not exist or is not a .iso file: {iso_path}")

        norm_path = str(Path(iso_path).resolve())

        with self._lock:
            # If the exact same ISO is already active and accessible, reuse it
            if (
                self._active_mount
                and os.path.normcase(self._active_mount.iso_path) == os.path.normcase(norm_path)
                and self.is_mount_active(self._active_mount)
            ):
                return self._active_mount

            # Dismount previous app-mounted ISO before mounting a new one
            if self._active_mount:
                try:
                    self.dismount_iso(force=False)
                except Exception:
                    pass

            try:
                proc = _run_powershell_for_iso(_MOUNT_PS_SCRIPT, norm_path, timeout=timeout)
            except subprocess.TimeoutExpired as exc:
                raise IsoMountError(f"Timed out mounting ISO image: {Path(norm_path).name}") from exc
            except FileNotFoundError as exc:
                raise IsoMountError("PowerShell is not available to mount ISO images.") from exc
            except Exception as exc:
                raise IsoMountError(f"Failed to invoke Windows ISO mounter: {exc}") from exc

            if proc.returncode != 0:
                err_msg = (proc.stderr or proc.stdout or "").strip()
                raise IsoMountError(f"Windows failed to mount ISO image: {err_msg or f'exit code {proc.returncode}'}")

            parsed = _parse_json_from_stdout(proc.stdout)
            if not parsed or not parsed.get("drive_letter"):
                # If we just attached the ISO without getting a drive letter, clean up the orphan virtual drive
                if parsed is not None and not parsed.get("already_mounted", False):
                    try:
                        _run_powershell_for_iso(_DISMOUNT_PS_SCRIPT, norm_path, timeout=10.0)
                    except Exception:
                        pass
                raise IsoMountError(
                    "ISO image attached, but Windows did not assign a drive letter. "
                    "The ISO may be corrupted or use an unsupported filesystem."
                )

            drive_letter = str(parsed["drive_letter"]).strip().rstrip(":\\").upper()
            if not drive_letter or len(drive_letter) != 1 or not drive_letter.isalpha():
                raise IsoMountError(f"Invalid drive letter returned by Windows: {drive_letter!r}")

            mount_root = f"{drive_letter}:\\"
            already_mounted = bool(parsed.get("already_mounted", False))

            # Wait briefly for Windows filesystem driver to expose the mounted root
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                try:
                    if os.path.isdir(mount_root):
                        break
                except OSError:
                    pass
                time.sleep(0.15)

            info = IsoMountInfo(
                iso_path=norm_path,
                drive_letter=drive_letter,
                mount_root=mount_root,
                mounted_by_app=not already_mounted,
            )
            self._active_mount = info
            return info

    def dismount_iso(self, iso_path: Optional[str] = None, force: bool = False, timeout: float = 15.0) -> bool:
        """
        Dismount the specified (or currently active) ISO image.

        When force=False, an ISO that was already mounted externally before the
        app selected it (mounted_by_app=False) is NOT dismounted—only the app's
        tracking state is cleared. When force=True (e.g., user clicked Eject),
        it is dismounted regardless.
        """
        if sys.platform != "win32":
            with self._lock:
                self._active_mount = None
            return False

        with self._lock:
            target_info = self._active_mount
            target_path = iso_path or (target_info.iso_path if target_info else None)
            if not target_path:
                return False

            mounted_by_app = True
            matches_active = bool(
                target_info and os.path.normcase(target_info.iso_path) == os.path.normcase(target_path)
            )
            if matches_active:
                mounted_by_app = target_info.mounted_by_app

            if not mounted_by_app and not force:
                if matches_active:
                    self._active_mount = None
                return False

            try:
                proc = _run_powershell_for_iso(_DISMOUNT_PS_SCRIPT, target_path, timeout=timeout)
                if proc.returncode != 0:
                    return False
                parsed = _parse_json_from_stdout(proc.stdout)
                if matches_active:
                    self._active_mount = None
                return bool(parsed and parsed.get("dismounted", False))
            except Exception:
                return False

    def dismount_all(self) -> None:
        """Dismount any active ISO that was mounted by this application."""
        try:
            self.dismount_iso(force=False)
        except Exception:
            pass
