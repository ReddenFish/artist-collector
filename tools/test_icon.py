#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""画师收集器 · 图标 / 任务栏回归测试

覆盖：
  1. app/assets/artist.ico 的 6 个尺寸帧（16/32/48/64/128/256）及其哈希；
  2. 画师收集器.exe 的 Win32 图标资源：用 PrivateExtractIconsW 逐尺寸取出 HICON，
     与 artist.ico 对应帧逐像素比较（同一份图标）；
  3. 独立端口启动 app/desktop.py（默认 8798，绝不用真实端口 8788）：
     - 窗口标题、窗口 ICON_SMALL(16x16) / ICON_BIG(32x32) 与 artist.ico 帧一致；
     - 进程日志声明 app_user_model_id=ArtistCollector.Desktop；
     - 主屏任务栏截图里能找到 artist.ico 图标（模板匹配，非 Python 图标）；
     - 关闭窗口后后台服务保留，再用 --backend-only 启动时复用同一后台进程；
  4. 通过 画师收集器.exe --port <独立端口> 启动：启动器正常退出、后台自动拉起、
     窗口/任务栏仍是同一 artist 图标和同一 AppUserModelID。

测试只操作自己启动的窗口/进程；结束（包括失败时）清理临时窗口、自己拉起的后台
与临时数据目录，并确认 8788 的真实后台 PID 未变。

用法：
    python tools/test_icon.py                 # 完整测试（需要可见桌面/任务栏）
    python tools/test_icon.py --skip-taskbar  # 不截屏/不检查任务栏（无头会话）
    python tools/test_icon.py --skip-exe      # 只测 desktop.py，不启动 exe
    python tools/test_icon.py --keep-temp     # 失败排查时保留临时数据目录

