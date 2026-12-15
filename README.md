# Disc Ripper Pro

<p align="center">
  <img src="CompactDisc.png" alt="Disc Ripper Pro Logo" width="128"/>
</p>

<p align="center">
  <strong>A fast, easy-to-use tool to back up VCDs, DVDs, ISO images, and DVD folders on Windows</strong><br/>
  Effortlessly save movies, music videos, and audio tracks from <strong>VCD</strong> and <strong>DVD</strong> discs, <strong>ISO disc images</strong>, or <strong>copied DVD folders</strong> onto your computer — with chapter selection, multi-language audio tracks, and a clean modern interface.
</p>

<p align="center">
  <a href="README.md">English</a> | <a href="README.zh-CN.md">简体中文</a>
</p>

<p align="center">
  <img alt="Version" src="https://img.shields.io/badge/version-2.0.5-6C63FF?style=flat-square"/>
  <img alt="Platform" src="https://img.shields.io/badge/platform-Windows_7_--_11_(64--bit)-blue?style=flat-square"/>
  <img alt="License" src="https://img.shields.io/badge/license-MIT-22C55E?style=flat-square"/>
  <img alt="Python" src="https://img.shields.io/badge/python-3.9%2B-F59E0B?style=flat-square"/>
</p>

---

## 🌟 Highlights

- **Works with Discs, ISO Files & Local Folders**: Insert a physical VCD/DVD, pick an `.iso` disc image file, or choose a DVD folder already saved on your hard drive.
- **Reliable DVD & VCD Conversion**: Automatically detects your media and converts videos cleanly into MP4, MOV, MPG, or original VCD `.dat` files.
- **Pick Exact Titles & Chapters**: Save a whole movie/concert at once, or check only the specific chapters you want. Optionally export a matching `.txt` chapter timeline file.
- **Multi-Language Audio Support**: Easily view and pick the audio language or channel layout you want (such as Stereo or 5.1 Surround) for each title.
- **Smooth, High-DPI Ready Interface**: Crisp layout on 1080p, 2K, and 4K screens with Light/Dark themes, optional GPU acceleration, and zero distracting popup windows.

---

## ✨ What It Can Do

### 📀 DVD, ISO & Local Folder Features

| Feature | What It Does |
|---|---|
| 💿 **Physical Disc, ISO & Folder Support** | Rip directly from a DVD drive, open `.iso` disc image files, or load DVD folders already copied to your computer (including partial or loose video folders). |
| 📑 **Title & Chapter Selection** | Browse every title and chapter in expandable cards. Save the complete title or pick only individual chapters. |
| ⏱ **Chapter Timeline File (.txt)** | Optionally create a companion `.txt` file listing the exact start and end times of every chapter. |
| 🎧 **Audio Track Picker** | View all available audio tracks (track number, language, format, Stereo / 5.1 Surround) and choose which one to keep. |
| 📁 **Auto-Organize by Disc Name** | Optionally group saved files into a neat subfolder named after the disc or title. |
| 🔄 **One-Click Select All / None** | Quickly select or clear all titles and chapters at once, or toggle individual chapters freely. |
| 🛠 **Old & Scratched Disc Friendly** | Built-in audio/video sync protection helps keep sound and picture lined up on older discs. |

### 💿 VCD Features

| Feature | What It Does |
|---|---|
| ⚡ **Fast Direct Copy (.DAT)** | Copy original VCD video tracks straight to your computer without re-encoding for maximum speed. |
| 🎞 **Modern Video Conversion** | Convert VCD tracks into widely supported **MP4**, **MOV**, or **MPG** files. |
| 📐 **1080p Upscaling** | Optionally upscale standard VCD video to crisp 1080p (1440×1080 for 4:3, 1920×1080 for 16:9). |

### 🎵 Export Modes & Audio Formats

| Feature | What It Does |
|---|---|
| 🎬 **Video Mode** | Save video with audio in **MP4**, **MOV**, **MPG**, or **DAT** (VCD). |
| 🎧 **Audio Only Mode** | Extract just the soundtrack into **WAV** (uncompressed quality) or **MP3**. |
| 🔀 **Video + Audio Dual Mode** | Save both the video file and a separate audio file in a single run. |

### ⚡ Everyday Usability & Speed

| Feature | What It Does |
|---|---|
| ⚡ **Optional GPU Acceleration** | Enable hardware acceleration (Auto, NVIDIA NVENC, Intel QSV, or AMD AMF) in Settings for faster video conversion on supported PCs. |
| 🪟 **No Popup Command Windows** | Everything runs quietly in the background without flashing black command-line windows. |
| 🌓 **Light, Dark & System Themes** | Follow your Windows theme automatically, or switch between Light and Dark mode anytime. |
| 🔍 **Crisp on High-Resolution Screens** | Scales cleanly on 100%, 125%, and 150% Windows display settings, including 4K monitors. |
| 🏎 **Adjustable CPU Speed** | Choose **Low**, **Medium**, or **High** processing priority in Settings so you can keep using your PC comfortably while ripping. |
| ✏ **Easy File Renaming** | Rename any title or chapter inline before ripping, or use **Batch Rename** to number a whole list at once. |
| 📋 **Quick Paste & Smart Finish** | Press `Ctrl+V` anywhere in the main window to paste a folder or ISO path. When ripping from an ISO or folder, it offers to open your output folder instead of asking to eject a disc. |
| 📊 **Live Progress & Notifications** | Track current and overall progress inside the app, on your Windows taskbar icon, and via optional Windows completion notifications. |
| 🩺 **Disc Health Check** | Scan a disc for unreadable areas and save a clear health report if a disc is having trouble reading. |
| 🌐 **3 Built-In Languages** | Switch instantly between **English**, **简体中文**, and **繁體中文**. |

