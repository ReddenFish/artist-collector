"""Qt 原生「画师档案」页（首屏）。

布局：左侧 FolderRail（全部/收藏/置顶/未分类 + 收藏夹树），右侧工具栏 + 虚拟化
ArtistGrid。数据全部来自本机后端（GET /api/artists、GET /api/folders）；收藏/置顶/
移动/新建收藏夹/重命名/删除通过既有写 API 完成，并先在本地乐观更新。
"""
from __future__ import annotations

import time
import traceback
from urllib.parse import quote

from PyQt5.QtCore import QTimer, Qt
from PyQt5.QtGui import QKeySequence
from PyQt5.QtWidgets import (
    QComboBox, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
    QMessageBox, QPushButton, QShortcut, QSizePolicy, QStackedWidget,
    QVBoxLayout, QWidget,
)

from ..api import ApiError
from ..theme import C, app_font
from ..widgets.artist_grid import ArtistGrid
from ..widgets.category_filter import CategoryFilter
from ..widgets.common import make_button
from ..widgets.folder_rail import (
    FolderRail, KIND_ALL, KIND_FAVORITE, KIND_FOLDER, KIND_PINNED,
    KIND_UNCLASSIFIED,
)
from .base import BasePage

SORT_OPTIONS = [
    ("smart", "默认（置顶/收藏优先）"),
    ("followers", "粉丝数 ↓"),
    ("work_likes", "作品获赞 ↓"),
    ("works", "作品数 ↓"),
    ("recent", "最近更新 ↓"),
    ("name", "名称 A → Z"),
]

VIEW_OPTIONS = [
    ("compact", "紧凑网格", 200, 270),
    ("standard", "标准网格", 228, 340),
    ("large", "大图网格", 300, 400),
]