依赖：Pillow、numpy（当前环境已安装）。仅支持 Windows。
"""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from ctypes import wintypes
from datetime import datetime
from pathlib import Path

try:
    from PIL import Image, ImageGrab
except Exception as exc:  # pragma: no cover
    print("需要 Pillow：%r" % (exc,))
    raise SystemExit(2)

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "app"
ICON_PATH = APP_DIR / "assets" / "artist.ico"
DESKTOP_PATH = APP_DIR / "desktop.py"
EXE_PATH = ROOT / "画师收集器.exe"
SHOT_DIR = APP_DIR / "screenshots" / "icon"
DESKTOP_LOG = ROOT / "data" / "logs" / "desktop.log"
LAUNCHER_LOG = ROOT / "data" / "logs" / "launcher-exe.log"
WINDOW_TITLE = "画师收集器"
APP_USER_MODEL_ID = "ArtistCollector.Desktop"
REAL_PORT = 8788  # 只观测，绝不启动/停止/改写
ICON_SIZES = (16, 32, 48, 64, 128, 256)
TASKBAR_ICON_SIZE = 24
TASKBAR_MAX_MAE = 25.0  # 实测：artist 图标 ~11；非 artist 图标 ~68

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)

LRESULT = ctypes.c_ssize_t
user32.SendMessageTimeoutW.argtypes = [
    wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
    wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p),
]
user32.SendMessageTimeoutW.restype = LRESULT
user32.GetClassLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetClassLongPtrW.restype = ctypes.c_void_p
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL
user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetIconInfo.argtypes = [wintypes.HICON, ctypes.c_void_p]
user32.GetIconInfo.restype = wintypes.BOOL
user32.GetDC.argtypes = [wintypes.HWND]
user32.GetDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.DestroyIcon.argtypes = [wintypes.HICON]
user32.DestroyIcon.restype = wintypes.BOOL
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.BringWindowToTop.argtypes = [wintypes.HWND]
user32.PrivateExtractIconsW.argtypes = [
    wintypes.LPCWSTR, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    ctypes.POINTER(wintypes.HICON), ctypes.POINTER(wintypes.UINT), wintypes.UINT, wintypes.UINT,
]
user32.PrivateExtractIconsW.restype = wintypes.UINT
user32.GetWindowThreadProcessId.restype = wintypes.DWORD

gdi32.GetObjectW.argtypes = [wintypes.HGDIOBJ, ctypes.c_int, ctypes.c_void_p]
gdi32.GetDIBits.argtypes = [
    wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
    ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT,
]
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteObject.restype = wintypes.BOOL

kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
]
kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL

WM_GETICON = 0x007F
WM_CLOSE = 0x0010
ICON_SMALL, ICON_BIG, ICON_SMALL2 = 0, 1, 2
GCLP_HICON, GCLP_HICONSM = -14, -34
SMTO_ABORTIFHUNG = 0x0002
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
PROCESS_TERMINATE = 0x0001
CREATE_NO_WINDOW = 0x08000000


class TestFailure(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# Win32 结构/基础工具
# ---------------------------------------------------------------------------
class ICONINFO(ctypes.Structure):
    _fields_ = [
        ("fIcon", wintypes.BOOL), ("xHotspot", wintypes.DWORD), ("yHotspot", wintypes.DWORD),
        ("hbmMask", wintypes.HBITMAP), ("hbmColor", wintypes.HBITMAP),
    ]


class BITMAP(ctypes.Structure):
    _fields_ = [
        ("bmType", wintypes.LONG), ("bmWidth", wintypes.LONG), ("bmHeight", wintypes.LONG),
        ("bmWidthBytes", wintypes.LONG), ("bmPlanes", wintypes.WORD), ("bmBitsPixel", wintypes.WORD),
        ("bmBits", ctypes.c_void_p),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


def rgba_sha256(img: Image.Image) -> str:
    img = img.convert("RGBA")
    return hashlib.sha256(img.tobytes()).hexdigest()


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def hicon_info(hicon) -> dict | None:
    """把 HICON 的彩色位图转成 RGBA Pillow 图像；调用方随后 DestroyIcon/DeleteObject。"""
    if not hicon:
        return None
    ii = ICONINFO()
    if not user32.GetIconInfo(wintypes.HICON(hicon), ctypes.byref(ii)):
        return {"error": "GetIconInfo failed err=%d" % ctypes.get_last_error()}
    try:
        if not ii.hbmColor:
            return {"error": "icon has no color bitmap"}
        bm = BITMAP()
        if not gdi32.GetObjectW(ii.hbmColor, ctypes.sizeof(bm), ctypes.byref(bm)):
            return {"error": "GetObject failed"}
        w, h, bpp = int(bm.bmWidth), abs(int(bm.bmHeight)), int(bm.bmBitsPixel)
        bih = BITMAPINFOHEADER()
        bih.biSize = ctypes.sizeof(bih)
        bih.biWidth = w
        bih.biHeight = -h  # top-down
        bih.biPlanes = 1
        bih.biBitCount = 32
        bih.biCompression = 0  # BI_RGB
        buf = ctypes.create_string_buffer(w * h * 4)
        hdc = user32.GetDC(None)
        try:
            lines = gdi32.GetDIBits(hdc, ii.hbmColor, 0, h, buf, ctypes.byref(bih), 0)
        finally:
            user32.ReleaseDC(None, hdc)
        if not lines:
            return {"error": "GetDIBits failed err=%d" % ctypes.get_last_error()}
        rgba = bytearray(buf.raw)
        for i in range(0, len(rgba), 4):
            rgba[i], rgba[i + 1], rgba[i + 2] = rgba[i + 2], rgba[i + 1], rgba[i]
        img = Image.frombuffer("RGBA", (w, h), bytes(rgba), "raw", "RGBA", 0, 1).copy()
        return {"w": w, "h": h, "bpp": bpp, "img": img, "sha256": rgba_sha256(img)}
    finally:
        if ii.hbmColor:
            gdi32.DeleteObject(ii.hbmColor)
        if ii.hbmMask:
            gdi32.DeleteObject(ii.hbmMask)


def enum_windows() -> list[dict]:
    out: list[dict] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _lparam):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        n = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        cls = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls, 256)
        out.append({
            "hwnd": int(hwnd), "pid": int(pid.value), "title": buf.value,
            "cls": cls.value, "visible": bool(user32.IsWindowVisible(hwnd)),
        })
        return True

    user32.EnumWindows(cb, 0)
    return out


def find_app_windows(pid: int | None = None) -> list[dict]:
    wins = []
    for w in enum_windows():
        if w["visible"] and w["title"] == WINDOW_TITLE:
            if pid is None or w["pid"] == pid:
                wins.append(w)
    return wins


def process_image_name(pid: int) -> str | None:
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return None
    try:
        size = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(1024)
        if not kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return None
        return buf.value
    finally:
        kernel32.CloseHandle(h)


def process_alive(pid: int) -> bool:
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return False
    try:
        code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(h, ctypes.byref(code)):
            return False
        return code.value == 259  # STILL_ACTIVE
    finally:
        kernel32.CloseHandle(h)


def process_cmdline(pid: int) -> str:
    ps = (
        "$ProgressPreference='SilentlyContinue'; "
        "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; "
        "(Get-CimInstance Win32_Process -Filter 'ProcessId=%d').CommandLine" % int(pid)
    )
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True, timeout=15,
        )
        return r.stdout.decode("utf-8", "replace").strip()
    except Exception:
        return ""


def force_kill_pid(pid: int) -> bool:
    h = kernel32.OpenProcess(PROCESS_TERMINATE, False, pid)
    if not h:
        return False
    try:
        return bool(kernel32.TerminateProcess(h, 1))
    finally:
        kernel32.CloseHandle(h)


def get_window_icons(hwnd: int) -> dict:
    """读取窗口的 ICON_SMALL / ICON_BIG / ICON_SMALL2 以及类图标（用于证据）。"""
    out: dict = {}
    for i, name in enumerate(("ICON_SMALL", "ICON_BIG", "ICON_SMALL2")):
        res = ctypes.c_void_p()
        ok = user32.SendMessageTimeoutW(
            hwnd, WM_GETICON, i, 0, SMTO_ABORTIFHUNG, 2000, ctypes.byref(res)
        )
        handle = int(res.value or 0)
        info = hicon_info(handle) if handle else None
        out[name] = {
            "send_ok": bool(ok), "handle": handle,
            "info": None if info is None else {
                k: v for k, v in info.items() if k != "img"
            },
            "_img": None if info is None else info.get("img"),
        }
    for name, idx in (("GCLP_HICON", GCLP_HICON), ("GCLP_HICONSM", GCLP_HICONSM)):
        handle = int(user32.GetClassLongPtrW(hwnd, idx) or 0)
        info = hicon_info(handle) if handle else None
        out[name] = {
            "handle": handle,
            "info": None if info is None else {
                k: v for k, v in info.items() if k != "img"
            },
            "_img": None if info is None else info.get("img"),
        }
    return out


# ---------------------------------------------------------------------------
# 图标静态检查
# ---------------------------------------------------------------------------
def load_ico_frames() -> dict[int, dict]:
    ico = Image.open(ICON_PATH)
    sizes = sorted(ico.ico.sizes())
    frames: dict[int, dict] = {}
    for (w, h) in sizes:
        img = ico.ico.getimage((w, h)).convert("RGBA")
        frames[w] = {
            "size": [w, h], "bytes": len(img.tobytes()), "sha256": rgba_sha256(img), "img": img,
            "opaque_pixels": sum(1 for a in img.getchannel("A").getdata() if a >= 245),
        }
    return frames


def check_artist_ico(frames: dict[int, dict]) -> dict:
    sizes = sorted(frames)
    if tuple(sizes) != ICON_SIZES:
        raise TestFailure("artist.ico 帧尺寸异常：%r（期望 %r）" % (sizes, list(ICON_SIZES)))
    for s in sizes:
        if frames[s]["size"] != [s, s]:
            raise TestFailure("artist.ico 帧 %r 不是正方形：%r" % (s, frames[s]["size"]))
        if frames[s]["opaque_pixels"] <= 0:
            raise TestFailure("artist.ico 帧 %d 没有不透明像素" % s)
    return {
        "path": str(ICON_PATH), "bytes": ICON_PATH.stat().st_size,
        "file_sha256": file_sha256(ICON_PATH),
        "sizes": sizes,
        "frames": {
            str(s): {"bytes": frames[s]["bytes"], "sha256": frames[s]["sha256"],
                     "opaque_pixels": frames[s]["opaque_pixels"]} for s in sizes
        },
    }


def check_exe_icons(frames: dict[int, dict], save_images: bool) -> dict:
    """用 PrivateExtractIconsW 从 exe 逐尺寸取图标，和 artist.ico 对应帧逐像素比较。"""
    exe = str(EXE_PATH.resolve())
    if not EXE_PATH.is_file():
        raise TestFailure("缺少启动器：%s" % EXE_PATH)
    extracted: dict[str, dict] = {}
    for size in ICON_SIZES:
        hicon = wintypes.HICON()
        icon_id = wintypes.UINT()
        rc = user32.PrivateExtractIconsW(
            exe, 0, size, size, ctypes.byref(hicon), ctypes.byref(icon_id), 1, 0
        )
        if not rc or not hicon.value:
            raise TestFailure("从 exe 提取 %dpx 图标失败（rc=%s, err=%d）" % (
                size, rc, ctypes.get_last_error()))
        try:
            info = hicon_info(hicon.value)
            if not info or "img" not in info:
                raise TestFailure("exe 的 %dpx 图标无法解码：%r" % (size, info))
            img = info["img"]
            equal = img.tobytes() == frames[size]["img"].tobytes()
            png_name = "exe_icon_%d.png" % size
            if save_images:
                img.save(SHOT_DIR / png_name)
            extracted[str(size)] = {
                "w": info["w"], "h": info["h"], "bpp": info["bpp"],
                "sha256": info["sha256"], "expected_sha256": frames[size]["sha256"],
                "exact_match_artist_frame": equal, "png": png_name if save_images else None,
            }
            if not equal:
                raise TestFailure(
                    "exe 内嵌 %dpx 图标与 artist.ico 的 %dpx 帧不一致（%s != %s）" % (
                        size, size, info["sha256"], frames[size]["sha256"]))
        finally:
            user32.DestroyIcon(hicon)
    return {
        "path": str(EXE_PATH), "bytes": EXE_PATH.stat().st_size,
        "sha256": file_sha256(EXE_PATH),
        "extracted_icons": extracted,
    }


# ---------------------------------------------------------------------------
# 任务栏截图 + artist 图标模板匹配
# ---------------------------------------------------------------------------
def _taskbar_template(frames: dict[int, dict]):
    """把 artist.ico 的 256px 帧缩到任务栏实际绘制的 24x24，返回 RGB 与不透明掩码。"""
    import numpy as np

    t = frames[256]["img"].resize((TASKBAR_ICON_SIZE, TASKBAR_ICON_SIZE), Image.LANCZOS)
    arr = np.asarray(t, dtype=np.float32)
    mask = arr[:, :, 3] >= 245
    return arr[:, :, :3], mask


def taskbar_match(img: Image.Image, template, threshold: float = TASKBAR_MAX_MAE) -> dict:
    """在主屏底部任务栏区域搜索 artist.ico 图标；返回最佳 MAE、位置与是否命中。

    MAE = 在图标完全不透明的像素上，截图 RGB 与模板 RGB 的平均绝对误差。
    实测 artist 图标 ~11（缩放/抗锯齿差异），任务栏上的 Python 等其它图标 ~68。
    """
    import numpy as np

    arr = np.asarray(img.convert("RGB"), dtype=np.float32)
    H, W, _ = arr.shape
    tr_rgb, mask = template
    tr_masked = tr_rgb[mask]
    size = TASKBAR_ICON_SIZE
    # 任务栏高度 40/44/48/56/60px 时，图标顶边分别是 H-32/H-34/H-36/H-40/H-42；
    # 从最常见的 100% 缩放（40px 任务栏 → H-32）开始，命中即提前返回。
    rows = []
    for dy in (32, 33, 31, 34, 30, 36, 38, 40, 42, 44, 28, 26):
        y = H - dy
        if y >= 0 and y + size <= H and y not in rows:
            rows.append(y)
    best_mae = None
    best_pos = None
    for y in rows:
        for x in range(0, W - size + 1):
            patch = arr[y:y + size, x:x + size, :]
            mae = float(np.abs(patch[mask] - tr_masked).mean())
            if best_mae is None or mae < best_mae:
                best_mae, best_pos = mae, [int(x), int(y)]
        if best_mae is not None and best_mae <= threshold:
            break  # 命中后不再扫描其余可能行
    found = best_mae is not None and best_mae <= threshold
    return {
        "found": found, "best_mae": None if best_mae is None else round(best_mae, 3),
        "best_position": best_pos, "template_size": size, "max_mae": threshold,
        "screen_size": [int(W), int(H)], "rows_scanned": len(rows),
    }


def save_taskbar_artifacts(img: Image.Image, match: dict, stem: str) -> dict:
    full = SHOT_DIR / (stem + ".png")
    img.save(full)
    out = {"full": full.name, "zoom": None, "crop_box": None}
    if match.get("best_position"):
        x, y = match["best_position"]
        W, H = img.size
        box = (max(0, x - 44), max(0, H - 58), min(W, x + TASKBAR_ICON_SIZE + 48), H)
        crop = img.crop(box)
        zoom = crop.resize((crop.width * 4, crop.height * 4), Image.LANCZOS)
        zoom_name = stem + "_zoom.png"
        zoom.save(SHOT_DIR / zoom_name)
        out["zoom"] = zoom_name
        out["crop_box"] = list(box)
    return out


# ---------------------------------------------------------------------------
# 进程/端口/日志辅助
# ---------------------------------------------------------------------------
def port_in_use(port: int) -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.35)
    try:
        return s.connect_ex(("127.0.0.1", port)) == 0
    finally:
        s.close()


def wait_port_free(port: int, timeout: float = 5.0) -> bool:
    """进程结束后监听套接字可能还要一小会儿才释放；轮询确认端口真正空闲。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not port_in_use(port):
            return True
        time.sleep(0.15)
    return not port_in_use(port)


