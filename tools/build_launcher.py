#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""画师收集器 · Windows 启动器构建脚本（可重复执行）。

把 launcher/Launcher.cs 用系统自带的 .NET Framework 4.x csc.exe 编译为
真正的 WinExe（PE 子系统 = Windows GUI，无控制台黑窗）：

    python tools/build_launcher.py                 # 编译 + 资源/PE/版本校验 + --check 冒烟
    python tools/build_launcher.py --verify-only   # 不编译，只校验现有的 画师收集器.exe
    python tools/build_launcher.py --skip-smoke    # 跳过编译后的 --check 冒烟

依赖：仅 Windows 自带的 Python（构建脚本本身）与 .NET Framework 4.x 的 csc.exe；
      图标优先复用项目已有 app/assets/artist.ico，缺失时才用 Pillow 生成回退图标。
不需要管理员权限，不联网，不改动 data/ 下的真实数据。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "launcher" / "Launcher.cs"
MANIFEST = ROOT / "launcher" / "app.manifest"
OUT_EXE = ROOT / "画师收集器.exe"
BUILD_DIR = ROOT / "launcher" / "_build"
EXISTING_ICONS = [
    ROOT / "app" / "assets" / "artist.ico",
    ROOT / "extension" / "icons" / "icon.ico",
]
FALLBACK_ICON = ROOT / "launcher" / "generated.ico"

EXPECTED_VERSION = "1.0.0.0"
EXPECTED_DESC = "画师收集器"

MACHINE_NAMES = {
    0x014C: "I386 (x86 / AnyCPU-IL)",
    0x8664: "AMD64 (x64)",
    0xAA64: "ARM64",
    0x01C0: "ARM",
    0x01C4: "ARMNT",
}
SUBSYSTEM_NAMES = {1: "NATIVE", 2: "WINDOWS_GUI", 3: "WINDOWS_CUI", 9: "WINDOWS_CE_GUI", 10: "EFI_APPLICATION"}
RESOURCE_NAMES = {3: "RT_ICON", 14: "RT_GROUP_ICON", 16: "RT_VERSION", 24: "RT_MANIFEST"}


class BuildError(RuntimeError):
    pass


def log(msg: str = "") -> None:
    print(msg, flush=True)


def decode_output(raw: bytes) -> str:
    if not raw:
        return ""
    for enc in ("utf-8", "gbk", "mbcs"):
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace")


# ---------------------------------------------------------------------------
# 图标：优先项目已有 .ico；缺失或损坏时才用 Pillow 生成多尺寸回退图标
# ---------------------------------------------------------------------------


def validate_ico(path: Path) -> list[tuple[int, int]]:
    """校验 ICO 头并返回各尺寸 (width, height)；无效则抛 BuildError。"""
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise BuildError(f"无法读取图标 {path}: {exc}")
    if len(data) < 6 or data[:4] != b"\x00\x00\x01\x00":
        raise BuildError(f"不是有效的 .ico 文件（ICO 头缺失）: {path}")
    count = struct.unpack_from("<H", data, 4)[0]
    if count < 1 or len(data) < 6 + count * 16:
        raise BuildError(f".ico 目录项损坏: {path}")
    sizes = []
    for i in range(count):
        w = data[6 + i * 16] or 256
        h = data[7 + i * 16] or 256
        sizes.append((w, h))
    return sizes