class ArtistsPage(BasePage):
    def __init__(self, shell):
        super().__init__(shell)
        self.shell = shell
        self._artists: list[dict] = []
        self._folders_payload: dict | None = None
        self._folders_available = True
        self._folders_warning = ""
        self._folders_flat: list[dict] = []

        self._loaded = False
        self._closed = False
        self._loading = False
        self._load_seq = 0
        self._last_loaded = 0.0
        self._error = ""
        self._filter_kind = KIND_ALL
        self._filter_folder = ""
        self._filter_label = "全部画师"
        self._query = ""
        self._sort = "smart"
        self._view_mode = "standard"
        self._busy_actions: set[str] = set()
        self._state_mode = ""
        self._state_btn_text = ""

        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(220)
        self._search_timer.timeout.connect(self._apply_view)

        self._build_ui()
        self._show_state("正在读取画师档案…", "正在连接本机服务，加载画师与收藏夹…", loading=True)

    # ======================================================================
    # UI construction
    # ======================================================================
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)

        # ---- page header --------------------------------------------------
        head = QHBoxLayout()
        head.setContentsMargins(4, 0, 4, 0)
        head.setSpacing(12)
        title = QLabel("画师档案")
        title.setProperty("role", "title")
        head.addWidget(title)
        sub = QLabel("Eagle 式深色档案库 · 拖拽卡片到收藏夹即可整理")
        sub.setProperty("role", "dim")
        sub.setStyleSheet("padding-top:8px;")
        head.addWidget(sub)
        head.addStretch(1)
        self._count_label = QLabel("")
        self._count_label.setProperty("role", "muted")
        self._count_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        head.addWidget(self._count_label)
        # DSH 自动分类入口（统一由 _install_dsh_entry 区块安装，便于后续与分类筛选整合）。
        self._install_dsh_entry(head)
        root.addLayout(head)

        # ---- body: rail + content -----------------------------------------
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(14)

        self.rail = FolderRail(self)
        self.rail.filterChanged.connect(self._on_filter_changed)
        self.rail.artistDropped.connect(self._on_artist_dropped)
        self.rail.renameRequested.connect(self._rename_folder)
        self.rail.addFolderRequested.connect(self._create_folder)
        body.addWidget(self.rail)

        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(10)

        # ---- toolbar ------------------------------------------------------
        bar = QHBoxLayout()
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(8)

        self._search = QLineEdit()
        self._search.setObjectName("artistSearch")
        self._search.setPlaceholderText("搜索姓名、标签、简介、别名…")
        self._search.setClearButtonEnabled(True)
        self._search.setFixedHeight(36)
        self._search.setMinimumWidth(160)
        self._search.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._search.setStyleSheet(
            f"QLineEdit#artistSearch {{ background:{C['surface']}; border:1px solid {C['border']}; border-radius:9px; "
            f"padding:7px 12px; color:{C['text']}; font-size:12.5px; }}"
            f"QLineEdit#artistSearch:focus {{ border-color:{C['accent_line']}; background:{C['bg_soft']}; }}"
        )
        self._search.textChanged.connect(self._on_search_changed)
        self._search.returnPressed.connect(self._apply_view_now)
        bar.addWidget(self._search, 1)

        self._sort_combo = QComboBox()
        self._sort_combo.setFixedHeight(36)
        self._sort_combo.setMinimumWidth(164)
        for key, label in SORT_OPTIONS:
            self._sort_combo.addItem(label, key)
        self._sort_combo.setToolTip("排序方式（收藏与置顶在「默认」中始终优先）")
        self._sort_combo.currentIndexChanged.connect(self._on_sort_changed)
        bar.addWidget(self._sort_combo)

        self._view_combo = QComboBox()
        self._view_combo.setFixedHeight(36)
        self._view_combo.setMinimumWidth(112)
        for key, label, _mn, _mx in VIEW_OPTIONS:
            self._view_combo.addItem(label, key)
        self._view_combo.setCurrentIndex(1)
        self._view_combo.setToolTip("卡片网格视图")
        self._view_combo.currentIndexChanged.connect(self._on_view_changed)
        bar.addWidget(self._view_combo)

        self._refresh_btn = make_button("刷新", "", "artistRefreshBtn", "重新读取画师与收藏夹（F5 / Ctrl+R）")
        self._refresh_btn.setFixedHeight(36)
        self._refresh_btn.setMinimumWidth(64)
        self._refresh_btn.clicked.connect(lambda: self.refresh(force=True))
        bar.addWidget(self._refresh_btn)
        right.addLayout(bar)

        # ---- 主分类 / 二级分类筛选（不替代左侧 FolderRail） -------------------
        self.category_filter = CategoryFilter(self)
        self.category_filter.categoryChanged.connect(self._on_category_changed)
        right.addWidget(self.category_filter)

        # ---- stack: state / grid ------------------------------------------
        self._stack = QStackedWidget()
        self._stack.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._state_widget = self._build_state_widget()
        self._stack.addWidget(self._state_widget)

        self.grid = ArtistGrid(self.shell.images, self)
        self.grid.artistActivated.connect(self._open_artist)
        self.grid.favoriteToggled.connect(self._toggle_favorite)
        self.grid.pinToggled.connect(self._toggle_pin)
        self.grid.moveRequested.connect(self._move_artist)
        self.grid.deleteRequested.connect(self._delete_artist)
        self.grid.profileRequested.connect(self._open_profile)
        self._stack.addWidget(self.grid)
        right.addWidget(self._stack, 1)
        body.addLayout(right, 1)
        root.addLayout(body, 1)

        # Ctrl+F 聚焦搜索框
        try:
            sc = QShortcut(QKeySequence("Ctrl+F"), self)
            sc.activated.connect(self._focus_search)
            self._search_shortcut = sc
        except Exception:
            pass

    def _build_state_widget(self) -> QWidget:
        w = QWidget()
        w.setObjectName("artistState")
        lay = QVBoxLayout(w)
        lay.setContentsMargins(24, 24, 24, 24)
        lay.setSpacing(4)
        lay.addStretch(2)
        self._state_title = QLabel("")
        self._state_title.setAlignment(Qt.AlignCenter)
        self._state_title.setStyleSheet(f"font-size:17px; font-weight:600; color:{C['text']}; background:transparent;")
        lay.addWidget(self._state_title)
        self._state_detail = QLabel("")
        self._state_detail.setAlignment(Qt.AlignCenter)
        self._state_detail.setWordWrap(True)
        self._state_detail.setStyleSheet(f"font-size:12px; color:{C['muted']}; background:transparent; padding-top:5px;")
        self._state_detail.setMaximumWidth(560)
        lay.addSpacing(2)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self._state_detail)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addSpacing(10)
        self._state_btn = make_button("重新读取", "primary")
        self._state_btn.setCursor(Qt.PointingHandCursor)
        self._state_btn.clicked.connect(self._on_state_button)
        brow = QHBoxLayout()
        brow.addStretch(1)
        brow.addWidget(self._state_btn)
        brow.addStretch(1)
        lay.addLayout(brow)
        lay.addStretch(3)
        return w

    def _show_state(self, title: str, detail: str = "", btn_text: str = "", loading: bool = False,
                    mode: str = "") -> None:
        self._state_title.setText(str(title or ""))
        self._state_detail.setText(str(detail or ""))
        self._state_mode = mode
        self._state_btn_text = btn_text
        self._state_btn.setText(btn_text or "重新读取")
        self._state_btn.setVisible(bool(btn_text) and not loading)
        self._stack.setCurrentWidget(self._state_widget)

    # ======================================================================
    # BasePage lifecycle
    # ======================================================================
    def is_busy(self) -> bool:
        return self._loading

    def on_show(self) -> None:
        if not self._loaded and not self._loading:
            self._load_data(show_state=True)
        elif self._loaded and not self._loading and (time.monotonic() - self._last_loaded > 45):
            self._load_data(silent=True)

    def refresh(self, force: bool = False) -> None:
        if self._loading:
            return
        if force or not self._loaded:
            self._load_data(silent=self._loaded, notify=force and self._loaded)
        else:
            # 详情关闭 / 切回页面：静默同步后端的最新收藏、置顶、文件夹与档案
            self._load_data(silent=True)

    # ======================================================================
    # Data loading
    # ======================================================================
    def _load_data(self, show_state: bool = False, silent: bool = False, notify: bool = False) -> None:
        if self._loading:
            return
        self._loading = True
        self._load_seq += 1
        seq = self._load_seq
        self._error = ""
        if show_state or not self._loaded:
            self._show_state("正在读取画师档案…", "正在连接本机服务，加载画师与收藏夹…", loading=True)
            self._count_label.setText("读取中…")
        else:
            self._count_label.setText("正在刷新…")
        self._set_refresh_busy(True)

        api = self.shell.api

        def work():
            artists: list[dict] = []
            offset = 0
            total = None
            for _page in range(60):
                res = api.artists(limit=500, offset=offset)
                if not isinstance(res, dict):
                    raise ApiError("画师列表返回了无法识别的内容。", 200, "bad_payload")
                batch = res.get("artists") or []
                artists.extend([a for a in batch if isinstance(a, dict)])
                total = res.get("total")
                try:
                    total = int(total) if total is not None else None
                except Exception:
                    total = None
                if not batch:
                    break
                offset += len(batch)
                if total is not None and len(artists) >= total:
                    break
                if len(batch) < 500:
                    break
            folders = None
            favail = True
            fwarn = ""
            try:
                fpayload = api.folders()
                if isinstance(fpayload, dict) and isinstance(fpayload.get("folders"), list):
                    folders = fpayload
                else:
                    favail = False
                    fwarn = "文件夹接口返回了无法识别的内容。"
            except ApiError as exc:
                favail = False
                msg = str(getattr(exc, "message", "") or "")
                if int(getattr(exc, "status", 0) or 0) in (404, 405, 501) or getattr(exc, "code", "") == "not_found":
                    fwarn = "当前运行的服务尚未包含收藏夹接口，重启软件后可用。"
                else:
                    fwarn = msg or "收藏夹读取失败。"
            except Exception as exc:  # noqa: BLE001
                favail = False
                fwarn = str(exc) or "收藏夹读取失败。"
            categories = None
            try:
                cpayload = api.categories()
                if isinstance(cpayload, dict):
                    categories = cpayload
            except Exception:  # noqa: BLE001
                # 分类接口不可用时控件仍可用内置默认标签；不阻塞画师列表加载。
                categories = None
            return {"artists": artists, "total": total, "folders": folders,
                    "folders_available": favail, "folders_warning": fwarn,
                    "categories": categories}

        def ok(data):
            if seq != self._load_seq:
                return
            self._loading = False
            self._loaded = True
            self._last_loaded = time.monotonic()
            self._set_refresh_busy(False)
            self._artists = list(data.get("artists") or [])
            self._folders_payload = data.get("folders")
            self._folders_available = bool(data.get("folders_available"))
            self._folders_warning = str(data.get("folders_warning") or "")
            self._folders_flat = self._flatten_folders()
            self.grid.set_folders(self._folders_flat)
            try:
                if data.get("categories") is not None:
                    self.category_filter.update_categories(data.get("categories"), emit=False)
            except Exception:  # noqa: BLE001
                traceback.print_exc()
            self._sync_rail()
            self._apply_view()
            try:
                self.shell.refresh_meta()
            except Exception:
                pass
            if notify:
                self.shell.toast(f"已刷新画师档案（{len(self._artists)} 位）。", "success")

        def err(exc):
            if seq != self._load_seq:
                return
            self._loading = False
            self._set_refresh_busy(False)
            msg = str(getattr(exc, "message", "") or str(exc) or "未知错误")
            traceback.print_exc()
            if self._loaded and silent:
                self._apply_view()
                self.shell.toast("刷新失败：" + msg, "error")
                return
            self._error = msg
            self._count_label.setText("读取失败")
            self._show_state("无法读取画师档案", f"{msg}\n请确认画师收集器本机服务已启动，然后重试。", "重新读取", mode="retry")
            self.shell.toast("读取失败：" + msg, "error")

        self.shell.run_async(work, on_ok=ok, on_err=err, owner=self)

    def _set_refresh_busy(self, busy: bool) -> None:
        try:
            self._refresh_btn.setEnabled(not busy)
            self._refresh_btn.setText("刷新中…" if busy else "刷新")
        except Exception:
            pass

    # ======================================================================
    # Folder helpers
    # ======================================================================
    def _flatten_folders(self) -> list[dict]:
        out: list[dict] = []

        def walk(nodes, depth):
            for node in nodes or []:
                if not isinstance(node, dict):
                    continue
                item = dict(node)
                item["_depth"] = depth
                out.append(item)
                children = node.get("children") or []
                if children:
                    walk(children, depth + 1)

        payload = self._folders_payload or {}
        walk(payload.get("tree") or [], 1)
        if not out:
            for f in payload.get("folders") or []:
                if isinstance(f, dict):
                    item = dict(f)
                    item["_depth"] = int(f.get("depth") or 1)
                    out.append(item)
        return out

    def _folder_scope_ids(self, fid: str) -> set[str]:
        if not fid:
            return set()
        tree = (self._folders_payload or {}).get("tree") or []

        def find(nodes):
            for n in nodes or []:
                if not isinstance(n, dict):
                    continue
                if str(n.get("id")) == str(fid):
                    return n
                got = find(n.get("children") or [])
                if got is not None:
                    return got
            return None

        node = find(tree)
        if node is None:
            return {str(fid)}
        ids: set[str] = set()
        stack = [node]
        while stack:
            cur = stack.pop()
            if isinstance(cur, dict):
                if cur.get("id"):
                    ids.add(str(cur.get("id")))
                stack.extend(cur.get("children") or [])
        return ids

    def _folder_label(self, fid: str) -> str:
        if not fid:
            return "未分类"
        for f in self._folders_flat:
            if str(f.get("id")) == str(fid):
                return str(f.get("name") or "收藏夹")
        return "收藏夹"

    def _sync_rail(self) -> None:
        self.rail.set_data(self._artists, self._folders_payload,
                           folders_available=self._folders_available,
                           warning=self._folders_warning,
                           selected=(self._filter_kind, self._filter_folder))
        kind, fid = self.rail.selected()
        if (kind, fid) != (self._filter_kind, self._filter_folder):
            self._filter_kind, self._filter_folder = kind, fid
            self._filter_label = self.rail.label_for(kind, fid)

    def _on_filter_changed(self, kind: str, fid: str, label: str) -> None:
        self._filter_kind = kind
        self._filter_folder = fid if kind == KIND_FOLDER else ""
        self._filter_label = label or self.rail.label_for(kind, fid)
        self._apply_view(reset_scroll=True)

    def _on_category_changed(self, _main: str, _subs: list) -> None:
        """主/二级分类筛选变化（已由 CategoryFilter 内部刷新选中态）。"""
        self._apply_view(reset_scroll=True)

    # ======================================================================
    # View: filter / sort / apply
    # ======================================================================
    def _matches_query(self, artist: dict, terms: list[str]) -> bool:
        if not terms:
            return True
        parts = [artist.get("name"), artist.get("notes_note"), artist.get("bio"), artist.get("main_tag"),
                 artist.get("category"), artist.get("platform_label"), artist.get("platform"),
                 artist.get("pixiv_id"), artist.get("twitter_id"), artist.get("handle"), artist.get("location")]
        for key in ("aliases", "tags", "style_tags", "sub_tags", "categories", "groups"):
            val = artist.get(key)
            if isinstance(val, (list, tuple)):
                parts.extend(val)
            elif val:
                parts.append(val)
        hay = " \n".join(str(x) for x in parts if x is not None).lower()
        return all(t in hay for t in terms)

    def _filtered_sorted(self) -> list[dict]:
        arts = list(self._artists)
        kind = self._filter_kind
        if kind == KIND_FAVORITE:
            arts = [a for a in arts if a.get("is_favorite")]
        elif kind == KIND_PINNED:
            arts = [a for a in arts if a.get("is_pinned")]
        elif kind == KIND_UNCLASSIFIED:
            arts = [a for a in arts if not str(a.get("folder_id") or "").strip()]
        elif kind == KIND_FOLDER:
            scope = self._folder_scope_ids(self._filter_folder)
            arts = [a for a in arts if str(a.get("folder_id") or "").strip() in scope]
        terms = [t for t in str(self._query or "").lower().split() if t]
        if terms:
            arts = [a for a in arts if self._matches_query(a, terms)]
        idxed = list(enumerate(arts))
        sort_key = self._sort or "smart"
        if sort_key == "smart":
            idxed.sort(key=lambda it: (0 if it[1].get("is_pinned") else 1,
                                       0 if it[1].get("is_favorite") else 1, it[0]))
        elif sort_key == "followers":
            def f_count(it):
                st = it[1].get("stats") if isinstance(it[1].get("stats"), dict) else {}
                try:
                    return int(st.get("followers") or 0)
                except Exception:
                    return 0
            idxed.sort(key=lambda it: (-f_count(it), it[0]))
        elif sort_key == "work_likes":
            def f_likes(it):
                try:
                    return int(it[1].get("work_likes") or 0)
                except Exception:
                    return 0
            idxed.sort(key=lambda it: (-f_likes(it), it[0]))
        elif sort_key == "works":
            def f_works(it):
                try:
                    return int(it[1].get("work_count") or 0)
                except Exception:
                    return 0
            idxed.sort(key=lambda it: (-f_works(it), it[0]))
        elif sort_key == "name":
            idxed.sort(key=lambda it: (str(it[1].get("name") or "").lower(), it[0]))
        elif sort_key == "recent":
            idxed.sort(key=lambda it: (str(it[1].get("last_updated") or it[1].get("preview_updated_at") or
                                          it[1].get("imported_at") or ""), it[0]), reverse=True)
        return [a for _i, a in idxed]

    def _apply_view(self, reset_scroll: bool = False) -> None:
        if not self._loaded:
            return
        base = self._filtered_sorted()
        self.category_filter.set_artists(base)
        arts = self.category_filter.filter_artists(base)
        self.grid.set_folders(self._folders_flat)
        self.grid.set_artists(arts)
        total = len(self._artists)
        shown = len(arts)
        cat_active = self.category_filter.has_active_filters()
        if total == shown and self._filter_kind == KIND_ALL and not self._query and not cat_active:
            self._count_label.setText(f"共 {total} 位画师")
        else:
            self._count_label.setText(f"共 {total} 位 · 当前显示 {shown} 位")
        if reset_scroll:
            try:
                self.grid.scrollToTop()
            except Exception:
                pass
        if not arts:
            if self._query or self._filter_kind != KIND_ALL or cat_active:
                detail = "没有符合条件的画师。试试调整搜索关键词或切换筛选。"
                if self._query:
                    detail += f"\n当前搜索：“{self._query}”"
                if self._filter_kind != KIND_ALL:
                    detail += f"\n当前筛选：{self._filter_label}"
                if cat_active:
                    detail += f"\n分类筛选：{self.category_filter.summary_text()}"
                self._show_state("没有找到画师", detail, "清除筛选", mode="clear")
            else:
                self._show_state("还没有画师档案", "导入或抓取画师后，这里会自动显示 6 图封面卡片。", "重新读取", mode="retry")
        else:
            self._stack.setCurrentWidget(self.grid)
            self.grid.viewport().update()

    def _on_search_changed(self, text: str) -> None:
        self._query = str(text or "").strip()
        if self._search_timer.isActive():
            self._search_timer.stop()
        self._search_timer.start()

    def _apply_view_now(self) -> None:
        if self._search_timer.isActive():
            self._search_timer.stop()
        self._query = str(self._search.text() or "").strip()
        self._apply_view(reset_scroll=True)

    def _on_sort_changed(self, index: int) -> None:
        key = self._sort_combo.itemData(index) or "smart"
        self._sort = str(key)
        self._apply_view(reset_scroll=True)

    def _on_view_changed(self, index: int) -> None:
        key = self._view_combo.itemData(index) or "standard"
        self._view_mode = str(key)
        for k, _label, mn, mx in VIEW_OPTIONS:
            if k == self._view_mode:
                self.grid.set_card_scale(mn, mx)
                break
        self._apply_view()

    def _focus_search(self) -> None:
        self._search.setFocus()
        self._search.selectAll()

    def _on_state_button(self) -> None:
        if self._state_mode == "clear":
            try:
                self._search.blockSignals(True)
                self._search.setText("")
                self._search.blockSignals(False)
            except Exception:
                pass
            self._query = ""
            self._filter_kind, self._filter_folder = KIND_ALL, ""
            self._filter_label = "全部画师"
            try:
                self.category_filter.clear_filters(emit=False)
            except Exception:  # noqa: BLE001
                pass
            self.rail.select(KIND_ALL, "", emit=False)
            self._apply_view(reset_scroll=True)
        elif self._state_mode == "retry":
            self._load_data(show_state=True)

    # ======================================================================
    # Artist lookup / local updates
    # ======================================================================
    def _find_artist(self, aid: str) -> dict | None:
        aid = str(aid)
        for a in self._artists:
            if str(a.get("id")) == aid:
                return a
        return None

    def _update_local_artist(self, aid: str, fields: dict) -> dict | None:
        aid = str(aid)
        for i, a in enumerate(self._artists):
            if str(a.get("id")) == aid:
                merged = dict(a)
                merged.update(fields or {})
                self._artists[i] = merged
                return merged
        return None

    def _upsert_artist(self, artist: dict) -> None:
        if not isinstance(artist, dict):
            return
        aid = str(artist.get("id") or "")
        if not aid:
            return
        for i, a in enumerate(self._artists):
            if str(a.get("id")) == aid:
                merged = dict(a)
                merged.update(artist)
                self._artists[i] = merged
                return
        self._artists.append(dict(artist))

    # ======================================================================
    # Actions: favorite / pin / move
    # ======================================================================
    def _patch_artist(self, aid: str, fields: dict, success_msg: str = "") -> None:
        aid = str(aid or "")
        if not aid:
            return
        old = self._find_artist(aid)
        if old is None:
            self.shell.toast("画师档案不存在，可能已被删除；正在刷新列表。", "error")
            self._load_data(silent=True)
            return
        if aid in self._busy_actions:
            return
        originals = {k: old.get(k) for k in fields}
        self._busy_actions.add(aid)
        # 乐观更新：立即反映在卡片、筛选项与集合计数中
        self._update_local_artist(aid, fields)
        self._sync_rail()
        self._apply_view()

        def work():
            return self.shell.api.patch(self.shell.api.artist_url(aid), fields)

        def ok(res):
            self._busy_actions.discard(aid)
            if isinstance(res, dict) and isinstance(res.get("artist"), dict):
                self._upsert_artist(res["artist"])
            self._sync_rail()
            self._apply_view()
            if success_msg:
                self.shell.toast(success_msg, "success")
            try:
                self.shell.refresh_meta()
            except Exception:
                pass

        def err(exc):
            self._busy_actions.discard(aid)
            self._update_local_artist(aid, originals)
            self._sync_rail()
            self._apply_view()
            msg = str(getattr(exc, "message", "") or str(exc) or "未知错误")
            traceback.print_exc()
            self.shell.toast("操作失败：" + msg, "error")

        self.shell.run_async(work, on_ok=ok, on_err=err, owner=self)

    def _toggle_favorite(self, aid: str) -> None:
        artist = self._find_artist(aid)
        if not artist:
            return
        target = not bool(artist.get("is_favorite"))
        self._patch_artist(aid, {"is_favorite": target},
                           "已收藏该画师。" if target else "已取消收藏。")

    def _toggle_pin(self, aid: str) -> None:
        artist = self._find_artist(aid)
        if not artist:
            return
        target = not bool(artist.get("is_pinned"))
        self._patch_artist(aid, {"is_pinned": target},
                           "已置顶该画师。" if target else "已取消置顶。")

    def _move_artist(self, aid: str, target_fid: str) -> None:
        artist = self._find_artist(aid)
        if not artist:
            return
        target_fid = str(target_fid or "")
        current = str(artist.get("folder_id") or "")
        if current == target_fid:
            self.shell.toast("画师已经在这个收藏夹里了。", "info")
            return
        label = self._folder_label(target_fid)
        self._patch_artist(aid, {"folder_id": target_fid}, f"已移动到「{label}」。")

    def _on_artist_dropped(self, artist_id: str, folder_id: str) -> None:
        if not self._folders_available and str(folder_id or ""):
            self.shell.toast("收藏夹树暂不可用，无法移动；重启软件后再试。", "warn")
            return
        self._move_artist(artist_id, folder_id)

    def _open_artist(self, aid: str, artist: dict | None = None) -> None:
        if not aid:
            return
        target = artist if isinstance(artist, dict) else self._find_artist(aid)
        try:
            self.shell.show_artist(str(aid), artist=target)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self.shell.toast("打开画师详情失败：%s" % exc, "error")

    def _open_profile(self, url: str) -> None:
        try:
            self.shell.open_url(str(url or ""))
        except Exception as exc:  # noqa: BLE001
            self.shell.toast("打开链接失败：%s" % exc, "error")

    # ======================================================================
    # Actions: delete artist (confirm first)
    # ======================================================================
    def _delete_artist(self, aid: str, artist: dict | None = None) -> None:
        aid = str(aid or "")
        target = artist if isinstance(artist, dict) else self._find_artist(aid)
        if not aid or target is None:
            return
        if aid in self._busy_actions:
            return
        name = str(target.get("name") or aid)
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("删除画师档案")
        box.setText(f"确定要删除画师「{name}」的本地档案吗？")
        box.setInformativeText(
            "将从本软件的档案库中移除该画师及其作品预览记录（硬删除，不可恢复）。\n"
            "不会删除原平台账号，也不会删除 Eagle 中的文件夹或条目。"
        )
        yes_btn = box.addButton("删除档案", QMessageBox.DestructiveRole)
        cancel_btn = box.addButton("取消", QMessageBox.RejectRole)
        box.setDefaultButton(cancel_btn)
        box.exec_()
        if box.clickedButton() is not yes_btn:
            return
        self._busy_actions.add(aid)

        def work():
            return self.shell.api.delete(self.shell.api.artist_url(aid))

        def ok(res):
            self._busy_actions.discard(aid)
            self._artists = [a for a in self._artists if str(a.get("id")) != aid]
            self._sync_rail()
            self._apply_view()
            self.shell.toast("已删除画师档案。", "success")
            try:
                self.shell.refresh_meta()
            except Exception:
                pass

        def err(exc):
            self._busy_actions.discard(aid)
            msg = str(getattr(exc, "message", "") or str(exc) or "未知错误")
            traceback.print_exc()
            self.shell.toast("删除失败：" + msg, "error")

        self.shell.run_async(work, on_ok=ok, on_err=err, owner=self)

    # ======================================================================
    # Actions: folders create / rename
    # ======================================================================
    def _folders_adjacent(self, parent_id: str) -> list[dict]:
        """可选的父级收藏夹（新建子文件夹用；最多 3 级）。"""
        out = []
        for f in self._folders_flat:
            if len(str(f.get("path") or f.get("name") or "")) > 0:
                out.append(f)
        return out

    def _create_folder(self, parent_id: str = "") -> None:
        parent = str(parent_id or "")
        if not self._folders_available:
            self.shell.toast("收藏夹树暂不可用；重启软件后再试。", "warn")
            return
        if parent:
            title = f"在「{self._folder_label(parent)}」下新建子收藏夹"
        else:
            title = "新建收藏夹"
        name, ok = QInputDialog.getText(self, title, "收藏夹名称（1–30 个字符）：")
        if not ok:
            return
        name = str(name or "").strip()
        if not name:
            self.shell.toast("收藏夹名称不能为空。", "warn")
            return
        if len(name) > 30:
            self.shell.toast("收藏夹名称最多 30 个字符。", "warn")
            return
        api = self.shell.api
        body = {"name": name}
        if parent:
            body["parent_id"] = parent

        def work():
            return api.post("/api/folders", body)

        def apply_payload(res):
            if isinstance(res, dict) and isinstance(res.get("folders"), list):
                self._folders_payload = {"folders": res.get("folders") or [],
                                         "tree": res.get("tree") or [],
                                         "max_depth": res.get("max_depth")}
            self._folders_available = True
            self._folders_warning = ""
            self._folders_flat = self._flatten_folders()
            if parent:
                try:
                    self.rail._collapsed.discard(parent)
                except Exception:
                    pass
            self.grid.set_folders(self._folders_flat)
            self._sync_rail()
            self._apply_view()

        def ok(res):
            apply_payload(res)
            msg = str(res.get("message") or "") if isinstance(res, dict) else ""
            self.shell.toast(msg or f"已创建收藏夹「{name}」。", "success")

        def err(exc):
            msg = str(getattr(exc, "message", "") or str(exc) or "未知错误")
            traceback.print_exc()
            self.shell.toast("新建收藏夹失败：" + msg, "error")
            if int(getattr(exc, "status", 0) or 0) == 404:
                self._load_data(silent=True)

        self.shell.run_async(work, on_ok=ok, on_err=err, owner=self)

    def _rename_folder(self, folder_id: str) -> None:
        fid = str(folder_id or "")
        if not fid:
            return
        if not self._folders_available:
            self.shell.toast("收藏夹树暂不可用；重启软件后再试。", "warn")
            return
        current = self._folder_label(fid)
        name, ok = QInputDialog.getText(self, "重命名收藏夹", "新的名称（1–30 个字符）：", text=current)
        if not ok:
            return
        name = str(name or "").strip()
        if not name or name == current:
            return
        if len(name) > 30:
            self.shell.toast("收藏夹名称最多 30 个字符。", "warn")
            return
        api = self.shell.api

        def work():
            return api.patch("/api/folders/" + quote(fid, safe=""), {"name": name})

        def ok(res):
            if isinstance(res, dict) and isinstance(res.get("folders"), list):
                self._folders_payload = {"folders": res.get("folders") or [],
                                         "tree": res.get("tree") or [],
                                         "max_depth": res.get("max_depth")}
            self._folders_flat = self._flatten_folders()
            if self._filter_kind == KIND_FOLDER and str(self._filter_folder) == fid:
                self._filter_label = name
            self.grid.set_folders(self._folders_flat)
            self._sync_rail()
            self._apply_view()
            msg = str(res.get("message") or "") if isinstance(res, dict) else ""
            self.shell.toast(msg or f"已重命名为「{name}」。", "success")

        def err(exc):
            msg = str(getattr(exc, "message", "") or str(exc) or "未知错误")
            traceback.print_exc()
            self.shell.toast("重命名失败：" + msg, "error")

        self.shell.run_async(work, on_ok=ok, on_err=err, owner=self)

    # ======================================================================
    # DSH 自动分类入口（独立区块）
    # ----------------------------------------------------------------------
    # 页面只读 /api/classify/status 与 /api/categories：显示后台任务进度、未分类数量，
    # 并在任务结束后自动刷新画师数据；真正启动/取消/错误提示由 ClassifyDialog 负责。
    # 全部 UI 只在 _install_dsh_entry 中安装，后续如需与主分类/二级筛选整合可整体迁移。
    # ======================================================================
    def _install_dsh_entry(self, head: QHBoxLayout) -> None:
        self._dsh_dialog = None
        self._dsh_snap: dict = {}
        self._dsh_unclassified: int | None = None
        self._dsh_seen_running: set[str] = set()
        self._dsh_notified: set[str] = set()
        self._dsh_refreshed: set[str] = set()
        self._dsh_poll_inflight = False
        self._dsh_poll_seq = 0

        self._dsh_status_label = QLabel("", self)
        self._dsh_status_label.setObjectName("artistDshStatusLabel")
        self._dsh_status_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self._dsh_status_label.setStyleSheet(
            f"color:{C['accent']}; font-size:11.5px; padding:2px 2px; background:transparent;"
        )
        self._dsh_status_label.setAccessibleName("DSH 自动分类运行状态")
        self._dsh_status_label.setVisible(False)
        head.addWidget(self._dsh_status_label)

        self._dsh_btn = make_button(
            "DSH 自动分类", "", "artistDshClassifyBtn",
            "打开 DSH 自动分类面板（只读取状态；开始运行需在面板内手动确认）",
        )
        self._dsh_btn.setFixedHeight(36)
        self._dsh_btn.setMinimumWidth(112)
        self._dsh_btn.clicked.connect(self._open_dsh_classify)
        head.addWidget(self._dsh_btn)

        self._dsh_timer = QTimer(self)
        self._dsh_timer.setInterval(5000)
        self._dsh_timer.timeout.connect(self._poll_dsh_status)

    def showEvent(self, ev) -> None:  # noqa: N802 - Qt 命名
        super().showEvent(ev)
        self._start_dsh_poll()

    def hideEvent(self, ev) -> None:  # noqa: N802 - Qt 命名
        try:
            self._dsh_timer.stop()
        except Exception:
            pass
        super().hideEvent(ev)

    def closeEvent(self, ev) -> None:  # noqa: N802 - Qt 命名
        self._closed = True
        try:
            self._dsh_timer.stop()
        except Exception:
            pass
        super().closeEvent(ev)

    def _start_dsh_poll(self) -> None:
        if not hasattr(self, "_dsh_timer"):
            return
        interval = 2000 if self._dsh_snapshot_running() else 5000
        self._dsh_timer.start(interval)
        if not self._dsh_poll_inflight:
            # 让 showEvent 先返回，再异步读取；不阻塞首屏。
            QTimer.singleShot(0, self._poll_dsh_status)

    def _dsh_snapshot_running(self) -> bool:
        snap = self._dsh_snap if isinstance(getattr(self, "_dsh_snap", None), dict) else {}
        state = str(snap.get("state") or "").strip().lower()
        return bool(snap.get("running")) or state in ("running", "starting")

    def _adjust_dsh_timer(self, interval: int) -> None:
        timer = getattr(self, "_dsh_timer", None)
        if timer is None:
            return
        timer.setInterval(max(500, int(interval)))
        if timer.isActive():
            timer.start(timer.interval())

    def _dsh_is_dialog_open(self) -> bool:
        dlg = getattr(self, "_dsh_dialog", None)
        if dlg is None:
            return False
        try:
            return bool(dlg.isVisible())
        except RuntimeError:
            return False

    @staticmethod
    def _dsh_error_text(exc) -> str:
        msg = str(getattr(exc, "message", "") or "").strip()
        if not msg:
            msg = str(exc or "").strip()
        return msg or "未知错误"

    def _set_dsh_status(self, text: str, error: bool = False) -> None:
        try:
            self._dsh_status_label.setText(str(text or ""))
            color = C["red"] if error else C["accent"]
            self._dsh_status_label.setStyleSheet(
                f"color:{color}; font-size:11.5px; padding:2px 2px; background:transparent;"
            )
            self._dsh_status_label.setVisible(bool(text))
        except RuntimeError:
            pass

    def _poll_dsh_status(self) -> None:
        """只读轮询：分类统计 + 后台任务快照；失败仅提示入口，不影响画师列表。"""
        if getattr(self, "_dsh_poll_inflight", False):
            return
        timer = getattr(self, "_dsh_timer", None)
        if timer is None:
            return
        self._dsh_poll_inflight = True
        self._dsh_poll_seq = int(getattr(self, "_dsh_poll_seq", 0)) + 1
        seq = self._dsh_poll_seq
        api = self.shell.api

        def work():
            out = {"status": None, "categories": None, "status_error": "", "cat_error": ""}
            try:
                out["status"] = api.classify_status()
            except Exception as exc:  # noqa: BLE001 - 状态入口不应打断列表
                out["status_error"] = self._dsh_error_text(exc)
            try:
                out["categories"] = api.categories()
            except Exception as exc:  # noqa: BLE001
                out["cat_error"] = self._dsh_error_text(exc)
            return out

        def ok(data):
            if seq != self._dsh_poll_seq:
                return
            self._dsh_poll_inflight = False
            self._apply_dsh_poll(data if isinstance(data, dict) else {})

        def err(exc):
            if seq != self._dsh_poll_seq:
                return
            self._dsh_poll_inflight = False
            self._set_dsh_status("DSH 状态读取失败：" + self._dsh_error_text(exc), error=True)
            self._adjust_dsh_timer(5000)

        try:
            self.shell.run_async(work, on_ok=ok, on_err=err, owner=self)
        except Exception as exc:  # noqa: BLE001
            self._dsh_poll_inflight = False
            self._set_dsh_status("DSH 状态读取失败：" + self._dsh_error_text(exc), error=True)
            self._adjust_dsh_timer(5000)

    def _apply_dsh_poll(self, data: dict) -> None:
        categories = data.get("categories")
        cat_error = str(data.get("cat_error") or "")
        if isinstance(categories, dict) and not cat_error:
            self._apply_dsh_categories(categories)
        status = data.get("status")
        status_error = str(data.get("status_error") or "")
        if isinstance(status, dict) and status:
            self._apply_dsh_snapshot(status)
        else:
            self._set_dsh_status(
                "DSH 状态读取失败：" + (status_error or "状态返回了无法识别的内容。"), error=True
            )
            self._adjust_dsh_timer(5000)

    def _apply_dsh_categories(self, categories: dict) -> None:
        n = None
        try:
            raw = categories.get("unclassified")
            if raw is not None and not isinstance(raw, bool):
                n = max(0, int(raw))
        except Exception:
            n = None
        self._dsh_unclassified = n
        btn = getattr(self, "_dsh_btn", None)
        if btn is None:
            return
        try:
            btn.setText("DSH 自动分类（%d）" % n if n is not None else "DSH 自动分类")
            tip = "打开 DSH 自动分类面板"
            if n is not None:
                tip += "（当前未分类 %d 位；面板内可选择范围并手动启动）" % n
            btn.setToolTip(tip)
        except RuntimeError:
            pass

    def _dsh_refresh_for_run(self, key: str) -> None:
        """每个由本页见证结束的任务只静默刷新一次；若首次到达时列表仍在加载，
        留给下一次轮询重试，避免完成消息被丢弃后永不刷新。"""
        if key in self._dsh_refreshed:
            return
        try:
            if self._loading or not self._loaded or getattr(self, "_closed", False):
                return
        except RuntimeError:
            return
        self._dsh_refreshed.add(key)
        self._load_data(silent=True)

    def _apply_dsh_snapshot(self, snap: dict) -> None:
        state = str(snap.get("state") or "").strip().lower()
        running = bool(snap.get("running")) or state in ("running", "starting")

        def _int(key: str) -> int:
            try:
                return max(0, int(snap.get(key) or 0))
            except Exception:
                return 0

        processed, total, failed, skipped = _int("processed"), _int("total"), _int("failed"), _int("skipped")
        started = str(snap.get("started_at") or "")
        finished = str(snap.get("finished_at") or "")
        prev = self._dsh_snap if isinstance(getattr(self, "_dsh_snap", None), dict) else {}
        prev_state = str(prev.get("state") or "").strip().lower()
        prev_running = bool(prev.get("running")) or prev_state in ("running", "starting")
        prev_started = str(prev.get("started_at") or "")
        self._dsh_snap = snap

        if running:
            if started:
                self._dsh_seen_running.add(started)
            if state == "starting" or (not total and not processed):
                text = "DSH 自动分类中：正在启动…"
            elif total:
                text = "DSH 自动分类中：已处理 %d/%d · 失败 %d" % (processed, total, failed)
            else:
                text = "DSH 自动分类中：已处理 %d · 失败 %d" % (processed, failed)
            self._set_dsh_status(text)
            self._adjust_dsh_timer(2000)
            return

        # 空闲或终态：默认隐藏进度标签；只有本页面亲眼见过的运行结束后才通知/刷新。
        self._set_dsh_status("")
        self._adjust_dsh_timer(5000)
        if state not in ("done", "error", "cancelled"):
            return
        run_started = started or prev_started
        key = "%s|%s|%s" % (run_started or "run", finished, state)
        # 只认“本页面亲眼见过它运行”的任务：首次轮询前处于空闲/新打开的页面直接
        # 收到 done 快照时，第二次轮询 prev 已变成 done，不能仅凭 started_at
        # 与上一帧相同就误判为亲历运行（否则会误报完成并触发一次无意义的静默刷新）。
        tracked = bool(
            (run_started and run_started in self._dsh_seen_running) or prev_running
        )
        if not tracked:
            return
        if key in self._dsh_notified:
            # 之前已通知过（例如完成时列表正在加载）：后续轮询仍尝试补一次刷新。
            self._dsh_refresh_for_run(key)
            return
        self._dsh_notified.add(key)
        try:
            visible = bool(self.isVisible())
        except RuntimeError:
            visible = False
        dialog_open = self._dsh_is_dialog_open()
        # 对话框可见时由它 toast；对话框已关闭时由页面补一条，避免完成时用户看不到反馈。
        if visible and not dialog_open:
            if state == "done":
                text = "DSH 自动分类完成：已处理 %d / %d" % (processed, total)
                if failed:
                    text += "，失败 %d（可在档案中手动修正）" % failed
                if skipped:
                    text += "，跳过 %d" % skipped
                try:
                    self.shell.toast(text + "。", "success" if failed == 0 else "warn", 5200)
                except Exception:
                    pass
            elif state == "cancelled":
                try:
                    self.shell.toast("已停止 DSH 自动分类任务（已处理 %d / %d）。" % (processed, total), "info", 3600)
                except Exception:
                    pass
            else:
                detail = str(snap.get("error") or snap.get("message") or "").strip()
                try:
                    self.shell.toast("DSH 自动分类失败：" + (detail or "未知错误"), "error", 5600)
                except Exception:
                    pass
        # 刷新画师列表与分类计数（每个任务只刷新一次；加载中则交给下次轮询重试）。
        self._dsh_refresh_for_run(key)

    def _on_dsh_dialog_changed(self) -> None:
        # 对话框到达终态后会发 dataChanged：立即轮询一次，统一走刷新/通知逻辑。
        self._poll_dsh_status()

    def _on_dsh_embedded_closed(self, dlg=None, *_args) -> None:
        """内嵌 DSH 面板关闭（Esc/关闭按钮/overlay 关闭）后的清理与状态刷新。"""
        cur = getattr(self, "_dsh_dialog", None)
        if cur is None:
            return
        if dlg is not None and cur is not dlg:
            return
        self._dsh_dialog = None
        target = dlg or cur
        # 先标记面板关闭并停掉内部轮询，避免仍在队列里的异步回调访问已删除对象。
        try:
            shutdown = getattr(target, "_shutdown", None)
            if callable(shutdown):
                shutdown()
            else:
                target._closed = True
        except Exception:
            pass
        try:
            target.deleteLater()
        except Exception:
            pass
        try:
            if self.isVisible():
                self._start_dsh_poll()
        except RuntimeError:
            pass
        try:
            self._poll_dsh_status()
        except RuntimeError:
            pass

    def _open_dsh_classify(self) -> None:
        if self._dsh_is_dialog_open():
            return
        try:
            from ..widgets.classify_dialog import ClassifyDialog
            dlg = ClassifyDialog(self.shell, self)
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self.shell.toast("DSH 自动分类面板尚未就绪：%s" % exc, "error")
            return
        try:
            dlg.dataChanged.connect(self._on_dsh_dialog_changed)
        except Exception:
            pass
        self._dsh_dialog = dlg
        embedded = False
        try:
            # 打开前刷新一次入口状态；面板本身只读加载，不启动任务。
            self._poll_dsh_status()
            embed = getattr(self.shell, "open_embedded", None)
            if callable(embed):
                # 主窗内嵌：不阻塞、不 exec_ 新顶层窗；关闭清理交给 finished/closed。
                embedded = True
                def _on_closed(*_args, d=dlg):
                    self._on_dsh_embedded_closed(d)
                try:
                    embed(dlg, fill=False, on_closed=_on_closed)
                except TypeError:
                    # 兼容旧/简化 shell.open_embedded（无 on_closed 参数）：自行接终态信号。
                    for sig_name in ("finished", "closed"):
                        try:
                            sig = getattr(dlg, sig_name, None)
                            if sig is not None and hasattr(sig, "connect"):
                                sig.connect(_on_closed)
                        except Exception:
                            pass
                    try:
                        embed(dlg, fill=False)
                    except TypeError:
                        embed(dlg)
                return
            dlg.exec_()
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self.shell.toast("打开 DSH 自动分类面板失败：%s" % exc, "error")
            if embedded:
                self._on_dsh_embedded_closed(dlg)
        finally:
            if not embedded:
                self._dsh_dialog = None
                try:
                    dlg.deleteLater()
                except Exception:
                    pass
                try:
                    if self.isVisible():
                        self._start_dsh_poll()
                except RuntimeError:
                    pass
                self._poll_dsh_status()


__all__ = ["ArtistsPage"]