def choose_port(preferred: int, used: set[int]) -> int:
    for port in [preferred] + list(range(preferred + 1, preferred + 16)):
        if port == REAL_PORT or port in used:
            continue
        if not port_in_use(port):
            used.add(port)
            return port
    raise TestFailure("在 %d 附近找不到空闲测试端口" % preferred)


def health(port: int, timeout: float = 1.5) -> dict | None:
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/api/health" % port, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if data.get("ok"):
            return data
    except Exception:
        pass
    return None


def read_new_text(path: Path, offset: int) -> str:
    try:
        with path.open("rb") as fh:
            fh.seek(offset)
            return fh.read().decode("utf-8", "replace")
    except OSError:
        return ""


def file_size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def server_python() -> str:
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        plain = exe.with_name("python.exe")
        if plain.exists():
            return str(plain)
    return str(exe)


def terminate_own_server(port: int, known_pid: int | None, evidence: dict) -> None:
    """只结束监听本项目测试端口、命令行确为 server.py --port <port> 的后台进程。"""
    info = health(port)
    pid = int(info.get("pid")) if info and info.get("pid") else known_pid
    if not pid:
        return
    if not process_alive(pid):
        return
    cmd = process_cmdline(pid)
    ok_cmd = ("server.py" in cmd and "--port" in cmd and str(port) in cmd)
    if not ok_cmd:
        evidence.setdefault("cleanup_warnings", []).append(
            "端口 %d 的后台 PID %d 命令行不匹配，未结束：%r" % (port, pid, cmd[:200]))
        return
    force_kill_pid(pid)
    deadline = time.time() + 5
    while time.time() < deadline and process_alive(pid):
        time.sleep(0.15)
    evidence.setdefault("cleanup", []).append({
        "port": port, "pid": pid, "killed": not process_alive(pid),
        "cmdline_matched": True,
    })