---

## 🖥 System Requirements

| Requirement | Minimum | Recommended |
|---|---|---|
| **Operating System** | Windows 7 SP1 (64-bit) | Windows 10 / 11 (64-bit) |
| **Processor** | Dual-core 64-bit CPU | Quad-core Intel Core i5 / AMD Ryzen or better |
| **Memory (RAM)** | 512 MB | 2 GB or more |
| **Disk Space** | ~200 MB for the app | 10+ GB free space for saved videos |
| **Optical Drive** | DVD / CD drive *(optional if using ISO/folders)* | Internal or USB 3.0 DVD drive |

---

## 🚀 Getting Started

### Option A: Installer or Portable Version (Recommended)

- **Installer**: Download and run **`Disc Ripper Pro Setup v2.0.5.exe`** from the `release` folder or [Releases](../../releases) page.
- **Portable (No Install)**: Download **`Disc_Ripper_Pro_Portable_v2.0.5.zip`**, unzip it anywhere, and double-click **`Disc Ripper Pro.exe`**.
  *(Keep the `_internal` and `ffmpeg` folders in the same folder as `Disc Ripper Pro.exe`.)*

### Option B: Run from Source

1. **Download the code**:
   ```bash
   git clone https://github.com/jjsiew2014-art/vcd-ripper-pro.git
   cd vcd-ripper-pro
   ```
2. **Install Python dependencies** (Python 3.9+):
   ```bash
   pip install -r requirements.txt
   ```
3. **Set up video tools** *(if not already in `ffmpeg/bin/`)*:
   ```bash
   python setup_ffmpeg.py
   ```
4. **Launch the app**:
   ```bash
   python vcd_ripper.py
   ```
   Or double-click `launch.bat`.

---

## 📖 Quick Usage Guide

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ [💿 Logo] Disc Ripper Pro v2.0.5               [⏏ Eject] [✏ Rename] [⚙ Settings] [Log] │
├───────────────────┬────────────────────────────────────────────────┬───────────────────┤
│ SOURCE            │ VIDEO & CHAPTER LIST                           │ EXPORT OPTIONS    │
│                   │                                                │                   │
│ 💿 Disc / ISO /   │ 📼 Title 01 (DVD-Video, 01:45:12, 720×480) ✏   │ Mode:             │
│    Folder         │    ├─ ☑ Chapter 01 (00:00 → 05:20) ✏           │ (•) Video         │
│    [Scan]         │    ├─ ☑ Chapter 02 (05:20 → 12:45) ✏           │ ( ) Audio Only    │
│                   │    └─ ☑ Chapter 03 (12:45 → 24:10) ✏           │ ( ) Video + Audio │
│ Selection:        │                                                │                   │
│ [☑ ALL] [☐ NONE]  │ 📼 Title 02 (DVD-Video, 00:25:00) ✏            │ Format: MP4 / MOV │
│                   │    └─ ☑ Chapter 01 ...                         │ [⚡ Start Ripping]│
└───────────────────┴────────────────────────────────────────────────┴───────────────────┘
```

1. **Choose Your Source**:
   - Insert a VCD or DVD into your drive, **or** click **Browse** to select an `.iso` file or an extracted DVD/VCD folder (you can also press `Ctrl+V` to paste a path).
2. **Select What to Save**:
   - Check the titles or individual chapters you want.
   - Click **✏** next to any item to rename it, or use **Batch Rename** in the top bar.
3. **Pick Your Output Settings**:
   - On the right panel, choose **Video**, **Audio Only**, or **Video + Audio**, and pick your format (**MP4**, **MOV**, **MPG**, **DAT**, **WAV**, or **MP3**).
   - Pick your preferred **Audio Track** if the disc has multiple languages.
   - Optionally check **Create folder with DVD title** or **Generate Chapter Timeline File (.txt)**.
4. **Start Ripping**:
   - Click **⚡ Start Ripping** and watch live progress in the app or on your Windows taskbar.
   - You can click **⏹ Stop Ripping** anytime if you need to cancel.

---

## ⚙ Settings

Click **⚙ Settings** in the top bar to customize:
- **Appearance**: System, Light, or Dark mode.
- **Interface Scale**: 100%, 125%, or 150%.
- **Hardware Acceleration**: CPU (Software), Auto, NVIDIA NVENC, Intel QSV, or AMD AMF.
- **Processing Priority**: Low, Medium, or High.
- **Frame Rate Mode**: Original (Passthrough) or Constant Frame Rate (CFR).
- **Notifications**: Enable or disable Windows completion alerts.
- **Language**: English, 简体中文, or 繁體中文.

---

## 🔧 Building Releases

To package the standalone app and installer:

1. Run `build.bat` to create `dist/Disc Ripper Pro/` and the portable ZIP in `Release/`.
2. Run `build_installer.bat` (requires Inno Setup 6) to create `Disc Ripper Pro Setup v2.0.5.exe` in `Release/`.

---

## 📄 License

This project is licensed under the **MIT License** — see the [LICENSE](LICENSE) file for details.

Developed by **jjsiew2014-art**.
