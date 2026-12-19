# -*- coding: utf-8 -*-
"""DSH 自动分类 runner（画师收集器）。

通过本机 DSH CLI 的 headless 入口，以只读权限 + 只读补丁（注入 pi-ai 适配器）
逐批分析画师档案并返回严格 JSON；runner 负责校验、备份、原子合并写回。

对外固定接口（app/server.py 调用）：
    start(mode="unclassified", ids=None, limit=None, dry_run=False) -> dict
    status() -> dict
    cancel() -> dict
    configure(data_dir=..., media_dir=..., lock=...)  # server.main 启动时调用
    DshUnavailableError

写入范围仅限：
    data/curated/artists.json          （先备份 .bak-dsh-<ts>*，同目录临时文件 + os.replace）
    data/classify_state.json           （任务状态快照，不含任何凭据）
    data/logs/dsh_classify_runs/...    （每批 prompt/事件流/stderr/元数据，已脱敏）
    data/logs/dsh_classify_tmp/...     （640px 缩略图）
    data/logs/dsh_classify.lock        （跨进程任务锁）

本模块不读取、不记录、不传递任何 API key：DSH 子进程自行从其 DSH_HOME 的
凭据存储解析 COMMANDCODE_API_KEY；环境变量只做原样继承（并去掉会话绑定项）。
"""
from __future__ import annotations

import copy
import datetime
import gc
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

try:
    from PIL import Image, ImageOps
except Exception:  # pragma: no cover - Pillow 在运行环境存在
    Image = None
    ImageOps = None

_HERE = Path(__file__).resolve().parent
PROJECT_ROOT = _HERE.parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))
try:
    import categories as categories_api
except Exception:  # pragma: no cover
    categories_api = None
try:
    from curated_lock import CuratedLock, CuratedLockTimeout, CuratedLockCancelled
except Exception:  # pragma: no cover - 正常运行时同目录模块一定存在
    CuratedLock = None
    class CuratedLockTimeout(RuntimeError):
        pass
    class CuratedLockCancelled(RuntimeError):
        pass

DEFAULT_MODEL = "deepseek/deepseek-v4.1-flash"
DEFAULT_PROVIDER = "commandcode"
PROMPT_VERSION = "dsh-classify-v1"
DEFAULT_BATCH_SIZE = 12
MAX_BATCH_SIZE = 20
DEFAULT_TIMEOUT = 240.0
DEFAULT_MAX_ATTEMPTS = 2
DEFAULT_IMAGES_PER_ARTIST = 2
MAX_IMAGES_PER_ARTIST = 4
DEFAULT_CURATED_LOCK_TIMEOUT = 660.0
SERVER_LOCK_ACQUIRE_TIMEOUT = 0.25
MERGE_MAX_ATTEMPTS = 5
THUMB_MAX_SIDE = 640
THUMB_QUALITY = 82

KNOWN_DSH_CLI = (
    "D:/DeepSeek/resources/runtime/cli/bin/dsh.cmd",
    "C:/Program Files/DeepSeek/resources/runtime/cli/bin/dsh.cmd",
)
DEFAULT_PATCH_REL = ("tools", "dsh_classifier_patch.yml")

FALLBACK_MAIN_TAGS = ["插画师", "穿搭", "Coser", "游戏/资讯", "未分类"]
FALLBACK_SUBJECT_ITEMS = [
    "人物插画", "人物场景", "人物立绘", "纯场景", "概念设计", "同人", "原创",
    "Q版/萌系", "机械/科幻", "奇幻/怪兽", "漫画/分镜",
]
FALLBACK_STYLE_ITEMS = [
    "日系", "厚涂", "赛璐璐/平涂", "水彩/绘本", "极简/线稿", "暗黑/哥特",
    "复古/怀旧", "时尚/潮流", "清新/治愈", "写实",
]

_FATAL_MARKERS = (
    "MISSING_CREDENTIAL", "NO_ADAPTER", "invalid api key", "invalid_api_key",
    "incorrect api key", "authentication_error", "authentication failed",
    "401 unauthorized", "http 401", "status 401", "unauthorized",
)


class DshUnavailableError(RuntimeError):
    """DSH CLI/补丁缺失或 DSH 鉴权/适配器不可用（server 映射为 HTTP 503）。"""

    code = "dsh_unavailable"
    http_status = 503


class WriteBackError(RuntimeError):
    """写回失败（共享锁等待超时、CAS 重试耗尽或写后校验失败）。"""


class _MergeCancelled(Exception):
    """写回等待锁/重试期间收到取消信号（内部异常）。"""


# ---------------------------------------------------------------------------
# 时间 / 文本 / 脱敏
# ---------------------------------------------------------------------------

def _now_iso():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def _now_stamp():
    return datetime.datetime.now().strftime("%Y%m%d-%H%M%S")


def _clean_ws(value):
    if not isinstance(value, str):
        return ""
    value = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]+", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def _clip(value, limit):
    text = _clean_ws(value)
    if len(text) <= limit:
        return text
    return text[: max(1, limit - 1)] + "…"


def _preview(text, limit=240):
    text = _sanitize(str(text or ""))
    text = _clean_ws(text)
    return text[:limit]


def _secret_values():
    values = []
    for key, val in os.environ.items():
        up = str(key).upper()
        if not isinstance(val, str) or len(val) < 8:
            continue
        if any(tag in up for tag in ("KEY", "TOKEN", "SECRET", "PASSWORD", "CREDENTIAL", "AUTH")):
            values.append(val)
    # 去掉过短/纯数字的误报，长的先替换
    values = [v for v in set(values) if len(v) >= 8 and not v.isdigit() and not Path(v).exists()]
    values.sort(key=len, reverse=True)
    return values


def _sanitize(text):
    if not isinstance(text, str):
        text = str(text)
    for val in _secret_values():
        if val in text:
            text = text.replace(val, "***")
    text = re.sub(r"sk-[A-Za-z0-9_\-]{12,}", "sk-***", text)
    text = re.sub(r"(?i)(bearer\s+)[A-Za-z0-9._\-]{8,}", r"\1***", text)
    return text


# ---------------------------------------------------------------------------
# 配置与路径解析
# ---------------------------------------------------------------------------

_UNSET = object()
_CFG_KEYS = {
    "data_dir", "media_dir", "tmp_dir", "runs_dir", "state_path", "cli_path",
    "patch_path", "lock", "batch_size", "timeout", "max_attempts", "images_per_artist",
    "curated_lock_timeout",
}
_CFG = {
    "data_dir": _UNSET, "media_dir": _UNSET, "tmp_dir": _UNSET, "runs_dir": _UNSET,
    "state_path": _UNSET, "cli_path": _UNSET, "patch_path": _UNSET, "lock": _UNSET,
    "batch_size": _UNSET, "timeout": _UNSET, "max_attempts": _UNSET,
    "images_per_artist": _UNSET, "curated_lock_timeout": _UNSET,
}
_CFG_LOCK = threading.RLock()


def _read_cli_arg(name):
    argv = sys.argv if isinstance(sys.argv, (list, tuple)) else []
    for idx, arg in enumerate(argv):
        if arg == name and idx + 1 < len(argv):
            return argv[idx + 1]
        if isinstance(arg, str) and arg.startswith(name + "="):
            return arg.split("=", 1)[1]
    return None


def _to_path(raw):
    p = Path(str(raw).strip()).expanduser()
    if not p.is_absolute():
        p = Path.cwd() / p
    return p.resolve()


def _resolve_paths(data_dir=None, media_dir=None):
    """解析 data_dir/media_dir/tmp/runs/state/lock 等路径（隔离优先）。"""
    with _CFG_LOCK:
        cfg = dict(_CFG)

    def _pick(explicit, cfg_key, env_names=(), argv_name=None, default=None):
        if explicit is not None and str(explicit).strip():
            return str(explicit)
        val = cfg.get(cfg_key, _UNSET)
        if val is not _UNSET and val is not None and str(val).strip():
            return str(val)
        for name in env_names:
            v = os.environ.get(name)
            if v and v.strip():
                return v.strip()
        if argv_name:
            v = _read_cli_arg(argv_name)
            if v and v.strip():
                return v.strip()
        return default

    data_raw = _pick(data_dir, "data_dir", ("DSH_CLASSIFY_DATA_DIR", "ARTIST_ARCHIVE_DATA_DIR"), "--data-dir")
    data_p = _to_path(data_raw) if data_raw else (PROJECT_ROOT / "data").resolve()

    media_raw = _pick(media_dir, "media_dir", ("DSH_CLASSIFY_MEDIA_DIR", "ARTIST_ARCHIVE_MEDIA_DIR"), "--media-dir")
    media_p = _to_path(media_raw) if media_raw else (data_p / "images")

    tmp_raw = _pick(None, "tmp_dir", ("DSH_CLASSIFY_TMP_DIR",))
    tmp_p = _to_path(tmp_raw) if tmp_raw else (data_p / "logs" / "dsh_classify_tmp")

    runs_raw = _pick(None, "runs_dir", ("DSH_CLASSIFY_RUNS_DIR", "DSH_CLASSIFY_LOG_DIR"))
    runs_p = _to_path(runs_raw) if runs_raw else (data_p / "logs" / "dsh_classify_runs")

    state_raw = _pick(None, "state_path", ("DSH_CLASSIFY_STATE_PATH",))
    state_p = _to_path(state_raw) if state_raw else (data_p / "classify_state.json")

    curated_p = (data_p / "curated").resolve()
    logs_p = (data_p / "logs").resolve()
    return {
        "data_dir": data_p,
        "media_dir": media_p,
        "curated_dir": curated_p,
        "artists_file": curated_p / "artists.json",
        "logs_dir": logs_p,
        "tmp_dir": tmp_p,
        "runs_dir": runs_p,
        "state_path": state_p,
        "lock_path": logs_p / "dsh_classify.lock",
    }


def _resolve_cli():
    """DSH CLI：env DSH_CLI_PATH/DSH_CLI > configure(cli_path) > PATH > 已知路径。"""
    for name in ("DSH_CLI_PATH", "DSH_CLI"):
        raw = os.environ.get(name)
        if raw and raw.strip():
            return _to_path(raw)
    with _CFG_LOCK:
        cfg_cli = _CFG.get("cli_path", _UNSET)
    if cfg_cli is not _UNSET and cfg_cli is not None and str(cfg_cli).strip():
        return _to_path(cfg_cli)
    found = shutil.which("dsh")
    if found:
        return _to_path(found)
    for cand in KNOWN_DSH_CLI:
        p = Path(cand)
        if p.is_file():
            return p.resolve()
    return None


def _resolve_patch():
    with _CFG_LOCK:
        cfg_patch = _CFG.get("patch_path", _UNSET)
    if cfg_patch is not _UNSET and cfg_patch is not None and str(cfg_patch).strip():
        return _to_path(cfg_patch)
    raw = os.environ.get("DSH_CLASSIFY_PATCH")
    if raw and raw.strip():
        return _to_path(raw)
    return (PROJECT_ROOT / DEFAULT_PATCH_REL[0] / DEFAULT_PATCH_REL[1]).resolve()