def close_window_and_wait(hwnd: int | None, pid: int, timeout: float = 12.0) -> dict:
    """先发 WM_CLOSE 让窗口正常退出；超时才结束自己的进程。返回关闭结果。"""
    result = {"wm_close_sent": False, "exited_gracefully": False, "forced_kill": False}
    if hwnd:
        result["wm_close_sent"] = bool(user32.PostMessageW(hwnd, WM_CLOSE, 0, 0))
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not process_alive(pid):
            result["exited_gracefully"] = True
            return result
        time.sleep(0.2)
    if process_alive(pid):
        result["forced_kill"] = bool(force_kill_pid(pid))
        deadline = time.time() + 4
        while time.time() < deadline and process_alive(pid):
            time.sleep(0.15)
    result["exited_gracefully"] = not process_alive(pid)
    return result


def bring_to_front(hwnd: int) -> None:
    try:
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        user32.SetForegroundWindow(hwnd)
        user32.BringWindowToTop(hwnd)
    except Exception:
        pass


def capture_and_match(template, stem: str, attempts: int = 3) -> tuple[dict, dict, Image.Image]:
    """截主屏、找任务栏 artist 图标；未命中时等待重试（窗口激活/绘制需要一点时间）。"""
    last = None
    img = None
    for i in range(attempts):
        img = ImageGrab.grab()
        match = taskbar_match(img, template)
        last = match
        if match["found"]:
            break
        time.sleep(0.8)
    assert img is not None and last is not None
    files = save_taskbar_artifacts(img, last, stem)
    return last, files, img


# ---------------------------------------------------------------------------
# 单个窗口的动态验证
# ---------------------------------------------------------------------------
def verify_window_icons(hwnd: int, frame_map: dict[int, Image.Image], save_png: bool) -> dict:
    icons = get_window_icons(hwnd)
    summary: dict = {}
    for name in ("ICON_SMALL", "ICON_BIG", "ICON_SMALL2", "GCLP_HICON", "GCLP_HICONSM"):
        d = icons[name]
        inf = d.get("info")
        entry = {
            "handle": "0x%x" % d.get("handle", 0),
            "info": None if inf is None else {k: v for k, v in inf.items() if k not in ("img",)},
        }
        if d.get("_img") is not None:
            img = d["_img"]
            size = img.width
            entry["sha256"] = rgba_sha256(img)
            entry["w"] = img.width
            entry["h"] = img.height
            if save_png and name in ("ICON_SMALL", "ICON_BIG"):
                png_name = "window_icon_%d.png" % size
                img.save(SHOT_DIR / png_name)
                entry["png"] = png_name
            entry["matches_artist_frame"] = (
                size in frame_map and rgba_sha256(frame_map[size]) == entry["sha256"])
        summary[name] = entry
    for name, size in (("ICON_SMALL", 16), ("ICON_BIG", 32)):
        e = summary[name]
        if not e.get("sha256"):
            raise TestFailure("窗口 %s 未取到图标（WM_GETICON 返回空）" % name)
        if e.get("w") != size or e.get("h") != size:
            raise TestFailure("窗口 %s 尺寸异常：%sx%s（期望 %dx%d）" % (
                name, e.get("w"), e.get("h"), size, size))
        if not e.get("matches_artist_frame"):
            raise TestFailure("窗口 %s 与 artist.ico 的 %dpx 帧不一致（窗口=%s, 期望=%s）" % (
                name, size, e.get("sha256"), rgba_sha256(frame_map[size])))
    small2 = summary["ICON_SMALL2"]
    if small2.get("sha256") and not small2.get("matches_artist_frame"):
        raise TestFailure("窗口 ICON_SMALL2 与 artist.ico 帧不一致：%s" % small2.get("sha256"))
    return summary