def generate_fallback_icon(path: Path) -> None:
    """Pillow 生成简洁蓝灰画板/图片图标（256/128/64/48/32/16 多尺寸 .ico）。"""
    try:
        from PIL import Image, ImageDraw
    except Exception as exc:  # pragma: no cover - 仅当项目图标缺失且无 Pillow 时
        raise BuildError(f"未找到项目 .ico，且 Pillow 不可用，无法生成回退图标: {exc}")
    size = 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    # 蓝灰圆角底板 + 米白画纸
    draw.rounded_rectangle((8, 8, 247, 247), radius=52, fill=(86, 112, 140, 255))
    draw.rounded_rectangle((22, 22, 233, 233), radius=40, fill=(244, 241, 234, 255))
    # 深蓝灰画框 + 米白山形 + 暖橙太阳
    draw.rounded_rectangle((54, 62, 202, 194), radius=18, fill=(47, 69, 94, 255))
    draw.polygon([(64, 182), (106, 120), (138, 160), (162, 134), (194, 182)], fill=(244, 241, 234, 255))
    draw.ellipse((148, 80, 180, 112), fill=(224, 122, 76, 255))
    try:
        img.save(str(path), format="ICO", sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
    except Exception as exc:
        raise BuildError(f"写入回退图标失败 {path}: {exc}")


def pick_icon() -> tuple[Path, str]:
    """返回 (图标路径, 说明)。优先复用项目已有 .ico，缺失/损坏时生成 launcher/generated.ico。"""
    for candidate in EXISTING_ICONS:
        if candidate.is_file():
            try:
                sizes = validate_ico(candidate)
            except BuildError as exc:
                log(f"[warn] 已有图标不可用，尝试下一个: {exc}")
                continue
            size_text = ",".join(str(w) for w, _h in sizes)
            try:
                shown = candidate.relative_to(ROOT)
            except ValueError:
                shown = candidate
            return candidate, f"复用项目已有图标 {shown}（{candidate.stat().st_size} bytes；尺寸 {size_text}）"
    generate_fallback_icon(FALLBACK_ICON)
    sizes = validate_ico(FALLBACK_ICON)
    return FALLBACK_ICON, "项目无可用 .ico，已用 Pillow 生成 launcher/generated.ico（尺寸 " + ",".join(str(w) for w, _h in sizes) + "）"


# ---------------------------------------------------------------------------
# PE / 资源校验（纯 Python 解析，不依赖 pefile）
# ---------------------------------------------------------------------------


def _rva_to_offset(rva: int, sections: list[dict]) -> int | None:
    for sec in sections:
        span = max(sec["vsize"], sec["rawsize"])
        if sec["vaddr"] <= rva < sec["vaddr"] + span:
            off = sec["rawptr"] + (rva - sec["vaddr"])
            if 0 <= off < sec["end"]:
                return off
    return None


def parse_pe(path: Path) -> dict:
    data = path.read_bytes()
    info: dict = {"path": str(path), "file_size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    problems: list[str] = []
    info["problems"] = problems
    if len(data) < 0x100:
        raise BuildError(f"文件过小（{len(data)} bytes），不是有效的 PE: {path}")
    if data[:2] != b"MZ":
        raise BuildError(f"缺少 MZ 头（可能是脚本/改扩展名）: {path}; 开头字节={data[:4]!r}")
    pe_off = struct.unpack_from("<I", data, 0x3C)[0]
    if pe_off + 24 > len(data) or data[pe_off:pe_off + 4] != b"PE\x00\x00":
        raise BuildError(f"缺少 PE\\0\\0 签名（e_lfanew=0x{pe_off:x}）: {path}")
    info["mz"] = True
    info["pe_signature"] = True
    info["pe_offset"] = pe_off

    (machine, num_sections, timestamp, _sym_ptr, _sym_count, opt_size, characteristics) = struct.unpack_from(
        "<HHIIIHH", data, pe_off + 4
    )
    opt = pe_off + 24
    if opt + opt_size > len(data) or opt_size < 96:
        raise BuildError("可选头（Optional Header）越界或过短")
    magic = struct.unpack_from("<H", data, opt)[0]
    pe32plus = magic == 0x020B
    if magic not in (0x010B, 0x020B):
        raise BuildError(f"未知 Optional Header Magic: 0x{magic:04x}")
    pe_type = "PE32+" if pe32plus else "PE32"
    entry_rva = struct.unpack_from("<I", data, opt + 16)[0]
    subsystem = struct.unpack_from("<H", data, opt + 68)[0]
    dll_chars = struct.unpack_from("<H", data, opt + 70)[0]
    num_rva = struct.unpack_from("<I", data, opt + (108 if pe32plus else 92))[0]
    dd_off = opt + (112 if pe32plus else 96)
    info.update(
        machine=machine,
        machine_name=MACHINE_NAMES.get(machine, f"UNKNOWN(0x{machine:04x})"),
        pe_type=pe_type,
        optional_magic=magic,
        timestamp=timestamp,
        characteristics=characteristics,
        subsystem=subsystem,
        subsystem_name=SUBSYSTEM_NAMES.get(subsystem, f"UNKNOWN({subsystem})"),
        entry_rva=entry_rva,
        dll_characteristics=dll_chars,
        section_count=num_sections,
        num_rva=num_rva,
    )

    is_exe_image = bool(characteristics & 0x0002)
    is_dll = bool(characteristics & 0x2000)
    if not is_exe_image:
        problems.append("COFF Characteristics 未设置 IMAGE_FILE_EXECUTABLE_IMAGE")
    if is_dll:
        problems.append("COFF Characteristics 设置了 IMAGE_FILE_DLL（应为独立 exe）")
    if subsystem != 2:
        problems.append(f"PE Subsystem={subsystem} ({SUBSYSTEM_NAMES.get(subsystem, '?')})，应为 2 (WINDOWS_GUI 无黑窗)；3 表示控制台程序")
    if entry_rva == 0:
        problems.append("AddressOfEntryPoint 为 0")
    if machine not in MACHINE_NAMES:
        problems.append(f"未知 COFF Machine 0x{machine:04x}")

    sections: list[dict] = []
    sec_off = opt + opt_size
    for i in range(num_sections):
        s = sec_off + i * 40
        if s + 40 > len(data):
            problems.append("节表越界")
            break
        name = data[s:s + 8].rstrip(b"\x00").decode("ascii", errors="replace")
        vsize, vaddr, rawsize, rawptr = struct.unpack_from("<IIII", data, s + 8)
        sections.append({"name": name, "vsize": vsize, "vaddr": vaddr, "rawsize": rawsize, "rawptr": rawptr, "end": len(data)})
    info["sections"] = [s["name"] for s in sections]

    # .NET/CLI 头（DataDirectory[14]）：真正托管 PE 应有非零 RVA/Size
    cli = {"rva": 0, "size": 0}
    if num_rva > 14 and dd_off + 15 * 8 <= len(data):
        cli["rva"], cli["size"] = struct.unpack_from("<II", data, dd_off + 14 * 8)
    info["cli"] = cli
    if cli["rva"] == 0 or cli["size"] == 0:
        problems.append("CLI (COR20) DataDirectory[14] 为空：不是 .NET 托管程序")

    # 资源目录（DataDirectory[2]）：列出各类型资源数量，用于确认图标/版本/清单已嵌入
    res_types: dict[int, int] = {}
    res_rva, res_size = (0, 0)
    if num_rva > 2 and dd_off + 3 * 8 <= len(data):
        res_rva, res_size = struct.unpack_from("<II", data, dd_off + 2 * 8)
    res_off = _rva_to_offset(res_rva, sections) if res_rva else None
    info["resource_dir_rva"] = res_rva

    def dir_entries(dir_off: int) -> list[tuple[int, int]]:
        num_named, num_id = struct.unpack_from("<HH", data, dir_off + 12)
        out = []
        for i in range(num_named + num_id):
            e = dir_off + 16 + i * 8
            if e + 8 > len(data):
                break
            name_field, off_field = struct.unpack_from("<II", data, e)
            if name_field & 0x80000000:
                continue  # 命名的资源类型（本启动器不使用）
            out.append((name_field, off_field))
        return out

    def count_leaves(entry_off_field: int) -> int:
        if not (entry_off_field & 0x80000000):
            return 1
        sub = res_off + (entry_off_field & 0x7FFFFFFF)
        total = 0
        for _name, off2 in dir_entries(sub):
            if off2 & 0x80000000:
                sub2 = res_off + (off2 & 0x7FFFFFFF)
                total += len(dir_entries(sub2))
            else:
                total += 1
        return total

    if res_off is not None:
        for rtype, roff in dir_entries(res_off):
            try:
                res_types[rtype] = count_leaves(roff)
            except Exception:
                res_types[rtype] = 0
    info["resource_types"] = res_types
    info["resource_summary"] = ", ".join(
        f"{RESOURCE_NAMES.get(k, 'TYPE_' + str(k))}={v}" for k, v in sorted(res_types.items())
    ) or "(none)"

    if 3 not in res_types or res_types.get(3, 0) < 1:
        problems.append("未嵌入图标图像资源 RT_ICON(3)")
    if 14 not in res_types or res_types.get(14, 0) < 1:
        problems.append("未嵌入图标组资源 RT_GROUP_ICON(14)；csc 需要 /win32icon")
    if 16 not in res_types or res_types.get(16, 0) < 1:
        problems.append("未嵌入版本信息资源 RT_VERSION(16)")
    if 24 not in res_types or res_types.get(24, 0) < 1:
        problems.append("未嵌入应用程序清单 RT_MANIFEST(24)；csc 需要 /win32manifest")
    return info


def query_version_info(exe: Path) -> tuple[dict | None, str]:
    """用 PowerShell 读取编译进 exe 的 Win32 版本信息（FileDescription/ProductName/FileVersion...）。"""
    ps = (
        "$ErrorActionPreference='Stop';"
        "$v=(Get-Item -LiteralPath $env:LAUNCHER_EXE).VersionInfo;"
        "$o=[ordered]@{"
        "FileDescription=$v.FileDescription;ProductName=$v.ProductName;"
        "FileVersion=$v.FileVersion;ProductVersion=$v.ProductVersion;"
        "CompanyName=$v.CompanyName;OriginalFilename=$v.OriginalFilename;"
        "InternalName=$v.InternalName;Language=$v.Language"
        "};"
        "$o | ConvertTo-Json -Compress"
    )
    env = dict(os.environ)
    env["LAUNCHER_EXE"] = str(exe)
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", ps],
            capture_output=True, env=env, timeout=30,
        )
    except Exception as exc:
        return None, f"PowerShell 不可用或超时: {exc}"
    if proc.returncode != 0:
        return None, "PowerShell VersionInfo 查询失败: " + decode_output(proc.stderr or proc.stdout).strip()[:300]
    text = decode_output(proc.stdout).strip()
    try:
        data = json.loads(text)
    except Exception as exc:
        return None, f"无法解析 VersionInfo JSON ({exc}): {text[:200]}"
    return data, ""


def verify_exe(exe: Path, require_icon: bool = True) -> dict:
    """对 exe 做完整校验：PE 头/子系统/.NET CLI/资源/版本信息；不通过抛 BuildError。"""
    if not exe.is_file():
        raise BuildError(f"找不到可执行文件: {exe}")
    info = parse_pe(exe)
    if info["problems"]:
        raise BuildError("PE/资源校验失败:\n  - " + "\n  - ".join(info["problems"]))

    version, verr = query_version_info(exe)
    info["version"] = version
    info["version_error"] = verr
    if version:
        desc = (version.get("FileDescription") or "").strip()
        product = (version.get("ProductName") or "").strip()
        fver = (version.get("FileVersion") or "").strip()
        if EXPECTED_DESC not in desc and EXPECTED_DESC not in product:
            raise BuildError(f"版本信息异常：FileDescription={desc!r}, ProductName={product!r}（应包含 {EXPECTED_DESC}）")
        if not fver.startswith(EXPECTED_VERSION.rstrip(".0")):
            raise BuildError(f"版本信息异常：FileVersion={fver!r}（期望 {EXPECTED_VERSION}）")
    else:
        # PowerShell 不可用时不让构建失败于“验证工具缺失”，但明确警告并要求 --check 人工确认。
        log(f"[warn] 版本信息查询跳过: {verr}")
    return info


def print_pe_summary(info: dict, exe: Path) -> None:
    log(f"  文件      : {exe}")
    log(f"  大小      : {info['file_size']:,} bytes ({info['file_size'] / 1024:.1f} KiB)")
    log(f"  SHA256    : {info['sha256']}")
    log(f"  DOS/NT    : MZ [ok] | PE signature @ 0x{info['pe_offset']:x} [ok] | {info['pe_type']}")
    log(f"  Machine   : 0x{info['machine']:04x} {info['machine_name']}")
    log(f"  Subsystem : {info['subsystem']} ({info['subsystem_name']}){' [ok: 无控制台黑窗]' if info['subsystem'] == 2 else ' [BAD]'}")
    log(f"  COFF      : Characteristics=0x{info['characteristics']:04x} | sections={info['sections']}")
    log(f"  .NET CLI  : DataDirectory[14] rva=0x{info['cli']['rva']:x} size=0x{info['cli']['size']:x} [ok]")
    log(f"  资源      : {info['resource_summary']}")
    version = info.get("version")
    if version:
        log(f"  版本信息  : FileDescription={version.get('FileDescription')!r} ProductName={version.get('ProductName')!r}")
        log(f"              FileVersion={version.get('FileVersion')!r} ProductVersion={version.get('ProductVersion')!r} Company={version.get('CompanyName')!r}")


# ---------------------------------------------------------------------------
# csc 定位与编译
# ---------------------------------------------------------------------------


def find_csc(override: str | None = None) -> Path:
    candidates: list[Path] = []
    if override:
        candidates.append(Path(override))
    env_csc = os.environ.get("CSC_EXE")
    if env_csc:
        candidates.append(Path(env_csc))
    windir = Path(os.environ.get("WINDIR", r"C:\Windows"))
    fx = windir / "Microsoft.NET" / "Framework64" / "v4.0.30319" / "csc.exe"
    fx32 = windir / "Microsoft.NET" / "Framework" / "v4.0.30319" / "csc.exe"
    candidates.extend([fx, fx32])
    for c in candidates:
        if c.is_file():
            return c
    raise BuildError(
        "未找到 .NET Framework 4.x 的 csc.exe（已检查 Framework64 与 32 位 Framework 路径）。"
        "请在 Windows 功能中启用 .NET Framework 4.x，或通过环境变量 CSC_EXE / --csc 指定 csc.exe。"
    )


def compile_launcher(csc: Path, src: Path, icon: Path, manifest: Path, tmp_exe: Path) -> list[str]:
    for p, label in ((src, "C# 源码"), (icon, "图标"), (manifest, "清单")):
        if not p.is_file():
            raise BuildError(f"{label}不存在: {p}")
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    if tmp_exe.exists():
        try:
            tmp_exe.unlink()
        except OSError as exc:
            raise BuildError(f"无法清理旧构建产物 {tmp_exe}: {exc}")
    cmd = [
        str(csc),
        "/nologo", "/noconfig",
        "/target:winexe",          # Windows GUI 子系统：无控制台黑窗
        "/platform:anycpu",
        "/optimize+", "/debug-",
        "/utf8output", "/codepage:65001",
        "/r:System.dll",
        "/r:System.Core.dll",
        # 注意：不要在这里自行加双引号；subprocess 会按 Windows 规则给含空格的参数加引号，
        # csc 自己会剥掉外层引号（手工再加引号会被当作文件名的一部分 → CS2021）。
        "/win32icon:" + str(icon),
        "/win32manifest:" + str(manifest),
        "/out:" + str(tmp_exe),
        str(src),
    ]
    proc = subprocess.run(cmd, capture_output=True, cwd=str(ROOT))
    out = decode_output(proc.stdout).strip()
    err = decode_output(proc.stderr).strip()
    if proc.returncode != 0:
        detail = "\n".join(x for x in (out, err) if x)
        raise BuildError(f"csc 编译失败（exit {proc.returncode}）:\n{detail}")
    if out or err:
        log("  csc 输出: " + (out + "\n" + err).strip())
    if not tmp_exe.is_file() or tmp_exe.stat().st_size < 4096:
        raise BuildError(f"csc 返回 0 但未生成有效输出: {tmp_exe}")
    return cmd


def run_smoke(exe: Path) -> tuple[int | None, str]:
    """运行 exe --check（子进程方式，stdout 为管道 → 启动器输出 UTF-8）。"""
    env = dict(os.environ)
    env.pop("ARTIST_COLLECTOR_PYTHON", None)
    try:
        proc = subprocess.run([str(exe), "--check"], capture_output=True, timeout=25, cwd=str(ROOT), env=env)
    except subprocess.TimeoutExpired:
        return None, "--check 超时（>25s）"
    text = decode_output(proc.stdout)
    err = decode_output(proc.stderr).strip()
    if err:
        text += ("\n[stderr]\n" + err)
    return proc.returncode, text.rstrip()


def hhmmss() -> str:
    return time.strftime("%H:%M:%S")


def do_verify(exe: Path, run_check: bool) -> int:
    log(f"[{hhmmss()}] 校验 {exe.name} ...")
    info = verify_exe(exe)
    print_pe_summary(info, exe)

    # 额外确认嵌入的图标组中确实包含多尺寸图像（项目图标 6 个尺寸 → 通常 RT_ICON >= 6）
    icon_count = info["resource_types"].get(3, 0)
    log(f"  图标资源  : RT_ICON 图像数={icon_count}（RT_GROUP_ICON 组数={info['resource_types'].get(14, 0)}）")
    if icon_count < 1:
        raise BuildError("图标资源数量为 0")

    if run_check:
        log(f"[{hhmmss()}] 冒烟运行: 画师收集器.exe --check")
        rc, text = run_smoke(exe)
        if text:
            for line in text.splitlines():
                log("  | " + line)
        log(f"  --check 退出码: {rc}")
        if rc is None:
            raise BuildError("--check 冒烟失败（超时）")
        if rc == 0:
            log("  冒烟结果: OK（环境就绪、后端健康）")
        elif rc == 2:
            log("  冒烟结果: 启动器正常工作，但当前环境不完整（缺少 python 或 app\\desktop.py）→ exit 2")
        elif rc == 3:
            log("  冒烟结果: 启动器正常工作，但后端未运行/不健康（exit 3；编译产物不受影响）")
        else:
            raise BuildError(f"--check 意外退出码 {rc}（期望 0/2/3）；启动器可能崩溃或无输出")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="构建 / 校验 画师收集器.exe（.NET Framework WinExe 启动器）")
    parser.add_argument("--verify-only", action="store_true", help="不编译，只校验根目录现有 画师收集器.exe 并运行 --check")
    parser.add_argument("--skip-smoke", action="store_true", help="跳过编译/校验后的 --check 冒烟运行")
    parser.add_argument("--csc", default=None, help="指定 csc.exe 路径（默认自动查找系统 .NET Framework 4.x）")
    args = parser.parse_args(argv)

    log("== 画师收集器 · Windows 启动器构建 ==")
    log(f"root     : {ROOT}")
    try:
        if not args.verify_only:
            csc = find_csc(args.csc)
            log(f"csc      : {csc}")
            log(f"source   : {SRC}")
            log(f"manifest : {MANIFEST}")
            if not SRC.is_file():
                raise BuildError(f"C# 源码不存在: {SRC}")
            if not MANIFEST.is_file():
                raise BuildError(f"清单文件不存在: {MANIFEST}")
            icon, icon_note = pick_icon()
            log(f"icon     : {icon}  # {icon_note}")

            log("")
            log(f"[{hhmmss()}] 1/4 用系统 csc 编译 WinExe ...")
            tmp_exe = BUILD_DIR / "画师收集器.exe"
            compile_launcher(csc, SRC, icon, MANIFEST, tmp_exe)
            log(f"  csc 成功 → {tmp_exe} ({tmp_exe.stat().st_size:,} bytes)")

            log(f"[{hhmmss()}] 2/4 校验 PE 头 / 子系统 / .NET CLI / 嵌入资源 / 版本信息 ...")
            info = verify_exe(tmp_exe)
            print_pe_summary(info, tmp_exe)

            log(f"[{hhmmss()}] 3/4 原子替换输出到项目根: {OUT_EXE}")
            try:
                os.replace(str(tmp_exe), str(OUT_EXE))
            except PermissionError as exc:
                raise BuildError(
                    f"无法覆盖 {OUT_EXE}（可能正在运行，或被杀毒软件占用）: {exc}\n"
                    "请先关闭正在运行的画师收集器窗口/进程（不要关闭你不想动的东西），再重新运行本脚本。"
                )
            except OSError as exc:
                raise BuildError(f"替换输出失败: {exc}")
            log("  已写入: " + str(OUT_EXE))

            log(f"[{hhmmss()}] 4/4 对最终产物复核并冒烟 ...")
            final_info = verify_exe(OUT_EXE)
            log(f"  最终产物: {final_info['file_size']:,} bytes | SHA256 {final_info['sha256']}")
        else:
            if not OUT_EXE.is_file():
                raise BuildError(f"找不到现有产物: {OUT_EXE}（先运行 python tools/build_launcher.py 构建）")
            do_verify(OUT_EXE, run_check=not args.skip_smoke)
            log("")
            log("校验通过。")
            return 0

        log("")
        if not args.skip_smoke:
            do_verify(OUT_EXE, run_check=True)
        log("")
        log("构建完成 ✔  可重复执行本脚本重建；旧入口 画师收集器.vbs 保留作兼容。")
        log(f"产物: {OUT_EXE}")
        return 0
    except BuildError as exc:
        log("")
        log("构建/校验失败 ✘")
        log(str(exc))
        return 1
    finally:
        # 清理临时编译目录（保留目录本身也没问题，这里尽量清理未使用的临时文件）
        try:
            if BUILD_DIR.exists():
                for child in BUILD_DIR.iterdir():
                    if child.is_file() and child.name == "画师收集器.exe" and OUT_EXE.is_file():
                        try:
                            if hashlib.sha256(child.read_bytes()).hexdigest() == hashlib.sha256(OUT_EXE.read_bytes()).hexdigest():
                                child.unlink()
                        except OSError:
                            pass
                if not any(BUILD_DIR.iterdir()):
                    BUILD_DIR.rmdir()
        except OSError:
            pass


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.exit(main())