def _cfg_number(name, env_names, default, cast, lo=None, hi=None):
    with _CFG_LOCK:
        val = _CFG.get(name, _UNSET)
    raw = None
    if val is not _UNSET and val is not None:
        raw = val
    else:
        for e in env_names:
            v = os.environ.get(e)
            if v is not None and str(v).strip():
                raw = v
                break
    if raw is None:
        return default
    try:
        out = cast(raw)
    except (TypeError, ValueError):
        return default
    if isinstance(out, float) and not (out == out and abs(out) != float("inf")):
        return default
    if lo is not None and out < lo:
        out = lo
    if hi is not None and out > hi:
        out = hi
    return out


def _batch_size_setting():
    return int(_cfg_number("batch_size", ("DSH_CLASSIFY_BATCH_SIZE",), DEFAULT_BATCH_SIZE, int, 1, MAX_BATCH_SIZE))


def _timeout_setting():
    return float(_cfg_number("timeout", ("DSH_CLASSIFY_TIMEOUT",), DEFAULT_TIMEOUT, float, 0.5, 3600.0))


def _max_attempts_setting():
    return int(_cfg_number("max_attempts", ("DSH_CLASSIFY_MAX_ATTEMPTS",), DEFAULT_MAX_ATTEMPTS, int, 1, 4))


def _images_setting():
    return int(_cfg_number("images_per_artist", ("DSH_CLASSIFY_IMAGES_PER_ARTIST",), DEFAULT_IMAGES_PER_ARTIST, int, 0, MAX_IMAGES_PER_ARTIST))


def _curated_lock_timeout_setting():
    return float(_cfg_number("curated_lock_timeout", ("DSH_CLASSIFY_LOCK_TIMEOUT",),
                             DEFAULT_CURATED_LOCK_TIMEOUT, float, 0.05, 7200.0))


def configure(**kwargs):
    """由 server.main 在启动时调用：把实际 data/media 目录与 PATCH/写回锁交给 runner。

    允许的键：data_dir, media_dir, tmp_dir, runs_dir, state_path, cli_path, patch_path,
    lock, batch_size, timeout, max_attempts, images_per_artist, curated_lock_timeout。
    任务运行期间禁止切换数据目录/状态文件位置（抛 RuntimeError）。
    """
    global _CFG
    unknown = sorted(set(kwargs) - _CFG_KEYS)
    if unknown:
        raise TypeError("configure() 不支持的参数：%s" % ", ".join(unknown))
    with _CFG_LOCK:
        job = _job
        if job is not None and job.is_running():
            candidate = dict(_CFG)
            candidate.update(kwargs)
            old_paths = job.paths
            saved = dict(_CFG)
            try:
                _CFG = candidate
                new_paths = _resolve_paths()
            finally:
                _CFG = saved
            for key in ("data_dir", "media_dir", "state_path", "tmp_dir", "runs_dir"):
                if new_paths[key] != old_paths[key]:
                    raise RuntimeError("已有 DSH 自动分类任务正在运行，不能切换数据目录或状态文件位置。")
        for key, val in kwargs.items():
            _CFG[key] = val
    return True


def reset_config():
    """测试辅助：清除 configure() 覆盖值（不重置环境变量）。"""
    with _CFG_LOCK:
        for key in _CFG:
            _CFG[key] = _UNSET
    return True


# ---------------------------------------------------------------------------
# 分类 taxonomy 辅助（以 app/categories.py 为准，缺省回退内置常量）
# ---------------------------------------------------------------------------

def _main_tags():
    tags = getattr(categories_api, "MAIN_TAGS", None)
    return list(tags) if tags else list(FALLBACK_MAIN_TAGS)


def _subject_items():
    items = getattr(categories_api, "SUBJECT_ITEMS", None)
    return list(items) if items else list(FALLBACK_SUBJECT_ITEMS)


def _style_items():
    items = getattr(categories_api, "STYLE_ITEMS", None)
    return list(items) if items else list(FALLBACK_STYLE_ITEMS)


def _all_subtags():
    subjects, styles = _subject_items(), _style_items()
    return subjects + styles


def _subtag_lookup():
    """返回 (exact, alias)：casefold 后可映射到内置原名。斜杠组合词拆出的单段作为别名。"""
    exact, alias = {}, {}
    for item in _all_subtags():
        key = item.casefold()
        exact[key] = item
        alias.setdefault(key, item)
        if "/" in item:
            for part in item.split("/"):
                part = part.strip()
                if part:
                    alias.setdefault(part.casefold(), item)
    return exact, alias


def _normalize_main(raw):
    if not isinstance(raw, str):
        return ""
    text = _clean_ws(raw)
    if not text:
        return ""
    if categories_api is not None and hasattr(categories_api, "normalize_main_tag"):
        try:
            out = categories_api.normalize_main_tag(text)
            if out:
                return out
        except Exception:
            pass
    if text in _main_tags():
        return text
    return ""


def _canonicalize_subtags(raw):
    """返回 (规范 sub_tags, 错误消息)。合法结果 = [首个 subject, 最多 2 个 style]。"""
    exact, alias = _subtag_lookup()
    if raw is None:
        raw = []
    if isinstance(raw, str):
        raw_items = re.split(r"[,，、;；\n]+", raw)
    elif isinstance(raw, (list, tuple)):
        raw_items = list(raw)
    else:
        return [], "sub_tags 必须是字符串数组（收到 %s）" % type(raw).__name__
    subjects, styles, unknown = [], [], []
    for item in raw_items:
        if not isinstance(item, str):
            continue
        parts = re.split(r"[,，、;；\n]+", item)
        for part in parts:
            text = _clean_ws(part)
            if not text:
                continue
            probe = re.sub(r"\s*/\s*", "/", text)
            canon = exact.get(probe.casefold()) or alias.get(probe.casefold())
            if canon is None:
                unknown.append(text)
                continue
            if canon in _subject_items():
                if canon not in subjects:
                    subjects.append(canon)
            else:
                if canon not in styles:
                    styles.append(canon)
    if unknown:
        dots = "、".join(sorted(set(unknown)))
        return [], "sub_tags 只能使用内置标签；不认识的标签：%s（须原样使用 prompt 中列出的 21 个内置标签）" % _clip(dots, 120)
    if not subjects and not styles:
        return [], "插画师的 sub_tags 不能为空：需从内置标签选 1 个内容题材 + 1–2 个画风"
    if not subjects:
        return [], "插画师 sub_tags 缺少内容题材（应从「%s」中选 1 个；当前只有画风：%s）" % (
            " / ".join(_subject_items()), "、".join(styles[:3]))
    if not styles:
        return [], "插画师 sub_tags 缺少画风（应从「%s」中选 1–2 个；当前只有内容题材：%s）" % (
            " / ".join(_style_items()), "、".join(subjects[:3]))
    return [subjects[0]] + styles[:2], None


def _validate_item(raw, artist_id, artist_name, require_main=None):
    """校验并规范化单个模型结果。返回 (record | None, error | None)。"""
    if not isinstance(raw, dict):
        return None, "结果项不是 JSON 对象"
    raw_main = raw.get("main_tag")
    if raw_main is None and "main" in raw:
        raw_main = raw.get("main")
    main = _normalize_main(raw_main)
    if not main:
        return None, "main_tag 非法：%r（只能是 %s）" % (raw_main, " / ".join(_main_tags()))
    if require_main and main != require_main:
        return None, "本模式要求 main_tag 保持「%s」（补标次分类，不得改判），上一次输出为「%s」" % (
            require_main, main)
    subs = []
    if main == "插画师":
        subs, err = _canonicalize_subtags(raw.get("sub_tags"))
        if err:
            return None, err
    else:
        # 非插画师一律清空次分类（即使模型多填）
        subs = []
    reason_raw = raw.get("reason")
    if isinstance(reason_raw, str):
        reason = _clean_ws(reason_raw)
    elif reason_raw is None:
        reason = ""
    else:
        reason = _clean_ws(str(reason_raw))
    if not reason:
        reason = "（DSH 未提供理由）"
    reason = reason[:240]
    return {
        "id": artist_id,
        "name": artist_name,
        "main_tag": main,
        "sub_tags": subs,
        "reason": reason,
    }, None


# ---------------------------------------------------------------------------
# 数据指纹 / 文件读写 / 备份 / 锁
# ---------------------------------------------------------------------------

def _fingerprint(artist):
    if not isinstance(artist, dict):
        return ""
    payload = [
        artist.get("main_tag"), artist.get("category"), artist.get("categories"),
        artist.get("sub_tags"), artist.get("classified_by"), artist.get("classified_at"),
    ]
    try:
        raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    except Exception:
        raw = repr(payload)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _load_artists_file(path):
    with open(str(path), "r", encoding="utf-8") as fh:
        doc = json.load(fh)
    if not isinstance(doc, dict) or not isinstance(doc.get("artists"), list):
        raise ValueError("artists.json 结构异常：缺少 artists 数组")
    return doc


def _atomic_write_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(obj, ensure_ascii=False, indent=2)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".tmp-", suffix=".part", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(data)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, str(path))
    finally:
        if os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass


def _write_text(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(str(path), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def _backup_artists(artists_file, curated_dir, suffix=""):
    """把当前 artists.json 复制为同目录 artists.json.bak-dsh-<ts><suffix>（不覆盖已有备份）。"""
    stamp = _now_stamp()
    base = "artists.json.bak-dsh-%s%s" % (stamp, suffix)
    dest = Path(curated_dir) / base
    counter = 1
    while dest.exists():
        dest = Path(curated_dir) / ("%s-%d" % (base, counter))
        counter += 1
    shutil.copy2(str(artists_file), str(dest))
    try:
        with open(str(dest), "rb") as fh:
            os.fsync(fh.fileno())
    except OSError:
        pass
    return dest


class _FileLock:
    """跨进程非阻塞文件锁（Windows: msvcrt.locking 1 字节；POSIX: flock）。"""

    def __init__(self, path):
        self.path = Path(path)
        self.fd = None

    def acquire(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        flags = os.O_RDWR | os.O_CREAT
        if hasattr(os, "O_BINARY"):
            flags |= os.O_BINARY
        fd = os.open(str(self.path), flags, 0o644)
        try:
            if os.name == "nt":
                import msvcrt
                if os.fstat(fd).st_size == 0:
                    os.write(fd, b"\0")
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            try:
                os.close(fd)
            except OSError:
                pass
            return False
        self.fd = fd
        return True

    def release(self):
        fd, self.fd = self.fd, None
        if fd is None:
            return
        try:
            if os.name == "nt":
                import msvcrt
                os.lseek(fd, 0, os.SEEK_SET)
                try:
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            try:
                os.close(fd)
            except OSError:
                pass


def _lock_held_by_other(paths):
    """探测是否仍有存活任务持有任务锁（仅用于判断 running 状态是否陈旧）。"""
    lock_path = paths["lock_path"]
    if not lock_path.exists():
        return False
    probe = _FileLock(lock_path)
    if probe.acquire():
        probe.release()
        return False
    return True


# ---------------------------------------------------------------------------
# DSH 子进程调用
# ---------------------------------------------------------------------------

def _build_dsh_command(cli_path, patch_path):
    cli = str(cli_path)
    lower = cli.lower()
    if lower.endswith(".py"):
        base = [sys.executable, "-X", "utf8", cli]
    else:
        base = [cli]
    return base + [
        "--profile", "headless",
        "--patch", str(patch_path),
        "--permission-mode", "read-only",
        "--json",
    ]


def _build_child_env():
    env = dict(os.environ)
    for key in ("DSH_SESSION_ID", "DSH_PROFILE", "DSH_PROFILE_DIR", "DSH_WEB_URL", "DSH_SHELL"):
        env.pop(key, None)
    if not env.get("DSH_HOME"):
        home = os.environ.get("USERPROFILE") or str(Path.home())
        env["DSH_HOME"] = str(Path(home) / ".dsh")
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _read_stream(stream, sink, cap_chars):
    total = 0
    try:
        while True:
            chunk = stream.readline()
            if not chunk:
                break
            try:
                text = chunk.decode("utf-8", errors="replace")
            except Exception:
                text = str(chunk)
            if total < cap_chars:
                sink.append(text)
                total += len(text)
    except Exception:
        pass
    finally:
        try:
            stream.close()
        except Exception:
            pass


def _kill_proc(proc):
    if proc is None:
        return
    try:
        if proc.poll() is not None:
            return
    except Exception:
        return
    try:
        if os.name == "nt":
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=10, creationflags=flags,
            )
        else:
            proc.terminate()
    except Exception:
        pass
    try:
        proc.wait(timeout=5)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def _iter_strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for value in obj.values():
            yield from _iter_strings(value)
    elif isinstance(obj, (list, tuple)):
        for value in obj:
            yield from _iter_strings(value)


def _is_fatal_error(error):
    low = str(error or "").casefold()
    return any(str(marker).casefold() in low for marker in _FATAL_MARKERS)


def _run_dsh(job, prompt, events_path, stderr_path, profiles):
    """执行一次 DSH headless 调用；返回 {ok,cancelled,error,text,reads,usage,...}。"""
    paths = job.paths
    cmd = _build_dsh_command(job.cli_path, job.patch_path)
    env = _build_child_env()
    thumb_index = {}
    for profile in profiles:
        for thumb in profile.get("thumbs", []):
            thumb_index[Path(thumb["path"]).name] = profile["id"]

    events_path = Path(events_path)
    stderr_path = Path(stderr_path)
    events_path.parent.mkdir(parents=True, exist_ok=True)

    flags = 0
    if os.name == "nt":
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

    started = time.monotonic()
    proc = None
    read_errors = []
    try:
        proc = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            cwd=str(PROJECT_ROOT), env=env, creationflags=flags,
        )
    except OSError as exc:
        return {"ok": False, "cancelled": False, "timed_out": False,
                "error": "无法启动 DSH CLI：%s" % _sanitize(str(exc))[:500],
                "text": "", "reads": {}, "usage": {}, "exit_code": None,
                "elapsed": round(time.monotonic() - started, 2), "fatal": False}
    job.set_proc(proc)

    stdout_buf, stderr_buf = [], []
    t_out = threading.Thread(target=_read_stream, args=(proc.stdout, stdout_buf, 8_000_000), daemon=True)
    t_err = threading.Thread(target=_read_stream, args=(proc.stderr, stderr_buf, 2_000_000), daemon=True)
    t_out.start()
    t_err.start()

    timed_out = False
    cancelled = False
    write_error = None
    try:
        proc.stdin.write(prompt.encode("utf-8"))
        proc.stdin.close()
    except (BrokenPipeError, OSError, ValueError) as exc:
        write_error = str(exc)

    deadline = started + float(job.timeout)
    try:
        while True:
            if job.is_cancel_requested():
                cancelled = True
                job.cancel_requested = True
                _kill_proc(proc)
                break
            rc = proc.poll()
            if rc is not None:
                break
            if time.monotonic() >= deadline:
                timed_out = True
                _kill_proc(proc)
                break
            time.sleep(0.12)
        try:
            proc.wait(timeout=15)
        except Exception:
            _kill_proc(proc)
        t_out.join(timeout=8)
        t_err.join(timeout=8)
    finally:
        job.clear_proc(proc)

    exit_code = proc.poll()
    elapsed = round(time.monotonic() - started, 2)
    stdout_text = "".join(stdout_buf)
    stderr_text = "".join(stderr_buf)
    try:
        _write_text(stderr_path, _sanitize(stderr_text))
    except OSError:
        pass
    try:
        event_lines = stdout_text.splitlines()
        _write_text(events_path, "\n".join(_sanitize(line) for line in event_lines) + ("\n" if event_lines else ""))
    except OSError:
        pass

    events = []
    for line in stdout_text.splitlines():
        s = line.strip()
        if not s:
            continue
        try:
            ev = json.loads(s)
        except Exception:
            continue
        if isinstance(ev, dict):
            events.append(ev)

    final_obj = None
    last_usage = {}
    tool_calls = {}
    tool_names = []
    event_text = None
    for ev in events:
        typ = ev.get("type")
        if typ == "tool_call":
            cid = str(ev.get("callId") or ev.get("call_id") or ("call-%d" % len(tool_calls)))
            tool = str(ev.get("tool") or ev.get("name") or "")
            short = tool.split("__")[-1].split(".")[-1]
            tool_names.append(short)
            inp = ev.get("input") if isinstance(ev.get("input"), dict) else {}
            hits = set()
            if short == "read_image":
                for val in _iter_strings(inp):
                    name = Path(str(val).replace("\\", "/").strip()).name
                    if name in thumb_index:
                        hits.add(name)
            tool_calls[cid] = {"tool": short, "hits": hits, "status": None}
        elif typ == "tool_result":
            cid = str(ev.get("callId") or ev.get("call_id") or "")
            status = str(ev.get("status") or "completed").lower()
            if cid in tool_calls:
                tool_calls[cid]["status"] = status
        elif typ == "final":
            final_obj = ev
        elif typ == "text":
            event_text = ev.get("text")
        if isinstance(ev.get("usage"), dict) and ev.get("usage"):
            last_usage = ev["usage"]
        if typ == "status" and ev.get("phase") == "turn_end" and isinstance(ev.get("usage"), dict):
            last_usage = ev["usage"]

    reads = {}
    failed_reads = 0
    for call in tool_calls.values():
        if call["tool"] != "read_image":
            continue
        status = call["status"] or "completed"
        if status in ("completed", "success", "ok", "succeeded"):
            for name in call["hits"]:
                aid = thumb_index[name]
                reads.setdefault(aid, set()).add(name)
        else:
            failed_reads += 1
    reads_count = {aid: len(names) for aid, names in reads.items()}
    images_checked = sum(reads_count.values())

    result = {
        "ok": False, "cancelled": cancelled, "timed_out": timed_out, "error": "",
        "text": "", "reads": reads_count, "images_checked": images_checked,
        "failed_reads": failed_reads, "tools_used": tool_names, "usage": last_usage or {},
        "exit_code": exit_code, "elapsed": elapsed, "fatal": False,
        "session_id": (final_obj or {}).get("sessionId") or "",
    }

    if cancelled:
        result["error"] = "已取消"
        return result
    if timed_out:
        result["error"] = "DSH 调用超时（超过 %g 秒，已终止子进程）" % job.timeout
        return result
    if exit_code != 0:
        tail = _sanitize(stderr_text.strip()) or _preview(stdout_text, 600)
        if write_error:
            tail = (tail + "；stdin: " + write_error).strip("；")
        result["error"] = "DSH 调用失败（退出码 %s）：%s" % (exit_code, tail[:900] or "无输出")
        result["fatal"] = _is_fatal_error(result["error"])
        return result
    if final_obj is None:
        tail = _sanitize(stderr_text.strip()) or _preview(stdout_text, 600)
        result["error"] = "DSH 未返回 final 结果：%s" % (tail[:700] or "stdout 为空")
        result["fatal"] = _is_fatal_error(result["error"])
        return result
    reason = final_obj.get("reason")
    kind = ""
    if isinstance(reason, dict):
        kind = str(reason.get("kind") or "")
    else:
        kind = str(reason or "")
    if kind and kind != "completed":
        detail = _sanitize(json.dumps(reason, ensure_ascii=False, default=str))[:500]
        result["error"] = "DSH 会话未正常完成（%s）：%s" % (kind, detail)
        result["fatal"] = _is_fatal_error(result["error"])
        return result
    text = final_obj.get("text")
    if not isinstance(text, str):
        text = "" if text is None else str(text)
    result["text"] = text
    if not text.strip():
        result["error"] = "DSH 返回了空的 final 文本。"
        return result
    result["ok"] = True
    return result


# ---------------------------------------------------------------------------
# 提示词 / 缩略图
# ---------------------------------------------------------------------------

def _select_indices(total, want):
    if total <= 0 or want <= 0:
        return []
    if total <= want:
        return list(range(total))
    if want == 1:
        return [0]
    if want == 2:
        return [0, total // 2]
    idx = [0, total // 2, total - 1]
    return sorted(set(i for i in idx if 0 <= i < total))[:want]


def _work_image_path(work, paths):
    if not isinstance(work, dict):
        return None
    raw = None
    for key in ("image", "thumb", "thumbnail", "preview", "cover", "local_path"):
        val = work.get(key)
        if isinstance(val, str) and val.strip():
            raw = val.strip()
            break
    if not raw or raw.startswith(("http://", "https://", "data:", "blob:")):
        return None
    p = Path(raw)
    if p.is_absolute():
        candidates = [p]
    else:
        rel = raw.replace("\\", "/").lstrip("/")
        candidates = [paths["data_dir"] / rel, paths["media_dir"] / rel, PROJECT_ROOT / rel]
        if rel.startswith("images/"):
            candidates.insert(0, paths["media_dir"] / rel[len("images/"):])
    for cand in candidates:
        try:
            if cand.is_file():
                return cand.resolve()
        except OSError:
            continue
    return None


def _make_thumb(src, dst):
    if Image is None:
        raise RuntimeError("Pillow 不可用，无法生成缩略图")
    dst = Path(dst)
    if dst.is_file() and dst.stat().st_size > 0:
        return True
    dst.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(str(src)) as opened:
        try:
            opened.seek(0)
        except Exception:
            pass
        img = ImageOps.exif_transpose(opened) if ImageOps is not None else opened.copy()
        if img.mode in ("RGBA", "LA", "P"):
            rgba = img.convert("RGBA")
            bg = Image.new("RGB", rgba.size, (255, 255, 255))
            bg.paste(rgba, mask=rgba.split()[-1])
            img = bg
        elif img.mode != "RGB":
            img = img.convert("RGB")
        img.thumbnail((THUMB_MAX_SIDE, THUMB_MAX_SIDE), Image.LANCZOS)
        img.save(str(dst), "JPEG", quality=THUMB_QUALITY, optimize=True)
    return True


def _safe_file_token(value):
    token = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(value))[:100].strip("._")
    return token or "artist"


def _prepare_profiles(job, batch, run_dir):
    """为一批候选准备精简档案文本 + 缩略图（每批一次）。"""
    paths = job.paths
    profiles = []
    thumb_dir = Path(run_dir) / "thumbs"
    for cand in batch:
        artist = cand.get("artist") if isinstance(cand.get("artist"), dict) else {}
        works = artist.get("representative_works")
        works = works if isinstance(works, list) else []
        valid = []
        seen = set()
        for work in works:
            src = _work_image_path(work, paths)
            if src is None:
                continue
            key = str(src).casefold()
            if key in seen:
                continue
            seen.add(key)
            valid.append((work, src))
        chosen = []
        if job.images_per_artist > 0:
            for idx in _select_indices(len(valid), job.images_per_artist):
                work, src = valid[idx]
                dst = thumb_dir / ("%s_%d.jpg" % (_safe_file_token(cand["id"]), idx))
                try:
                    _make_thumb(src, dst)
                except Exception as exc:
                    job.add_warning("缩略图生成失败 %s / %s：%s" % (cand["id"], src.name, _clip(str(exc), 120)))
                    continue
                chosen.append({
                    "path": dst.as_posix(),
                    "title": _clip(work.get("title"), 80),
                    "tags": _clip(_join_list(work.get("tags"), 8), 120),
                })
        profiles.append({
            "id": cand["id"],
            "name": cand.get("name") or "",
            "base_fp": cand.get("base_fp") or "",
            "bio": _clip(artist.get("bio"), 420),
            "tags": _clip(_join_list(artist.get("tags"), 16), 150),
            "style_tags": _clip(_join_list(artist.get("style_tags"), 12), 120),
            "thumbs": chosen,
        })
    return profiles


def _join_list(value, limit):
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        return ""
    out = []
    for item in value:
        text = _clip(item if isinstance(item, str) else ("" if item is None else str(item)), 28)
        if text and text not in out:
            out.append(text)
        if len(out) >= limit:
            break
    return "、".join(out)


def _build_prompt(profiles, repair_errors=None, mode="unclassified"):
    subjects = _subject_items()
    styles = _style_items()
    locked = mode == "missing_subtags"
    lines = []
    if locked:
        lines.append("你是「画师收集器」的画师档案分类助手。本批 %d 位画师的主标签已经确认为「插画师」，请阅读资料并查看给出的代表图缩略图，只为每位补标次分类（内容题材 + 画风）。" % len(profiles))
    else:
        lines.append("你是「画师收集器」的画师档案分类助手。请阅读本批 %d 位画师的资料，并查看给出的代表图缩略图，为每位给出主标签与次分类。" % len(profiles))
    lines.append("")
    lines.append("【工作方式】")
    image_total = sum(len(p.get("thumbs", [])) for p in profiles)
    if image_total:
        lines.append("- 本批共有 %d 张代表图缩略图。请对每位画师下列出的每一张图调用 read_image 工具查看（输入用给出的完整路径）；某张读取失败时可跳过该图，结合其余图片和文字判断。" % image_total)
    lines.append("- 除 read_image 外不要调用任何工具；不要读写或修改任何文件；不要执行命令；不要与人闲聊。")
    lines.append("- 图片只用于判断该画师的画风与内容题材；若多张作品风格不同，以整体主要方向为准。")
    lines.append("")
    lines.append("【可选次分类 sub_tags】（只能原样使用以下 %d 个内置标签，不可自造/翻译/简写）" % len(subjects + styles))
    lines.append("内容题材：%s" % "、".join(subjects))
    lines.append("画风：%s" % "、".join(styles))
    lines.append("")
    if locked:
        lines.append("【本模式：补标次分类（主标签已锁定）】")
        lines.append("- 这 %d 位画师的主标签已经确认为「插画师」，本任务只补次分类。" % len(profiles))
        lines.append("- 每项 main_tag 必须原样输出「插画师」，禁止改判为 穿搭 / Coser / 游戏/资讯 / 未分类。")
        lines.append("- sub_tags 必须恰好选 1 个内容题材 + 1～2 个画风（合计 2～3 个，内容题材在前、画风在后），全部来自上方内置标签。")
        lines.append("- 请结合文字资料与代表图，尽力选出最符合的内容题材与画风；不要输出空 sub_tags，不要自造标签。")
    else:
        lines.append("【可选主标签 main_tag】（只能选 1 个，原样输出）")
        lines.append("插画师、穿搭、Coser、游戏/资讯、未分类")
        lines.append("")
        lines.append("【判定口径】")
        lines.append("- 插画师：以绘画作品（原创/同人插画、角色立绘、场景图、概念设计、漫画等）为主要发布内容的创作者；AI 生成的动漫美少女插画也归插画师。")
        lines.append("- 穿搭：主要分享服装搭配、OOTD、时尚造型，以真人穿搭/服饰展示为主，而不是绘画。")
        lines.append("- Coser：主要发布 Cosplay、角色扮演装扮，以真人出镜扮演角色为主。")
        lines.append("- 游戏/资讯：主要发布游戏新闻、资讯、攻略、评测、活动信息等非绘画内容。游戏同人图/角色插画仍算插画师。")
        lines.append("- 未分类：信息不足、无法判断，或明确不属于以上任何一类。")
        lines.append("")
        lines.append("【次分类规则】")
        lines.append("- 只有 main_tag 为「插画师」时才填 sub_tags：必须恰好选 1 个内容题材 + 1～2 个画风（合计 2～3 个，内容题材在前、画风在后），全部来自上方内置标签。")
        lines.append("- main_tag 不是「插画师」时，sub_tags 必须是空数组 []。")
        lines.append("- 若为插画师但无法判断内容题材或画风、或资料主要是真人照片/服装摄影/游戏截图等不适合的素材，不要硬凑：改判 main_tag=「未分类」、sub_tags=[]。")
    lines.append("")
    lines.append("【输出格式（最高优先级）】")
    lines.append("只输出一个严格 JSON 数组，不要 Markdown 代码块，不要解释或任何前后缀。数组长度必须等于 %d，id 必须原样、按下面资料顺序。每项只能含 id、main_tag、sub_tags、reason 四个键；reason 为不超过 40 字的中文依据。" % len(profiles))
    lines.append('示例：[{"id":"abc","main_tag":"插画师","sub_tags":["人物插画","日系"],"reason":"以原创动漫人物插画为主，日系赛璐璐上色"}]')
    if repair_errors:
        lines.append("")
        lines.append("【上一次输出存在的问题（必须逐项修正）】")
        for p in profiles:
            err = repair_errors.get(p["id"])
            if err:
                lines.append("- %s：%s" % (p["id"], _clip(err, 220)))
        lines.append("请只针对上面列出的以下 %d 位画师重新输出完整 JSON 数组（同样只输出 JSON）：%s" % (
            len(profiles), "、".join(p["id"] for p in profiles)))
    lines.append("")
    lines.append("【本批画师资料】")
    for i, p in enumerate(profiles, 1):
        lines.append("【%d】id：%s" % (i, p["id"]))
        lines.append("姓名：%s" % (p.get("name") or "（未提供）"))
        lines.append("简介：%s" % (p.get("bio") or "（无）"))
        lines.append("标签：%s" % (p.get("tags") or "（无）"))
        lines.append("风格标签：%s" % (p.get("style_tags") or "（无）"))
        thumbs = p.get("thumbs") or []
        if thumbs:
            lines.append("代表图（共 %d 张，请逐张调用 read_image）：" % len(thumbs))
            for j, t in enumerate(thumbs, 1):
                parts = ["图%d 路径：%s" % (j, t["path"])]
                if t.get("title"):
                    parts.append("标题：%s" % t["title"])
                if t.get("tags"):
                    parts.append("作品标签：%s" % t["tags"])
                lines.append("  " + " ｜ ".join(parts))
        else:
            if locked:
                lines.append("代表图：无可用图片（请仅根据以上文字尽力补标次分类；main_tag 仍须保持「插画师」）。")
            else:
                lines.append("代表图：无可用图片（请仅根据以上文字判断；信息不足就保持「未分类」）。")
        lines.append("")
    lines.append("再次强调：只输出严格 JSON 数组（%d 项），不要任何解释或 Markdown。" % len(profiles))
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# 解析 / 批次分类
# ---------------------------------------------------------------------------

def _balanced_segments(text, open_ch, close_ch):
    depth = 0
    start = None
    in_str = False
    esc = False
    for idx, ch in enumerate(text):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == open_ch:
            if depth == 0:
                start = idx
            depth += 1
        elif ch == close_ch:
            if depth > 0:
                depth -= 1
                if depth == 0 and start is not None:
                    yield text[start:idx + 1]
                    start = None


def _list_from_obj(obj):
    if isinstance(obj, list):
        return obj
    if isinstance(obj, dict):
        for key in ("artists", "results", "items", "data", "classifications", "output"):
            val = obj.get(key)
            if isinstance(val, list):
                return val
        if "id" in obj and "main_tag" in obj:
            return [obj]
    return None


def _parse_model_output(text):
    """从模型最终文本中提取 JSON 数组；失败返回 None。"""
    if not isinstance(text, str):
        return None
    s = text.strip().lstrip("\ufeff").strip()
    if not s:
        return None
    candidates = []

    def _try_load(chunk):
        try:
            obj = json.loads(chunk)
        except Exception:
            return None
        return _list_from_obj(obj)

    direct = _try_load(s)
    if direct is not None:
        return direct
    for m in re.finditer(r"```(?:json|JSON)?\s*(.*?)```", s, re.S):
        got = _try_load(m.group(1).strip())
        if got is not None:
            return got
    for chunk in _balanced_segments(s, "[", "]"):
        got = _try_load(chunk)
        if got is not None and (not got or all(isinstance(x, dict) for x in got)):
            candidates.append(got)
    for chunk in _balanced_segments(s, "{", "}"):
        got = _try_load(chunk)
        if got is not None and got and isinstance(got[0], dict):
            candidates.append(got)
    if not candidates:
        return None

    def _score(lst):
        ids = sum(1 for x in lst if isinstance(x, dict) and "id" in x and ("main_tag" in x or "main" in x))
        return (ids, len(lst))

    return max(candidates, key=_score)


def _classify_batch(job, batch, batch_no, batches_total, run_dir):
    """处理一批候选；返回 {valid:[...], failed:[...], cancelled:bool}。"""
    profiles = _prepare_profiles(job, batch, run_dir)
    pending = list(profiles)
    chosen = {}
    errors = {}
    attempts_used = 0
    max_attempts = job.max_attempts

    while pending and attempts_used < max_attempts:
        attempts_used += 1
        repair = attempts_used > 1
        prompt = _build_prompt(pending, repair_errors=errors if repair else None, mode=job.mode)
        run_dir = Path(job.run_dir)
        _write_text(run_dir / ("prompt_batch_%02d_attempt%d.txt" % (batch_no, attempts_used)), _sanitize(prompt))
        with job.lock:
            job.current = {"id": pending[0]["id"], "name": pending[0]["name"]}
            job.batch_index = batch_no
            if repair:
                job.message = "第 %d/%d 批：修正 %d 位画师的结果（第 %d 次尝试）…" % (
                    batch_no, batches_total, len(pending), attempts_used)
            else:
                job.message = "第 %d/%d 批：DSH 正在分析 %d 位画师…" % (batch_no, batches_total, len(pending))
        _persist_safe(job)

        res = _run_dsh(
            job, prompt,
            run_dir / ("events_batch_%02d_attempt%d.jsonl" % (batch_no, attempts_used)),
            run_dir / ("stderr_batch_%02d_attempt%d.txt" % (batch_no, attempts_used)),
            pending,
        )
        with job.lock:
            job.images_checked += int(res.get("images_checked") or 0)
            job.read_failures += int(res.get("failed_reads") or 0)
            usage = res.get("usage") or {}
            if isinstance(usage, dict):
                job.usage = usage
        if res.get("cancelled"):
            job.cancel_requested = True
            return {"valid": [], "failed": [], "cancelled": True}
        if not res.get("ok"):
            err = str(res.get("error") or "DSH 调用失败（未知原因）")
            if res.get("fatal") or _is_fatal_error(err):
                raise DshUnavailableError("DSH 自动分类暂不可用：%s" % _clip(err, 800))
            for p in pending:
                errors[p["id"]] = err
            continue

        arr = _parse_model_output(res.get("text") or "")
        if arr is None:
            err = "DSH 输出不是可解析的 JSON 数组（需只输出 JSON）：%s" % (_preview(res.get("text"), 200) or "空")
            for p in pending:
                errors[p["id"]] = err
            continue

        wanted = {p["id"] for p in pending}
        raw_by_id = {}
        for item in arr:
            if not isinstance(item, dict):
                continue
            rid = item.get("id")
            rid = "" if rid is None else str(rid).strip()
            if rid in wanted and rid not in raw_by_id:
                raw_by_id[rid] = item
        new_pending = []
        new_errors = {}
        for p in pending:
            cid = p["id"]
            raw = raw_by_id.get(cid)
            if raw is None:
                new_errors[cid] = "上次输出缺少该画师的条目（数组中没有 id=%s）" % cid
                new_pending.append(p)
                continue
            rec, err = _validate_item(
                raw, cid, p.get("name") or "",
                require_main="插画师" if job.mode == "missing_subtags" else None,
            )
            if rec is None:
                new_errors[cid] = err or "结果未通过校验"
                new_pending.append(p)
                continue
            if job.mode == "missing_subtags":
                rec["lock_main"] = True
            rec["attempt"] = attempts_used
            rec["image_count"] = int((res.get("reads") or {}).get(cid, 0))
            rec["read_ok"] = rec["image_count"] > 0
            rec["base_fp"] = p.get("base_fp") or ""
            chosen[cid] = rec
        pending = new_pending
        errors = new_errors
        if not pending:
            break

    valid = [chosen[c["id"]] for c in batch if c["id"] in chosen]
    failed = []
    for c in batch:
        cid = c["id"]
        if cid in chosen:
            continue
        err = errors.get(cid) or "多次尝试后仍未得到合法的分类结果"
        failed.append({"id": cid, "name": c.get("name") or "", "error": err})
    return {"valid": valid, "failed": failed, "cancelled": False}


# ---------------------------------------------------------------------------
# 原子合并写回
# ---------------------------------------------------------------------------

def _as_id(value):
    return "" if value is None else str(value).strip()


def _manual_lock_reason(artist):
    """返回非空字符串表示该档案已有人工分类痕迹，自动流程不应覆盖。

    仅根据已落盘字段判断（server 的 PATCH 按契约只写 main_tag/sub_tags 等字段，
    不新增 classified_by 标记）。DSH 自己写入的记录有 ``classified_by="dsh"`` 与
    ``classification`` 对象；人工编辑过这些记录但保留 classified_by 时，也能从
    主标签/自定义标签/缺失来源元数据识别出来。
    """
    if not isinstance(artist, dict):
        return ""
    cb = artist.get("classified_by")
    cb_norm = cb.strip().casefold() if isinstance(cb, str) else ""
    main = _normalize_main(artist.get("main_tag"))
    raw_tags = artist.get("sub_tags")
    tags = []
    if isinstance(raw_tags, (list, tuple)):
        for item in raw_tags:
            if isinstance(item, str) and item.strip():
                tags.append(item.strip())
    cls = artist.get("classification")
    if cb_norm == "dsh":
        if main and main != "插画师":
            return "main_tag_changed"
        builtins = {item.casefold() for item in _all_subtags()}
        if any(tag.casefold() not in builtins for tag in tags):
            return "custom_subtags"
        if not isinstance(cls, dict):
            return "missing_classification_metadata"
        return ""
    if cb_norm in ("manual", "user"):
        return "manual_source"
    if cb_norm:
        return "other_source"
    if tags:
        return "manual_subtags"
    if main and main != "未分类":
        return "manual_main_tag"
    return ""


def _verify_record(artist, rec, job):
    """校验一条记录是否已按本次 run 的期望值落盘（用于幂等重试与写后确认）。"""
    if not isinstance(artist, dict) or not isinstance(rec, dict):
        return False
    if artist.get("classified_by") != "dsh":
        return False
    cls = artist.get("classification")
    if not isinstance(cls, dict) or cls.get("run_id") != job.run_id:
        return False
    if list(artist.get("sub_tags") or []) != list(rec.get("sub_tags") or []):
        return False
    if rec.get("lock_main"):
        # 补标模式：主标签锁定为插画师，不校验/不改动 categories。
        return _normalize_main(artist.get("main_tag")) == "插画师"
    new_main = rec.get("main_tag")
    if new_main == "未分类":
        return False
    cats = artist.get("categories")
    return (
        artist.get("main_tag") == new_main
        and artist.get("category") == new_main
        and isinstance(cats, list) and cats[:1] == [new_main]
    )


def _merge_once(job, records):
    """读盘 → 稳定校验 → 只改目标 id → 备份 → 原子替换 → 写后校验。

    调用方必须已持有共享写锁（curated lock）与 server 的 repo._lock（若存在）。
    返回 {written_ids, conflicts, already_applied}：
      * written_ids：本次已确认落盘的 id（含之前重试中已落盘、本次无需再改的）；
      * conflicts：读取后/写入前发现被并发修改、或记录已消失的 id；
      * already_applied：修改前指纹已变化但已确认是本次 run 自己写入的值（幂等重试）。
    """
    paths = job.paths
    target = paths["artists_file"]
    curated_dir = paths["curated_dir"]
    doc = _load_artists_file(target)
    artists = doc["artists"]
    by_id = {}
    for idx, artist in enumerate(artists):
        if isinstance(artist, dict) and artist.get("id") is not None:
            key = _as_id(artist.get("id"))
            if key and key not in by_id:
                by_id[key] = (idx, artist)

    written_ids = []
    mutated_ids = []
    already_applied = []
    conflicts = {}
    for rec in records:
        rid = rec["id"]
        if not rec.get("lock_main") and rec.get("main_tag") == "未分类":
            # 保持未分类：不改档，不写 classified_by/at
            continue
        found = by_id.get(rid)
        if not found or not isinstance(found[1], dict):
            conflicts[rid] = {"error": "missing_at_merge", "message": "写入时该画师已不在 artists.json 中，已跳过（未写入）。"}
            continue
        artist = found[1]
        fp = _fingerprint(artist)
        base_fp = rec.get("base_fp")
        if fp != base_fp:
            # 幂等重试：如果差异正是本 run 自己写入的结果（例如上次写盘成功后
            # 回读校验被外部非协作写者打断），不需要把本 run 当冲突，继续校验/重试。
            if _verify_record(artist, rec, job):
                written_ids.append(rid)
                already_applied.append(rid)
                continue
            conflicts[rid] = {"error": "concurrent_change", "message": "写入前发现该画师档案已被并发修改（或已在别处更新），已跳过写入，未覆盖您的改动。"}
            continue
        if not rec.get("lock_main"):
            reason = _manual_lock_reason(artist)
            if reason:
                conflicts[rid] = {
                    "error": "manual_locked",
                    "message": "该画师已有人工分类/调整（%s），自动分类已跳过，未覆盖您的改动。" % reason,
                }
                continue
        new_main = rec["main_tag"]
        if rec.get("lock_main"):
            # missing_subtags 补标模式：主标签锁定为插画师，只更新 sub_tags 与分类元数据；
            # 绝不改动 artist 的 main_tag / category / categories。
            new_main = _normalize_main(artist.get("main_tag")) or "插画师"
        else:
            old_main = _normalize_main(artist.get("main_tag"))
            old_cats = artist.get("categories")
            new_cats = []
            if isinstance(old_cats, list):
                for cat in old_cats:
                    if not isinstance(cat, str) or not cat.strip():
                        continue
                    if cat == new_main:
                        continue
                    if old_main and _normalize_main(cat) == old_main:
                        continue
                    if cat not in new_cats:
                        new_cats.append(cat)
            new_cats = [new_main] + [c for c in new_cats if c != new_main]

            artist["main_tag"] = new_main
            artist["category"] = new_main
            artist["categories"] = new_cats
        artist["sub_tags"] = list(rec.get("sub_tags") or [])
        artist["classified_by"] = "dsh"
        stamp = _now_iso()
        artist["classified_at"] = stamp
        prev_cls = artist.get("classification")
        cls = dict(prev_cls) if isinstance(prev_cls, dict) else {}
        cls.update({
            "reason": rec.get("reason") or "",
            "model": DEFAULT_MODEL,
            "provider": DEFAULT_PROVIDER,
            "via": "dsh-headless",
            "run_id": job.run_id,
            "mode": job.mode,
            "prompt_version": PROMPT_VERSION,
            "attempts": int(rec.get("attempt") or 1),
            "image_count": int(rec.get("image_count") or 0),
            "classified_at": stamp,
        })
        artist["classification"] = cls
        written_ids.append(rid)
        mutated_ids.append(rid)

    if mutated_ids:
        # 仅在真正有字段要改时备份+写盘；备份包含写前最新盘（含并发用户改动）。
        backup = _backup_artists(target, curated_dir, "-b%02d" % int(job.batch_index or 1))
        with job.lock:
            job.backup_files.append(str(backup))
        _atomic_write_json(target, doc)
        # 写后校验：文件仍可解析，且所有目标 id 的期望字段仍在（防非协作写者）。
        check = _load_artists_file(target)
        got = {}
        for a in check["artists"]:
            if isinstance(a, dict):
                kid = _as_id(a.get("id"))
                if kid and kid not in got:
                    got[kid] = a
        rec_by_id = {r["id"]: r for r in records if isinstance(r, dict) and r.get("id")}
        bad = []
        missing = []
        for rid in written_ids:
            if rid not in got:
                missing.append(rid)
            elif not _verify_record(got[rid], rec_by_id.get(rid), job):
                bad.append(rid)
        if missing or bad:
            pieces = []
            if missing:
                pieces.append("缺少 id：" + "、".join(missing[:5]))
            if bad:
                pieces.append("字段校验不一致：" + "、".join(bad[:5]))
            raise OSError("写回校验失败（%s），将重读最新盘重试。" % "；".join(pieces))
    return {"written_ids": written_ids, "conflicts": conflicts, "already_applied": already_applied}


def _sleep_cancelable(job, seconds):
    """可被取消的短睡眠（写回重试退避期间保持 cancel 响应）。"""
    end = time.monotonic() + max(0.0, float(seconds))
    while True:
        if job.is_cancel_requested():
            raise _MergeCancelled()
        remain = end - time.monotonic()
        if remain <= 0:
            return
        time.sleep(min(0.05, remain))


def _acquire_merge_locks(job, target):
    """按 shared → repo._lock 顺序取得写合并所需的两把锁。

    * 先非阻塞轮询 curated 共享写锁（不持 repo._lock，sync 等长耗时期间不阻塞 HTTP 写）；
    * 拿到共享锁后尝试带 0.25s 超时获取 server 的 repo._lock；失败则释放共享锁、
      短暂让出后重试（不会死锁；server 写路由同样 shared→repo）；
    * 全程超过 curated_lock_timeout 秒抛 CuratedLockTimeout；取消抛 _MergeCancelled。

    返回 (shared_lock, got_server_lock)。
    """
    timeout = float(getattr(job, "curated_lock_timeout", _curated_lock_timeout_setting()))
    deadline = time.monotonic() + max(0.05, timeout)
    server_lock = job.server_lock
    if server_lock is None:
        server_lock = _discover_server_lock(job.paths.get("data_dir"))
        job.server_lock = server_lock
    if CuratedLock is None:
        raise WriteBackError("共享写锁模块 app/curated_lock.py 不可用，已中止写回（未改动数据）。")
    while True:
        if job.is_cancel_requested():
            raise _MergeCancelled()
        remain = deadline - time.monotonic()
        if remain <= 0:
            raise CuratedLockTimeout("等待 curated 共享写锁超时（%ss）：%s" % (
                timeout, target.with_name(target.name + ".lock")))
        lock = CuratedLock(curated_file=target)
        if not lock.acquire(timeout=remain, cancel=job.is_cancel_requested):
            if job.is_cancel_requested():
                raise _MergeCancelled()
            raise CuratedLockTimeout("等待 curated 共享写锁超时（%ss）：%s" % (timeout, lock.path))
        if server_lock is None:
            return lock, False
        try:
            if job.is_cancel_requested():
                raise _MergeCancelled()
            got_server = False
            try:
                got_server = bool(server_lock.acquire(timeout=SERVER_LOCK_ACQUIRE_TIMEOUT))
            except TypeError:
                # 兼容只支持非阻塞 acquire(blocking=False) 的自定义锁。
                try:
                    got_server = bool(server_lock.acquire(False))
                except Exception:
                    got_server = False
            if got_server:
                return lock, True
        except _MergeCancelled:
            lock.release()
            raise
        except BaseException:
            lock.release()
            raise
        # 未取得 repo._lock：释放共享锁让出（避免占用/阻塞其它写者），稍后重试。
        lock.release()
        if job.is_cancel_requested():
            raise _MergeCancelled()
        if time.monotonic() >= deadline:
            raise CuratedLockTimeout(
                "等待 server 写锁超时（%.1fs 内未能同时取得共享写锁与 repo._lock）：%s" % (timeout, target))
        time.sleep(0.05)


def _merge_results(job, records):
    """在 shared → repo._lock 保护下合并写回，并对瞬时文件竞争做有界 CAS 重试。"""
    target = job.paths["artists_file"]
    try:
        lock, got_server = _acquire_merge_locks(job, target)
    except _MergeCancelled:
        raise
    except CuratedLockTimeout as exc:
        raise WriteBackError("写回中止：%s" % _sanitize(str(exc))) from None
    server_lock = job.server_lock
    last_exc = None
    try:
        for attempt in range(MERGE_MAX_ATTEMPTS):
            try:
                return _merge_once(job, records)
            except _MergeCancelled:
                raise
            except (OSError, ValueError, json.JSONDecodeError) as exc:
                last_exc = exc
                if attempt >= MERGE_MAX_ATTEMPTS - 1:
                    break
                _sleep_cancelable(job, 0.2 * (attempt + 1))
        raise WriteBackError("写回 %s 失败（已重试 %d 次）：%s" % (
            str(target), MERGE_MAX_ATTEMPTS, _safe_exc(last_exc)))
    finally:
        if got_server and server_lock is not None:
            try:
                server_lock.release()
            except Exception:
                pass
        lock.release()


def _safe_exc(exc):
    return _clip(_sanitize(str(exc)), 300) if exc is not None else "未知错误"


# ---------------------------------------------------------------------------
# 任务对象与状态
# ---------------------------------------------------------------------------

class _Job:
    def __init__(self, paths, mode, dry_run, candidates, initial_skipped, run_id,
                 cli_path, patch_path, batch_size, timeout, max_attempts, images_per_artist, server_lock,
                 manual_skipped=None):
        self.lock = threading.RLock()
        self.stop_event = threading.Event()
        self.done_event = threading.Event()
        self.paths = paths
        self.mode = mode
        self.dry_run = dry_run
        self.candidates = candidates
        self.manual_skipped = list(manual_skipped or [])
        self.run_id = run_id
        self.run_dir = paths["runs_dir"] / run_id
        self.cli_path = cli_path
        self.patch_path = patch_path
        self.batch_size = batch_size
        self.timeout = timeout
        self.max_attempts = max_attempts
        self.images_per_artist = images_per_artist
        self.curated_lock_timeout = _curated_lock_timeout_setting()
        self.server_lock = server_lock

        self.state = "running"
        self.started_at = _now_iso()
        self.finished_at = None
        self.started_mono = time.monotonic()
        self.elapsed = None
        self.message = "任务已创建，正在准备…"
        self.error = None
        self.current = None
        self.total = len(candidates) + len(initial_skipped) + len(self.manual_skipped)
        self.processed = 0
        self.failed = 0
        self.skipped = len(initial_skipped) + len(self.manual_skipped)
        self.written = 0
        self.unclassified_kept = 0
        self.batch_index = 0
        self.batch_total = max(1, (len(candidates) + batch_size - 1) // batch_size) if candidates else 0
        self.results = []
        self.conflicts = []
        self.skipped_ids = list(initial_skipped) + list(self.manual_skipped)
        self.backup_files = []
        self.images_checked = 0
        self.read_failures = 0
        self.warnings = []
        self.usage = {}
        self.cancel_requested = False
        self.attempts = 0
        self._proc = None
        self.thread = None

    def is_running(self):
        return self.state == "running"

    def is_cancel_requested(self):
        if self.stop_event.is_set():
            return True
        try:
            return (Path(self.run_dir) / "cancel.flag").exists()
        except OSError:
            return False

    def set_proc(self, proc):
        with self.lock:
            self._proc = proc

    def clear_proc(self, proc):
        with self.lock:
            if self._proc is proc:
                self._proc = None

    def get_proc(self):
        with self.lock:
            return self._proc

    def add_warning(self, text):
        with self.lock:
            msg = _clip(_sanitize(str(text)), 240)
            if msg and msg not in self.warnings and len(self.warnings) < 30:
                self.warnings.append(msg)

    def snapshot(self):
        with self.lock:
            running = self.state == "running"
            if running:
                elapsed = round(time.monotonic() - self.started_mono, 1)
            elif self.elapsed is not None:
                elapsed = self.elapsed
            else:
                elapsed = round(time.monotonic() - self.started_mono, 1)
            return {
                "state": self.state,
                "running": running,
                "total": self.total,
                "processed": self.processed,
                "failed": self.failed,
                "skipped": self.skipped,
                "current": copy.deepcopy(self.current) if self.current else "",
                "started_at": self.started_at,
                "finished_at": self.finished_at,
                "message": self.message,
                "error": self.error,
                "results": [copy.deepcopy(r) for r in self.results],
                "mode": self.mode,
                "dry_run": self.dry_run,
                "run_id": self.run_id,
                "batch_size": self.batch_size,
                "batch_index": self.batch_index,
                "batch_total": self.batch_total,
                "written": self.written,
                "unclassified_kept": self.unclassified_kept,
                "conflicts": list(self.conflicts),
                "skipped_ids": list(self.skipped_ids),
                "manual_skipped": list(self.manual_skipped),
                "backup_files": list(self.backup_files),
                "images_checked": self.images_checked,
                "read_failures": self.read_failures,
                "attempts": self.attempts,
                "cancel_requested": bool(self.cancel_requested or self.stop_event.is_set()),
                "elapsed_seconds": elapsed,
                "warnings": list(self.warnings),
                "usage": copy.deepcopy(self.usage) if isinstance(self.usage, dict) else {},
                "data_dir": str(self.paths["data_dir"]),
                "model": DEFAULT_MODEL,
                "prompt_version": PROMPT_VERSION,
            }


_job = None
_job_lock = threading.RLock()


def _base_snapshot():
    return {
        "state": "idle",
        "running": False,
        "total": 0,
        "processed": 0,
        "failed": 0,
        "skipped": 0,
        "current": "",
        "started_at": None,
        "finished_at": None,
        "message": "",
        "error": None,
        "results": [],
        "mode": None,
        "dry_run": False,
        "run_id": None,
        "batch_size": 0,
        "batch_index": 0,
        "batch_total": 0,
        "written": 0,
        "unclassified_kept": 0,
        "conflicts": [],
        "skipped_ids": [],
        "backup_files": [],
        "images_checked": 0,
        "read_failures": 0,
        "attempts": 0,
        "cancel_requested": False,
        "elapsed_seconds": 0.0,
        "warnings": [],
        "usage": {},
        "model": DEFAULT_MODEL,
        "prompt_version": PROMPT_VERSION,
    }


def _persist_safe(job):
    try:
        _atomic_write_json(job.paths["state_path"], job.snapshot())
    except Exception as exc:
        job.add_warning("状态文件写入失败：%s" % _safe_exc(exc))


def _persist_strict(job):
    _atomic_write_json(job.paths["state_path"], job.snapshot())


def _read_state(paths):
    """读取持久化状态。返回 (snapshot | None, error_text | None)。"""
    state_path = paths["state_path"]
    if not state_path.exists():
        return None, None
    try:
        with open(str(state_path), "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception as exc:
        return None, "状态文件读取失败：%s" % _safe_exc(exc)
    if not isinstance(data, dict):
        return None, "状态文件格式异常（不是 JSON 对象）。"
    snap = _base_snapshot()
    snap.update(data)
    snap["results"] = data.get("results") if isinstance(data.get("results"), list) else []
    state = str(data.get("state") or "idle")
    if state not in ("idle", "running", "done", "error", "cancelled"):
        state = "idle"
    snap["state"] = state
    snap["running"] = state == "running"
    return snap, None


def _missing_cli_snapshot(message):
    snap = _base_snapshot()
    snap["state"] = "error"
    snap["running"] = False
    snap["error"] = message
    snap["message"] = message
    return snap


def _cli_unavailable_message(path):
    return "未找到 DSH CLI（%s）。请确认已安装 DSH，或设置环境变量 DSH_CLI_PATH 指向 dsh 可执行文件后重试。" % (
        str(path) if path else "可执行文件 dsh")


# ---------------------------------------------------------------------------
# 对外接口
# ---------------------------------------------------------------------------

def _normalize_start_args(mode, ids, limit, dry_run):
    if not isinstance(mode, str) or not mode.strip():
        raise ValueError("mode 不能为空")
    mode = mode.strip().lower()
    valid_modes = ("unclassified", "missing_subtags", "ids", "all")
    if mode not in valid_modes:
        raise ValueError("不支持的 mode：%r（仅支持 %s）" % (mode, " / ".join(valid_modes)))
    clean_ids = None
    if ids is not None:
        if isinstance(ids, (str, bytes)) or not isinstance(ids, (list, tuple)):
            raise ValueError("ids 必须是字符串数组")
        clean_ids = []
        for item in ids:
            if not isinstance(item, str) or not item.strip():
                raise ValueError("ids 只能包含非空字符串")
            key = item.strip()
            if key not in clean_ids:
                clean_ids.append(key)
    if mode == "ids":
        if not clean_ids:
            raise ValueError("mode='ids' 时必须提供非空 ids 数组")
    elif clean_ids:
        raise ValueError("仅 mode='ids' 时允许指定 ids")
    if limit is not None:
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise ValueError("limit 必须是正整数或 null")
        if limit < 1:
            raise ValueError("limit 必须 ≥ 1")
    if dry_run is None:
        dry_run = False
    if not isinstance(dry_run, bool):
        raise ValueError("dry_run 必须是布尔值")
    return mode, clean_ids, limit, dry_run


def start(mode="unclassified", ids=None, limit=None, dry_run=False, **kwargs):
    """启动后台 DSH 自动分类任务并立即返回状态快照。

    * 有任务在跑（内存或跨进程锁被占用）时返回带 ``conflict: true`` 的快照；
    * DSH CLI/补丁缺失或 DSH 鉴权/适配器不可用时抛 DshUnavailableError；
    * 0 候选时同步写 done 状态并返回，不抛异常。
    """
    global _job
    data_dir = kwargs.pop("data_dir", None)
    media_dir = kwargs.pop("media_dir", None)
    if kwargs:
        raise TypeError("start() 不支持的参数：%s" % ", ".join(sorted(kwargs)))
    mode, clean_ids, limit, dry_run = _normalize_start_args(mode, ids, limit, dry_run)
    paths = _resolve_paths(data_dir=data_dir, media_dir=media_dir)

    with _job_lock:
        existing = _job
        if existing is not None and existing.is_running():
            snap = existing.snapshot()
            snap["conflict"] = True
            snap["message"] = "已有 DSH 自动分类任务正在运行（%s），请等待完成或先停止。" % (
                snap.get("message") or "处理中")
            snap["running"] = True
            return snap

    cli_path = _resolve_cli()
    patch_path = _resolve_patch()
    with _job_lock:
        existing = _job
        if existing is not None and existing.is_running():
            snap = existing.snapshot()
            snap["conflict"] = True
            snap["message"] = "已有 DSH 自动分类任务正在运行（%s），请等待完成或先停止。" % (
                snap.get("message") or "处理中")
            snap["running"] = True
            return snap
        if cli_path is None or not Path(cli_path).is_file():
            raise DshUnavailableError(_cli_unavailable_message(cli_path))
        if not patch_path.is_file():
            raise DshUnavailableError(
                "未找到 DSH 分类只读补丁文件：%s。请确认 tools/dsh_classifier_patch.yml 存在后重试。" % patch_path)

        # 跨进程任务锁
        file_lock = _FileLock(paths["lock_path"])
        if not file_lock.acquire():
            disk, _err = _read_state(paths)
            snap = disk if disk is not None else _base_snapshot()
            snap["conflict"] = True
            snap["running"] = True
            snap["state"] = "running" if disk is not None else snap.get("state", "idle")
            snap["message"] = "已有 DSH 自动分类任务正在运行（另一个进程持有任务锁），请等待完成或先停止。"
            return snap

        try:
            # 在锁内读取档案并构造候选
            try:
                doc = _load_artists_file(paths["artists_file"])
            except Exception as exc:
                raise RuntimeError("读取画师数据失败：%s" % _safe_exc(exc))
            artists = doc["artists"]
            candidates = []
            initial_skipped = []
            manual_skipped = []

            def _make_candidate(idx, artist):
                aid = _as_id(artist.get("id"))
                if not aid:
                    return None
                return {
                    "id": aid,
                    "name": _clip(artist.get("name"), 80),
                    "index": idx,
                    "base_fp": _fingerprint(artist),
                    "artist": artist,
                }

            if mode == "ids":
                by_id = {}
                for idx, artist in enumerate(artists):
                    if isinstance(artist, dict) and _as_id(artist.get("id")):
                        by_id.setdefault(_as_id(artist.get("id")), (idx, artist))
                for wanted in clean_ids:
                    found = by_id.get(wanted)
                    if not found:
                        initial_skipped.append(wanted)
                        continue
                    if _manual_lock_reason(found[1]):
                        # 人工分类（含 manual/user 来源、非内置自定义标签、
                        # 改过 main_tag 或缺少 DSH 来源元数据）一律不覆盖。
                        manual_skipped.append(wanted)
                        continue
                    cand = _make_candidate(found[0], found[1])
                    if cand is not None:
                        candidates.append(cand)
            else:
                for idx, artist in enumerate(artists):
                    if not isinstance(artist, dict):
                        continue
                    main_raw = artist.get("main_tag")
                    main_str = main_raw.strip() if isinstance(main_raw, str) else ""
                    if mode == "unclassified":
                        if main_str != "未分类":
                            continue
                        reason = _manual_lock_reason(artist)
                        if reason:
                            aid = _as_id(artist.get("id"))
                            manual_skipped.append(aid or "（第 %d 位缺少 id）" % (idx + 1))
                            continue
                    elif mode == "missing_subtags":
                        if main_str != "插画师" or artist.get("sub_tags"):
                            continue
                        # 保留“人工来源 + 空 sub_tags 的插画师”补标（tools/test_dsh_classify.py
                        # test_09 明确要求）：这是缺失补全，不覆盖既有 main/category/categories。
                    elif mode == "all":
                        reason = _manual_lock_reason(artist)
                        if reason:
                            aid = _as_id(artist.get("id"))
                            manual_skipped.append(aid or "（第 %d 位缺少 id）" % (idx + 1))
                            continue
                    cand = _make_candidate(idx, artist)
                    if cand is None:
                        initial_skipped.append("（第 %d 位缺少 id）" % (idx + 1))
                        continue
                    candidates.append(cand)

            if limit is not None:
                candidates = candidates[:limit]

            batch_size = _batch_size_setting()
            timeout = _timeout_setting()
            max_attempts = _max_attempts_setting()
            images_per_artist = _images_setting()

            with _CFG_LOCK:
                server_lock = _CFG.get("lock", _UNSET)
                if server_lock is _UNSET or server_lock is None:
                    server_lock = _discover_server_lock(paths["data_dir"])

            run_id = "%s-%s" % (datetime.datetime.now().strftime("%Y%m%d-%H%M%S"), secrets.token_hex(3))
            run_dir = paths["runs_dir"] / run_id
            make_job = lambda: _Job(
                paths, mode, dry_run, candidates, initial_skipped, run_id,
                cli_path, patch_path, batch_size, timeout, max_attempts, images_per_artist, server_lock,
                manual_skipped=manual_skipped,
            )

            if not candidates:
                job = make_job()
                job.run_dir = run_dir
                job.state = "done"
                job.finished_at = _now_iso()
                job.elapsed = 0.0
                job.current = None
                job.message = ("未找到可处理的画师（mode=%s，limit=%s）：没有待分类的候选。" % (mode, limit)) if not initial_skipped and not manual_skipped else (
                    "指定的 %d 位画师均不存在，未处理任何画师。" % len(initial_skipped))
                if not initial_skipped and manual_skipped:
                    job.message = "有 %d 位画师已有人工分类/调整，已全部跳过，未改写任何档案。" % len(manual_skipped)
                try:
                    _persist_strict(job)
                except Exception as exc:
                    raise RuntimeError("无法写入任务状态：%s" % _safe_exc(exc))
                _job = job
                # 无候选是同步终态，没有后台线程负责释放文件锁，必须在这里释放；
                # 否则 Windows 上后续任务会拿不到锁，测试/日志目录也无法清理。
                file_lock.release()
                return job.snapshot()

            job = make_job()
            job.run_dir = run_dir
            try:
                run_dir.mkdir(parents=True, exist_ok=True)
                paths["tmp_dir"].mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise RuntimeError("无法创建任务日志目录：%s" % _safe_exc(exc))

            if not dry_run:
                try:
                    backup = _backup_artists(paths["artists_file"], paths["curated_dir"], "")
                except Exception as exc:
                    raise RuntimeError("写回前备份 artists.json 失败，已中止（未改动数据）：%s" % _safe_exc(exc))
                job.backup_files.append(str(backup))

            job.message = "任务已启动：第 1/%d 批准备中（共 %d 位画师）…" % (job.batch_total, job.total)
            try:
                _persist_strict(job)
            except Exception as exc:
                raise RuntimeError("无法写入任务状态：%s" % _safe_exc(exc))

            _job = job
            try:
                meta = {
                    "run_id": run_id, "mode": mode, "dry_run": dry_run, "total": job.total,
                    "candidates": len(candidates), "batch_size": batch_size, "batch_total": job.batch_total,
                    "timeout": timeout, "max_attempts": max_attempts, "images_per_artist": images_per_artist,
                    "started_at": job.started_at, "model": DEFAULT_MODEL, "provider": DEFAULT_PROVIDER,
                    "via": "dsh-headless", "prompt_version": PROMPT_VERSION,
                    "cli_path": str(cli_path), "patch_path": str(patch_path),
                    "data_dir": str(paths["data_dir"]), "artists_file": str(paths["artists_file"]),
                    "skipped_ids": list(initial_skipped),
                    "manual_skipped": list(manual_skipped),
                }
                _write_text(run_dir / "meta.json", json.dumps(meta, ensure_ascii=False, indent=2) + "\n")
            except OSError:
                pass

            thread = threading.Thread(target=_run_job_thread, args=(job, file_lock), name="dsh-classify", daemon=True)
            job.thread = thread
            thread.start()
            return job.snapshot()
        except Exception:
            file_lock.release()
            raise


def _discover_server_lock(data_dir):
    """configure(lock=...) 缺失时的兜底：在 GC 中找 data_dir 匹配的 Repo._lock。"""
    try:
        target = os.path.normcase(str(Path(data_dir).resolve()))
        for obj in gc.get_objects():
            if type(obj).__name__ != "Repo":
                continue
            for value in getattr(obj, "__dict__", {}).values():
                if value is None:
                    continue
                try:
                    p = os.path.normcase(str(Path(str(getattr(value, "data_dir", ""))).resolve()))
                except Exception:
                    continue
                if p == target:
                    lock = getattr(obj, "_lock", None)
                    if lock is not None:
                        return lock
    except Exception:
        pass
    return None


def _run_job_thread(job, file_lock):
    """线程入口：执行任务并保证终态、状态落盘、锁释放、done_event 置位。"""
    try:
        _run_job(job)
    except DshUnavailableError as exc:
        with job.lock:
            if job.state == "running":
                job.state = "error"
                job.error = _clip(_sanitize(str(exc)), 1500)
                job.message = "DSH 自动分类失败：" + _clip(_sanitize(str(exc)), 300)
                job.finished_at = _now_iso()
        job.add_warning(_safe_exc(exc))
    except BaseException as exc:  # noqa: BLE001 - 后台线程兜底，状态必须落盘
        detail = _safe_exc(exc)
        with job.lock:
            if job.state == "running":
                job.state = "error"
                job.error = _clip("DSH 自动分类执行失败：%s" % detail, 1500)
                job.message = "DSH 自动分类执行失败：%s" % _clip(detail, 300)
                job.finished_at = _now_iso()
        try:
            job.add_warning("后台异常：%s" % _safe_exc(exc))
        except Exception:
            pass
    finally:
        with job.lock:
            if job.state == "running":
                job.state = "cancelled" if job.cancel_requested else "error"
                if job.state == "error" and not job.error:
                    job.error = "DSH 自动分类任务异常结束（未知原因）。"
                job.finished_at = job.finished_at or _now_iso()
            job.current = None
            job.elapsed = round(time.monotonic() - job.started_mono, 1)
            if job.state == "error" and not job.error:
                job.error = job.message or "DSH 自动分类失败。"
        _persist_safe(job)
        try:
            try:
                _write_text(Path(job.run_dir) / "result.json",
                            json.dumps(job.snapshot(), ensure_ascii=False, indent=2) + "\n")
            except OSError:
                pass
            trace_path = Path(job.run_dir) / "error.txt"
            if job.state == "error" and job.error:
                try:
                    _write_text(trace_path, job.error + "\n")
                except OSError:
                    pass
        finally:
            try:
                file_lock.release()
            finally:
                job.done_event.set()


def _run_job(job):
    candidates = job.candidates
    batch_size = job.batch_size
    batches = [candidates[i:i + batch_size] for i in range(0, len(candidates), batch_size)]
    total_batches = len(batches)
    run_dir = Path(job.run_dir)
    with job.lock:
        job.batch_total = total_batches
    for batch_no, batch in enumerate(batches, 1):
        if job.is_cancel_requested():
            job.cancel_requested = True
            break
        result = _classify_batch(job, batch, batch_no, total_batches, run_dir)
        if result.get("cancelled"):
            job.cancel_requested = True
            break
        valid = result.get("valid") or []
        failed = result.get("failed") or []

        to_write = [r for r in valid if r.get("main_tag") != "未分类"]
        kept = [r for r in valid if r.get("main_tag") == "未分类"]
        merge_info = {"written_ids": [], "conflicts": {}}
        if to_write and not job.dry_run:
            with job.lock:
                job.message = "第 %d/%d 批：正在备份并写回 %d 位画师…" % (batch_no, total_batches, len(to_write))
                job.current = None
            _persist_safe(job)
            try:
                merge_info = _merge_results(job, to_write)
            except _MergeCancelled:
                job.cancel_requested = True
                break
            except Exception as exc:
                detail = _safe_exc(exc)
                with job.lock:
                    job.state = "error"
                    job.error = _clip("写回中止（本批未写入，已写入的前序批次保留）：%s" % detail, 1500)
                    job.message = "第 %d/%d 批写回失败：%s" % (batch_no, total_batches, _clip(detail, 300))
                    job.finished_at = _now_iso()
                    job.current = None
                    job.elapsed = round(time.monotonic() - job.started_mono, 1)
                _persist_safe(job)
                break

        written_ids = set(merge_info.get("written_ids") or [])
        conflicts = merge_info.get("conflicts") or {}

        ok_entries = []
        for rec in valid:
            rid = rec["id"]
            if rec.get("main_tag") == "未分类":
                entry = {
                    "id": rid, "name": rec.get("name") or "", "main_tag": "未分类",
                    "sub_tags": [], "reason": rec.get("reason") or "", "ok": True,
                    "retained_unclassified": True, "image_count": int(rec.get("image_count") or 0),
                    "attempt": int(rec.get("attempt") or 1),
                }
                ok_entries.append(entry)
            elif job.dry_run:
                entry = {
                    "id": rid, "name": rec.get("name") or "", "main_tag": rec["main_tag"],
                    "sub_tags": list(rec.get("sub_tags") or []), "reason": rec.get("reason") or "",
                    "ok": True, "image_count": int(rec.get("image_count") or 0),
                    "attempt": int(rec.get("attempt") or 1), "dry_run": True,
                }
                ok_entries.append(entry)
            elif rid in conflicts:
                info = conflicts[rid] or {}
                entry = {
                    "id": rid, "name": rec.get("name") or "", "main_tag": "未分类",
                    "sub_tags": [], "reason": info.get("message") or "并发修改，已跳过写入。",
                    "ok": False, "error": info.get("error") or "concurrent_change",
                    "image_count": int(rec.get("image_count") or 0),
                    "attempt": int(rec.get("attempt") or 1),
                }
                ok_entries.append(entry)
            else:
                # 正常写回（或 DSH 判定为未分类但不应出现在 to_write）
                entry = {
                    "id": rid, "name": rec.get("name") or "", "main_tag": rec["main_tag"],
                    "sub_tags": list(rec.get("sub_tags") or []), "reason": rec.get("reason") or "",
                    "ok": True, "image_count": int(rec.get("image_count") or 0),
                    "attempt": int(rec.get("attempt") or 1),
                }
                ok_entries.append(entry)

        failed_entries = []
        for f in failed:
            err = f.get("error") or "分类失败"
            failed_entries.append({
                "id": f["id"], "name": f.get("name") or "", "main_tag": "未分类",
                "sub_tags": [], "reason": err, "ok": False, "error": err,
            })

        by_id_ok = {e["id"]: e for e in ok_entries}
        by_id_fail = {e["id"]: e for e in failed_entries}
        batch_results = []
        for cand in batch:
            cid = cand["id"]
            if cid in by_id_ok:
                batch_results.append(by_id_ok[cid])
            elif cid in by_id_fail:
                batch_results.append(by_id_fail[cid])

        conflict_ids = [rid for rid in conflicts if rid in {r["id"] for r in valid}]
        ok_count = sum(1 for e in ok_entries if e.get("ok"))
        fail_count = len(failed_entries)
        conflict_count = len(conflict_ids)
        with job.lock:
            job.results.extend(batch_results)
            job.processed += ok_count
            job.failed += fail_count
            job.skipped += conflict_count
            job.conflicts.extend(conflict_ids)
            job.skipped_ids.extend(conflict_ids)
            job.written += len(written_ids)
            job.unclassified_kept += len(kept)
            job.batch_index = batch_no
            job.current = None
            job.attempts = max(job.attempts, 1 if job.max_attempts > 1 else 0)
            job.message = "第 %d/%d 批完成：成功 %d，失败 %d，跳过 %d（累计 已处理 %d / %d）。" % (
                batch_no, total_batches, ok_count, fail_count, conflict_count, job.processed, job.total)
        _persist_safe(job)
        if job.is_cancel_requested():
            job.cancel_requested = True
            break
        if job.state != "running":
            break

    with job.lock:
        job.current = None
        if job.state == "error":
            # 写回失败：保留已完成的批次结果与 error 终态，不被 done/cancelled 覆盖。
            job.elapsed = round(time.monotonic() - job.started_mono, 1)
        elif job.cancel_requested or job.is_cancel_requested():
            job.cancel_requested = True
            job.state = "cancelled"
            job.finished_at = _now_iso()
            job.message = "已停止：已处理 %d/%d 位，失败 %d 位，跳过 %d 位；已写入的 %d 位结果已保留。" % (
                job.processed, job.total, job.failed, job.skipped, job.written)
        else:
            job.state = "done"
            job.finished_at = _now_iso()
            if job.dry_run:
                job.message = ("演练完成（dry_run，未写入任何文件）：已分析 %d/%d 位，失败 %d 位，跳过 %d 位；"
                               "其中 DSH 判定为未分类 %d 位。") % (
                    job.processed, job.total, job.failed, job.skipped, job.unclassified_kept)
            else:
                job.message = ("已完成：已处理 %d/%d 位，写回 %d 位，保留未分类 %d 位，失败 %d 位，跳过 %d 位。") % (
                    job.processed, job.total, job.written, job.unclassified_kept, job.failed, job.skipped)
        job.elapsed = round(time.monotonic() - job.started_mono, 1)


def status():
    """返回当前任务状态快照（运行中读内存；否则读 data/classify_state.json）。"""
    with _job_lock:
        job = _job
    paths = _resolve_paths()
    if job is not None and job.is_running() and job.paths["state_path"] == paths["state_path"]:
        return job.snapshot()

    snap, read_err = _read_state(paths)
    if read_err:
        bad = _base_snapshot()
        bad["state"] = "error"
        bad["error"] = read_err
        bad["message"] = read_err
        return bad
    if snap is None:
        # 无持久化状态：优先返回内存中的终态（同状态目录），否则 idle/缺 CLI 错误
        if job is not None and job.paths["state_path"] == paths["state_path"]:
            return job.snapshot()
        cli = _resolve_cli()
        if cli is None or not Path(cli).is_file():
            return _missing_cli_snapshot(_cli_unavailable_message(cli))
        patch = _resolve_patch()
        if not patch.is_file():
            msg = "未找到 DSH 分类只读补丁文件：%s。请确认 tools/dsh_classifier_patch.yml 存在。" % patch
            return _missing_cli_snapshot(msg)
        snap = _base_snapshot()
        snap["batch_size"] = _batch_size_setting()
        snap["data_dir"] = str(paths["data_dir"])
        return snap

    if snap.get("state") == "running":
        if not _lock_held_by_other(paths):
            msg = "上次 DSH 自动分类任务异常中断（未正常结束，未检测到存活的任务锁），请重新发起任务。"
            snap["state"] = "error"
            snap["running"] = False
            snap["current"] = ""
            snap["error"] = msg
            snap["message"] = msg
            snap["finished_at"] = _now_iso()
            try:
                _atomic_write_json(paths["state_path"], snap)
            except Exception:
                pass
        else:
            snap["running"] = True
    else:
        snap["running"] = False
    snap.pop("conflict", None)
    return snap


def cancel():
    """停止正在运行的任务（终止当前 DSH 子进程）；返回最新状态快照。

    * 内存中有运行中任务：置停止标志 + 终止子进程树，最多等 3 秒让其落盘终态；
    * 本进程无运行中任务但持久化状态为 running（另一进程/CLI）：写 cancel.flag 并短暂等待终态。
    """
    with _job_lock:
        job = _job
    paths = _resolve_paths()
    if job is not None and job.is_running() and job.paths["state_path"] == paths["state_path"]:
        job.cancel_requested = True
        job.stop_event.set()
        try:
            (Path(job.run_dir) / "cancel.flag").write_text("cancel\n", encoding="utf-8")
        except OSError:
            pass
        proc = job.get_proc()
        if proc is not None:
            _kill_proc(proc)
        job.done_event.wait(timeout=3.0)
        return job.snapshot()

    snap, _err = _read_state(paths)
    if snap is None:
        return status()
    if snap.get("state") != "running":
        snap["running"] = False
        return snap
    # 持久化 running 但本进程无任务：若是陈旧 running，status() 会纠正为 error
    if not _lock_held_by_other(paths):
        return status()
    run_id = snap.get("run_id")
    if run_id:
        try:
            flag = paths["runs_dir"] / str(run_id) / "cancel.flag"
            flag.parent.mkdir(parents=True, exist_ok=True)
            flag.write_text("cancel\n", encoding="utf-8")
        except OSError:
            pass
    deadline = time.monotonic() + 4.0
    latest = snap
    while time.monotonic() < deadline:
        time.sleep(0.2)
        disk, _ = _read_state(paths)
        if disk is not None:
            latest = disk
            if disk.get("state") != "running":
                latest["running"] = False
                return latest
    return latest


__all__ = [
    "start", "status", "cancel", "configure", "reset_config",
    "DshUnavailableError", "PROJECT_ROOT", "DEFAULT_MODEL", "PROMPT_VERSION",
]