def wait_for_window(pid: int, timeout: float) -> int:
    deadline = time.time() + timeout
    while time.time() < deadline:
        wins = find_app_windows(pid)
        if wins:
            return wins[0]["hwnd"]
        time.sleep(0.3)
    raise TestFailure("等待 pid=%d 的「%s」窗口超时（%.0fs）" % (pid, WINDOW_TITLE, timeout))


def wait_for_health(port: int, timeout: float = 15.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        info = health(port)
        if info:
            return info
        time.sleep(0.3)
    raise TestFailure("测试端口 %d 的后台服务未就绪" % port)


def write_temp_data(tmp: Path) -> Path:
    data = tmp / "data"
    (data / "images").mkdir(parents=True, exist_ok=True)
    # 与前面手工探针一致：隔离数据、关闭定时/Eagle 同步，避免影响真实库与外部服务。
    (data / "settings.json").write_text(json.dumps({
        "enabled": False, "sync_eagle": False, "sources": [], "safe_mode": False,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    return data


def test_env(tmp: Path) -> dict:
    data = write_temp_data(tmp)
    env = os.environ.copy()
    env.update({
        "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8",
        "ARTIST_ARCHIVE_DATA_DIR": str(data),
        "ARTIST_ARCHIVE_MEDIA_DIR": str(data / "images"),
        "ARTIST_ARCHIVE_TOOLS_DIR": str(ROOT / "tools"),
    })
    env.pop("ARTIST_COLLECTOR_LAUNCHER", None)
    return env


class Runner:
    def __init__(self, args):
        self.args = args
        self.tmp = Path(tempfile.mkdtemp(prefix="artist-icon-test-"))
        self.env = test_env(self.tmp)
        self.checks: list[dict] = []
        self.used_ports: set[int] = set()
        self.owned_server_pids: dict[int, int | None] = {}
        self.tracked_pids: set[int] = set()
        self.evidence: dict = {
            "started_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "root": str(ROOT), "python": sys.executable,
            "python_version": sys.version.split()[0],
            "window_title": WINDOW_TITLE, "expected_app_user_model_id": APP_USER_MODEL_ID,
            "temp_dir": str(self.tmp) if args.keep_temp else None,
        }

    def check(self, name: str, passed: bool, detail) -> None:
        self.checks.append({"name": name, "passed": bool(passed), "detail": detail})
        print("  [%s] %s%s" % ("PASS" if passed else "FAIL", name,
                               "" if detail is None else (" — " + str(detail))))
        if not passed:
            raise TestFailure("%s: %s" % (name, detail))

    # -- Phase 1: desktop.py ---------------------------------------------------
    def run_desktop_phase(self, template, frame_map: dict[int, Image.Image], baseline: dict | None) -> dict:
        result: dict = {}
        port = choose_port(8798, self.used_ports)
        result["port"] = port
        desktop_log_off = file_size(DESKTOP_LOG)
        py = sys.executable
        exe = Path(py)
        pythonw = exe.with_name("pythonw.exe")
        launcher = str(pythonw if pythonw.exists() else exe)
        cmd = [launcher, str(DESKTOP_PATH), "--port", str(port)]
        print("\n== desktop.py 独立窗口测试（端口 %d，pythonw=%s）==" % (port, pythonw.exists()))
        proc = subprocess.Popen(
            cmd, cwd=str(ROOT), env=self.env, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=CREATE_NO_WINDOW if not pythonw.exists() else 0,
        )
        result["pid"] = proc.pid
        result["launcher"] = launcher
        self.tracked_pids.add(proc.pid)
        hwnd = None
        try:
            hwnd = wait_for_window(proc.pid, timeout=40)
            result["hwnd"] = "0x%x" % hwnd
            info = wait_for_health(port, timeout=12)
            backend_pid = int(info.get("pid")) if info.get("pid") else None
            if backend_pid:
                self.owned_server_pids[port] = backend_pid
            result["backend_pid"] = backend_pid
            log = read_new_text(DESKTOP_LOG, desktop_log_off)
            result["desktop_log"] = log.strip().splitlines()
            self.check("desktop.py 声明 AppUserModelID（日志）",
                       ("app_user_model_id=%s" % APP_USER_MODEL_ID) in log,
                       "app_user_model_id=%s" % APP_USER_MODEL_ID)
            self.check("desktop.py 自动启动独立后台",
                       ("starting backend" in log) and ("--port %d" % port) in log and
                       ("backend ready pid=%s" % backend_pid) in log,
                       "port=%s backend_pid=%s" % (port, backend_pid))
            name = Path(process_image_name(proc.pid) or "").name.lower()
            result["process_image"] = name
            self.check("窗口进程仍由 Python 托管（所以需显式图标/AUMID）",
                       name in ("pythonw.exe", "python.exe"), name)
            wins = find_app_windows(proc.pid)
            self.check("窗口标题为「画师收集器」", len(wins) == 1 and wins[0]["hwnd"] == hwnd,
                       [(hex(w["hwnd"]), w["title"], w["cls"]) for w in wins])
            icons = verify_window_icons(hwnd, frame_map, save_png=True)
            result["window_icons"] = icons
            self.check("窗口 ICON_SMALL(16x16) 与 artist.ico 16px 帧像素一致",
                       icons["ICON_SMALL"].get("matches_artist_frame") is True,
                       icons["ICON_SMALL"].get("sha256"))
            self.check("窗口 ICON_BIG(32x32) 与 artist.ico 32px 帧像素一致",
                       icons["ICON_BIG"].get("matches_artist_frame") is True,
                       icons["ICON_BIG"].get("sha256"))
            if not self.args.skip_taskbar:
                ok = False
                last_match = None
                files = None
                for attempt in range(3):
                    bring_to_front(hwnd)
                    time.sleep(1.1 if attempt == 0 else 0.9)
                    last_match, files, _shot = capture_and_match(template, "taskbar_desktop", attempts=1)
                    if last_match["found"]:
                        ok = True
                        break
                result["taskbar"] = {"match": last_match, "files": files}
                self.check(
                    "任务栏截图中找到 artist.ico 图标（非 Python 图标）",
                    ok, "MAE=%s（阈值 %.0f） 位置=%s 截图=%s" % (
                        None if last_match is None else last_match["best_mae"], TASKBAR_MAX_MAE,
                        None if last_match is None else last_match["best_position"],
                        None if files is None else files.get("zoom")))
            # 关闭窗口：后台服务按设计保留
            closed = close_window_and_wait(hwnd, proc.pid)
            hwnd = None
            result["close"] = closed
            self.check("WM_CLOSE 后测试窗口进程正常退出", closed["exited_gracefully"] and not closed["forced_kill"], closed)
            self.tracked_pids.discard(proc.pid)
            time.sleep(0.6)
            # 复用验证：后台仍在，--backend-only 必须复用而不是重启
            reuse_log_off = file_size(DESKTOP_LOG)
            reuse = subprocess.run(
                [server_python(), str(DESKTOP_PATH), "--port", str(port), "--backend-only"],
                cwd=str(ROOT), env=self.env, stdin=subprocess.DEVNULL,
                capture_output=True, timeout=20, creationflags=CREATE_NO_WINDOW,
            )
            reuse_log = read_new_text(DESKTOP_LOG, reuse_log_off)
            after = health(port)
            result["reuse"] = {
                "returncode": reuse.returncode,
                "log": reuse_log.strip().splitlines(),
                "backend_pid_after": int(after.get("pid")) if after and after.get("pid") else None,
            }
            self.check("关闭窗口后后台服务保留（原有行为）",
                       bool(after) and int(after.get("pid")) == backend_pid,
                       "backend_pid=%s" % backend_pid)
            self.check("--backend-only 复用同一后台（不重启）",
                       reuse.returncode == 0 and ("reuse backend pid=%s port=%s" % (backend_pid, port)) in reuse_log
                       and int(after.get("pid")) == backend_pid,
                       result["reuse"]["log"][-3:] if result["reuse"]["log"] else "rc=%s" % reuse.returncode)
            # 清理本次自己拉起的后台
            terminate_own_server(port, backend_pid, self.evidence)
            result["cleanup"] = [x for x in self.evidence.get("cleanup", []) if x.get("port") == port]
            self.owned_server_pids.pop(port, None)
            released = wait_port_free(port)
            self.check("测试端口 %d 已释放（只结束自己启动的 PID）" % port,
                       released, "port_in_use=%s" % port_in_use(port))
        except Exception:
            # 只清理自己的窗口/进程/端口，然后继续向外抛
            if proc.poll() is None:
                self._emergency_close(hwnd, proc.pid)
            self.tracked_pids.discard(proc.pid)
            terminate_own_server(port, self.owned_server_pids.pop(port, None), self.evidence)
            raise
        return result

    def _emergency_close(self, hwnd, pid: int) -> None:
        try:
            close_window_and_wait(hwnd, pid, timeout=5.0)
        except Exception:
            pass

    # -- Phase 2: exe ----------------------------------------------------------
    def run_exe_phase(self, template, frame_map: dict[int, Image.Image]) -> dict:
        result: dict = {}
        port = choose_port(8799, self.used_ports)
        result["port"] = port
        desktop_log_off = file_size(DESKTOP_LOG)
        launcher_log_off = file_size(LAUNCHER_LOG)
        print("\n== 画师收集器.exe 启动测试（--port %d）==" % port)
        env = dict(self.env)
        # 注意：不能用 capture_output/PIPE 等待启动器——启动器拉起的 pythonw/后台会继承
        # 管道写端，launcher 退出后管道也不会 EOF，communicate() 会一直卡住（Windows 经典坑）。
        # 这里把输出重定向到文件，只等启动器进程本身退出，随后从日志拿 desktop.py 的 PID。
        launch_out = self.tmp / "exe_launch.stdout.log"
        launch_err = self.tmp / "exe_launch.stderr.log"
        with open(launch_out, "wb") as out_f, open(launch_err, "wb") as err_f:
            proc = subprocess.Popen(
                [str(EXE_PATH), "--port", str(port)], cwd=str(ROOT), env=env,
                stdin=subprocess.DEVNULL, stdout=out_f, stderr=err_f,
            )
            try:
                proc.wait(timeout=25)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
                result["launcher_returncode"] = proc.returncode
                self.check("exe 启动器在 25s 内退出", False, "timeout")
        result["launcher_returncode"] = proc.returncode
        result["launcher_stdout_tail"] = launch_out.read_text(encoding="utf-8", errors="replace")[-1500:]
        result["launcher_stderr_tail"] = launch_err.read_text(encoding="utf-8", errors="replace")[-1500:]
        ltxt = read_new_text(LAUNCHER_LOG, launcher_log_off)
        result["launcher_log"] = ltxt.strip().splitlines()
        m = re.search(r"started desktop\.py pid=(\d+)", ltxt)
        # 先登记启动器可能已经拉起的 PID，即使后面的断言失败也能在 cleanup 里只关自己的进程
        early_pid = int(m.group(1)) if m else None
        if early_pid:
            result["pid"] = early_pid
            self.tracked_pids.add(early_pid)
        self.check("exe 启动器以退出码 0 立即返回（原有行为）", proc.returncode == 0, "rc=%d" % proc.returncode)
        self.check("启动器日志记录已拉起 desktop.py", bool(m), m.group(0) if m else ltxt[-200:])
        pid = int(m.group(1))
        result["pid"] = pid
        self.tracked_pids.add(pid)
        hwnd = None
        try:
            self.check("exe 派生的 desktop.py 进程在运行", process_alive(pid), "pid=%d" % pid)
            cmdline = process_cmdline(pid)
            result["process_cmdline"] = cmdline
            self.check("exe 传入独立端口（未触碰真实 8788）",
                       "desktop.py" in cmdline and ("--port %d" % port) in cmdline, cmdline[:260])
            name = Path(process_image_name(pid) or "").name.lower()
            result["process_image"] = name
            self.check("exe 启动的窗口进程为 pythonw.exe（沿用原启动链）",
                       name == "pythonw.exe", name or "(none)")
            self.check("启动器日志确认使用 pythonw 引擎", "(pythonw)" in ltxt and "windowed=true" in ltxt,
                       next((ln for ln in ltxt.splitlines() if "engine=" in ln), "")[:200])
            hwnd = wait_for_window(pid, timeout=35)
            result["hwnd"] = "0x%x" % hwnd
            info = wait_for_health(port, timeout=15)
            backend_pid = int(info.get("pid")) if info.get("pid") else None
            if backend_pid:
                self.owned_server_pids[port] = backend_pid
            result["backend_pid"] = backend_pid
            dlog = read_new_text(DESKTOP_LOG, desktop_log_off)
            result["desktop_log"] = dlog.strip().splitlines()
            self.check("exe 启动后自动拉起独立后台",
                       ("starting backend" in dlog) and ("--port %d" % port) in dlog and
                       ("backend ready pid=%s" % backend_pid) in dlog,
                       "port=%s backend_pid=%s" % (port, backend_pid))
            self.check("exe 启动的窗口同样声明 AppUserModelID",
                       ("app_user_model_id=%s" % APP_USER_MODEL_ID) in dlog,
                       "app_user_model_id=%s" % APP_USER_MODEL_ID)
            wins = find_app_windows(pid)
            self.check("exe 打开的窗口标题为「画师收集器」",
                       len(wins) == 1 and wins[0]["hwnd"] == hwnd,
                       [(hex(w["hwnd"]), w["title"], w["cls"]) for w in wins])
            icons = verify_window_icons(hwnd, frame_map, save_png=False)
            result["window_icons"] = icons
            self.check("exe 启动的窗口 ICON_SMALL 与 artist.ico 16px 帧一致",
                       icons["ICON_SMALL"].get("matches_artist_frame") is True,
                       icons["ICON_SMALL"].get("sha256"))
            self.check("exe 启动的窗口 ICON_BIG 与 artist.ico 32px 帧一致",
                       icons["ICON_BIG"].get("matches_artist_frame") is True,
                       icons["ICON_BIG"].get("sha256"))
            if not self.args.skip_taskbar:
                ok = False
                last_match = None
                files = None
                for attempt in range(3):
                    bring_to_front(hwnd)
                    time.sleep(1.1 if attempt == 0 else 0.9)
                    last_match, files, _shot = capture_and_match(template, "taskbar_exe", attempts=1)
                    if last_match["found"]:
                        ok = True
                        break
                result["taskbar"] = {"match": last_match, "files": files}
                self.check(
                    "从 exe 启动后任务栏截图同样是 artist.ico 图标",
                    ok, "MAE=%s（阈值 %.0f） 位置=%s 截图=%s" % (
                        None if last_match is None else last_match["best_mae"], TASKBAR_MAX_MAE,
                        None if last_match is None else last_match["best_position"],
                        None if files is None else files.get("zoom")))
            closed = close_window_and_wait(hwnd, pid)
            hwnd = None
            result["close"] = closed
            self.check("exe 启动的窗口 WM_CLOSE 后正常退出", closed["exited_gracefully"] and not closed["forced_kill"], closed)
            self.tracked_pids.discard(pid)
            terminate_own_server(port, backend_pid, self.evidence)
            result["cleanup"] = [x for x in self.evidence.get("cleanup", []) if x.get("port") == port]
            self.owned_server_pids.pop(port, None)
            released = wait_port_free(port)
            self.check("测试端口 %d 已释放（只结束自己启动的 PID）" % port,
                       released, "port_in_use=%s" % port_in_use(port))
        except Exception:
            if process_alive(pid):
                self._emergency_close(hwnd, pid)
            self.tracked_pids.discard(pid)
            terminate_own_server(port, self.owned_server_pids.pop(port, None), self.evidence)
            raise
        return result

    # -- Phase 0: exe --check / real backend guard -----------------------------
    def check_real_backend_snapshot(self, phase: str) -> dict:
        info = health(REAL_PORT, timeout=2.5)
        return {"phase": phase, "healthy": bool(info),
                "pid": int(info.get("pid")) if info and info.get("pid") else None}

    def run_exe_check_smoke(self, real_before: dict) -> dict:
        print("\n== 画师收集器.exe --check 冒烟（不启动进程）==")
        r = subprocess.run([str(EXE_PATH), "--check"], cwd=str(ROOT), capture_output=True, timeout=25)
        text = r.stdout.decode("utf-8", "replace")
        result = {
            "returncode": r.returncode,
            "report": [ln for ln in text.replace("\r\n", "\n").splitlines() if ln.strip()][:20],
            "real_backend_healthy_before": real_before["healthy"],
        }
        expected_ok = (r.returncode == 0) if real_before["healthy"] else (r.returncode == 3)
        self.check("既有 --check 行为保持（真实后台健康时为 0，不健康时为 3）", expected_ok,
                   "rc=%d（真实 8788 健康=%s）" % (r.returncode, real_before["healthy"]))
        return result

    def cleanup(self) -> dict:
        info: dict = {}
        # 极端异常情况下仍残留的自己的窗口/进程
        for pid in list(self.tracked_pids):
            if process_alive(pid):
                wins = find_app_windows(pid)
                self._emergency_close(wins[0]["hwnd"] if wins else None, pid)
        # 自己启动的后台
        for port, pid in list(self.owned_server_pids.items()):
            terminate_own_server(port, pid, self.evidence)
            self.owned_server_pids.pop(port, None)
        if not self.args.skip_exe:
            pass
        if not self.args.keep_temp:
            shutil.rmtree(self.tmp, ignore_errors=True)
            info["temp_removed"] = not self.tmp.exists()
        else:
            info["temp_kept"] = str(self.tmp)
        info["remaining_test_pids"] = [pid for pid in self.tracked_pids if process_alive(pid)]
        info["cleanup_log"] = self.evidence.get("cleanup", [])
        return info


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="画师收集器图标/任务栏回归测试（只用独立测试端口）")
    parser.add_argument("--skip-taskbar", action="store_true", help="不截屏/不验证任务栏图标（无头会话）")
    parser.add_argument("--skip-exe", action="store_true", help="跳过 画师收集器.exe 启动测试与 --check 冒烟")
    parser.add_argument("--keep-temp", action="store_true", help="保留隔离的临时数据目录（排查用）")
    args = parser.parse_args(argv)

    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    # 清掉上次测试的同名产物，避免旧截图伪装成新证据
    for old in list(SHOT_DIR.glob("taskbar_*.png")) + list(SHOT_DIR.glob("window_icon_*.png")) + \
            list(SHOT_DIR.glob("exe_icon_*.png")) + [SHOT_DIR / "icon_evidence.json"]:
        try:
            old.unlink()
        except OSError:
            pass

    runner = Runner(args)
    evidence = runner.evidence
    exit_code = 0
    try:
        real_before = runner.check_real_backend_snapshot("before")
        evidence["real_backend_before"] = real_before
        if 8788 in [p for p in runner.used_ports]:
            raise TestFailure("internal: 真实端口被加入测试端口")

        print("== 1) artist.ico 静态检查 ==")
        frames = load_ico_frames()
        evidence["artist_ico"] = check_artist_ico(frames)
        for s in ICON_SIZES:
            print("  [OK] %3dpx  RGBA %5d bytes  sha256=%s" % (
                s, frames[s]["bytes"], frames[s]["sha256"]))
        frame_map = {s: frames[s]["img"] for s in frames}
        template = _taskbar_template(frames) if not args.skip_taskbar else None

        if not args.skip_exe:
            print("\n== 2) 画师收集器.exe 内嵌图标资源检查 ==")
            evidence["exe"] = check_exe_icons(frames, save_images=True)
            for s in ICON_SIZES:
                e = evidence["exe"]["extracted_icons"][str(s)]
                print("  [OK] exe -> %3dpx HICON sha256=%s 与 artist.ico %dpx 帧完全一致" % (
                    s, e["sha256"], s))
            evidence["exe_check_smoke"] = runner.run_exe_check_smoke(real_before)

        baseline = None
        if not args.skip_taskbar:
            print("\n== 任务栏基线截图 ==")
            baseline_img = ImageGrab.grab()
            baseline = taskbar_match(baseline_img, template)
            baseline_files = save_taskbar_artifacts(baseline_img, baseline, "taskbar_before")
            evidence["taskbar_before"] = {
                "match": baseline, "files": baseline_files,
                "artist_already_present_before_test": baseline["found"],
            }
            print("  [info] 启动前任务栏 artist 图标匹配：found=%s MAE=%s" % (
                baseline["found"], baseline["best_mae"]))

        evidence["desktop_test"] = runner.run_desktop_phase(template, frame_map, baseline)
        if not args.skip_exe:
            evidence["exe_test"] = runner.run_exe_phase(template, frame_map)

        real_after = runner.check_real_backend_snapshot("after")
        evidence["real_backend_after"] = real_after
        runner.check(
            "真实 8788 后台未受影响（只测试独立端口）",
            real_after["healthy"] == real_before["healthy"] and real_after["pid"] == real_before["pid"],
            "before=%s after=%s" % (real_before, real_after))
        runner.check("未占用真实端口 8788 作为测试", REAL_PORT not in runner.used_ports,
                     "used_ports=%s" % sorted(runner.used_ports))
    except TestFailure as exc:
        exit_code = 1
        print("\n[FAIL] %s" % exc)
        evidence["error"] = str(exc)
    except Exception as exc:  # 未预期异常也留下证据
        exit_code = 1
        import traceback
        traceback.print_exc()
        evidence["error"] = "unexpected: %r" % (exc,)
    finally:
        evidence["cleanup"] = runner.cleanup()
        evidence["checks"] = runner.checks
        evidence["ok"] = exit_code == 0
        evidence["finished_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
        evidence_path = SHOT_DIR / "icon_evidence.json"
        try:
            evidence_path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as exc:
            print("[WARN] 写入证据 JSON 失败：%r" % (exc,))
        print("\n证据 JSON：%s" % evidence_path)
        print("退出码：%d（%s）" % (exit_code, "PASS" if exit_code == 0 else "FAIL"))
    return exit_code


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    raise SystemExit(main())
