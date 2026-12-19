#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""收藏集文件夹树 -> Eagle 文件夹同步的离线单测（绝不连接真实 Eagle）。

全部用例用 FakeEagle monkeypatch `app.eagle_links._fetch_eagle_tree` 与
`_eagle_post_json`；Fake 只实现 folder/list、folder/create、folder/update，
任何 item/* 调用都会立即测试失败。
"""
from __future__ import annotations

import copy
import json
import os
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app import eagle_links as el  # noqa: E402
from app.eagle_links import (  # noqa: E402
    TREE_SYNC_ENABLED_ENV,
    EagleLinkError,
    _load_collection_folder_tree,
    sync_collection_tree,
)


def local_base():
    """与真实 data/folders.json 当前 5 根 8 夹（3 级）同形的测试数据。"""
    return [
        {"id": "f_artist", "name": "画师", "parent_id": "", "order": 0},
        {"id": "f_loli", "name": "萝莉", "parent_id": "f_artist", "order": 0},
        {"id": "f_ai", "name": "AI", "parent_id": "f_loli", "order": 0},
        {"id": "f_human", "name": "人工", "parent_id": "f_loli", "order": 1},
        {"id": "f_outfit", "name": "穿搭", "parent_id": "", "order": 1},
        {"id": "f_coser", "name": "Coser", "parent_id": "", "order": 2},
        {"id": "f_news", "name": "游戏/资讯", "parent_id": "", "order": 3},
        {"id": "f_root_loli", "name": "萝莉", "parent_id": "", "order": 4},
    ]


@contextmanager
def tree_enabled(enabled=True):
    old = os.environ.get(TREE_SYNC_ENABLED_ENV)
    if enabled:
        os.environ[TREE_SYNC_ENABLED_ENV] = "1"
    else:
        os.environ.pop(TREE_SYNC_ENABLED_ENV, None)
    try:
        yield
    finally:
        if old is None:
            os.environ.pop(TREE_SYNC_ENABLED_ENV, None)
        else:
            os.environ[TREE_SYNC_ENABLED_ENV] = old


class FakeEagle:
    """只实现 folder/list 读 + folder/create/update 写的内存 Eagle 树。"""

    def __init__(self, tree=None):
        self.tree = copy.deepcopy(tree or [])
        self.calls = []
        self._seq = 0

    def fetch(self, api_base=None, timeout=el.DEFAULT_TIMEOUT):
        return copy.deepcopy(self.tree)

    def _locate(self, node_id, nodes=None, parent_list=None, parent_id=""):
        if nodes is None:
            nodes = self.tree
        for node in nodes:
            if node.get("id") == node_id:
                return node, parent_list if parent_list is not None else self.tree, parent_id
            # 子节点递归时，其 parent_id 是当前 node 的 id（不是外层 parent_id）。
            found = self._locate(node_id, node.get("children") or [], node.get("children"), node.get("id"))
            if found:
                return found
        return None

    def _contains(self, node, target_id):
        if node.get("id") == target_id:
            return True
        return any(self._contains(child, target_id) for child in node.get("children") or [])

    def parent_of(self, node_id):
        found = self._locate(node_id)
        if not found:
            raise AssertionError(f"node not found: {node_id}")
        return found[2]

    def node(self, node_id):
        found = self._locate(node_id)
        if not found:
            raise AssertionError(f"node not found: {node_id}")
        return found[0]

    def move_node(self, node_id, new_parent_id=""):
        found = self._locate(node_id)
        if not found:
            raise AssertionError(f"node not found: {node_id}")
        node, parent_list, _ = found
        if new_parent_id and self._contains(node, new_parent_id):
            raise AssertionError("would create cycle")
        parent_list.remove(node)
        if new_parent_id:
            target = self._locate(new_parent_id)
            target[0].setdefault("children", []).append(node)
        else:
            self.tree.append(node)

    def all_nodes(self):
        result = []

        def walk(nodes):
            for node in nodes:
                result.append(node)
                walk(node.get("children") or [])

        walk(self.tree)
        return result

    def post(self, path, payload, *, api_base=None, timeout=el.DEFAULT_TIMEOUT):
        self.calls.append((path, copy.deepcopy(payload)))
        if path not in ("/api/v2/folder/create", "/api/v2/folder/update"):
            raise AssertionError(f"FakeEagle 禁止非文件夹 API 调用：{path} {payload}")
        if path == "/api/v2/folder/create":
            parent = payload.get("parent") or ""
            if parent and not self._locate(parent):
                raise AssertionError(f"create parent not found: {parent}")
            self._seq += 1
            node = {"id": f"NEW{self._seq}", "name": payload["name"], "children": []}
            if parent:
                self._locate(parent)[0].setdefault("children", []).append(node)
            else:
                self.tree.append(node)
            return {"id": node["id"], "name": node["name"], "parent": parent}
        node, parent_list, _ = self._locate(payload["id"])
        if "name" in payload:
            node["name"] = payload["name"]
        if "parent" in payload:
            self.move_node(node["id"], payload["parent"] or "")
        return {"id": node["id"]}


class TreeSyncTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="eagle_tree_test_")
        self.tmp = Path(self._tmp.name)
        self.folders_path = self.tmp / "folders.json"
        self.state_path = self.tmp / "eagle_tree_state.json"
        self.eagle = FakeEagle([])
        self._write_local(local_base())

    def tearDown(self):
        self._tmp.cleanup()

    def _write_local(self, folders):
        self.folders_path.write_text(
            json.dumps({"version": 1, "folders": folders}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def _run(self, apply=False, allow_write=None, env=True, **kwargs):
        if allow_write is None:
            allow_write = bool(apply)
        with tree_enabled(env), \
                patch.object(el, "_fetch_eagle_tree", self.eagle.fetch), \
                patch.object(el, "_eagle_post_json", self.eagle.post):
            return sync_collection_tree(
                folders_file=self.folders_path,
                tree_state_file=self.state_path,
                apply=apply,
                allow_write=allow_write,
                **kwargs,
            )

    def _read_state(self):
        return json.loads(self.state_path.read_text(encoding="utf-8"))

    def _created_mirror(self):
        result = self._run(apply=True, env=True)
        self.assertTrue(result["ok"], result.get("message"))
        self.assertEqual(self.eagle.calls[0][0], "/api/v2/folder/create")
        self.eagle.calls.clear()
        return result


class ValidationTests(TreeSyncTestBase):
    def _load_nodes(self, folders):
        self._write_local(folders)
        return _load_collection_folder_tree(self.folders_path)

    def test_valid_tree_parent_before_child_and_depth(self):
        nodes = self._load_nodes(local_base())
        self.assertEqual(len(nodes), 8)
        by_id = {n["local_id"]: n for n in nodes}
        self.assertEqual(by_id["f_artist"]["depth"], 1)
        self.assertEqual(by_id["f_loli"]["depth"], 2)
        self.assertEqual(by_id["f_ai"]["depth"], 3)
        self.assertEqual(by_id["f_ai"]["path"], "画师/萝莉/AI")
        idx = {n["local_id"]: i for i, n in enumerate(nodes)}
        self.assertLess(idx["f_artist"], idx["f_loli"])
        self.assertLess(idx["f_loli"], idx["f_ai"])

    def test_rejects_depth_4_cycle_duplicates_and_bad_names(self):
        def deep():
            return [
                {"id": "a", "name": "A", "parent_id": ""},
                {"id": "b", "name": "B", "parent_id": "a"},
                {"id": "c", "name": "C", "parent_id": "b"},
                {"id": "d", "name": "D", "parent_id": "c"},
            ]

        cases = {
            "depth4": deep(),
            "cycle": [
                {"id": "a", "name": "A", "parent_id": "b"},
                {"id": "b", "name": "B", "parent_id": "a"},
            ],
            "self_parent": [{"id": "a", "name": "A", "parent_id": "a"}],
            "missing_parent": [{"id": "a", "name": "A", "parent_id": "nope"}],
            "duplicate_id": [
                {"id": "a", "name": "A", "parent_id": ""},
                {"id": "a", "name": "B", "parent_id": ""},
            ],
            "duplicate_sibling_name": [
                {"id": "a", "name": "Same", "parent_id": ""},
                {"id": "b", "name": "same", "parent_id": ""},
            ],
            "empty_name": [{"id": "a", "name": "  ", "parent_id": ""}],
            "slash": [{"id": "a", "name": "A/B", "parent_id": ""}],
            "reserved_all": [{"id": "a", "name": "全部", "parent_id": ""}],
            "too_long": [{"id": "a", "name": "长" * 31, "parent_id": ""}],
            "control_char": [{"id": "a", "name": "A\x00B", "parent_id": ""}],
        }
        for name, folders in cases.items():
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    self._load_nodes(folders)

    def test_game_news_slash_is_allowed(self):
        nodes = self._load_nodes([
            {"id": "a", "name": "游戏/资讯", "parent_id": ""},
            {"id": "b", "name": "人工", "parent_id": "a"},
            {"id": "c", "name": "AI", "parent_id": "b"},
        ])
        self.assertEqual(nodes[-1]["path"], "游戏/资讯/人工/AI")
        self.assertEqual(nodes[-1]["depth"], 3)


class DryRunAndGateTests(TreeSyncTestBase):
    def test_dry_run_plans_only_and_never_calls_api_or_writes_state(self):
        self.eagle = FakeEagle([{"id": "K", "name": "画师收集器", "children": [{"id": "KC", "name": "插画师", "children": []}]}])
        result = self._run(apply=False)
        self.assertTrue(result["ok"])
        self.assertTrue(result["dry_run"])
        self.assertFalse(result["applied"])
        self.assertEqual(result["root"]["action"], "create")
        self.assertEqual(result["root_folder_id"], "<new-root:收藏集>")
        self.assertEqual(len(result["folders"]), 8)
        self.assertTrue(all(f["action"] == "create" for f in result["folders"]))
        self.assertEqual(result["summary"]["local_folders"], 8)
        self.assertEqual(result["summary"]["create"], 9)
        self.assertEqual(result["summary"]["root_create"], 1)
        self.assertEqual(result["summary"]["local_create"], 8)
        self.assertEqual(result["summary"]["eagle_writes"], 9)
        self.assertEqual(result["conflicts"], [])
        self.assertEqual(result["state"]["mode"], "dry-run")
        self.assertEqual(result["state"]["status"], "planned")
        self.assertEqual(len(result["state"]["folders"]), 8)
        self.assertEqual(self.eagle.calls, [])
        self.assertFalse(self.state_path.exists())
        self.assertEqual(len(self.eagle.all_nodes()), 2)  # 既有其它根未动

    def test_write_gates_require_every_flag_and_env(self):
        self.eagle = FakeEagle([])
        combos = [
            {"apply": True, "allow_write": False, "env": True},
            {"apply": True, "allow_write": True, "env": False},
            {"apply": True, "allow_write": False, "env": False},
        ]
        for combo in combos:
            with self.subTest(**combo):
                with self.assertRaises(EagleLinkError):
                    self._run(**combo)
                self.assertEqual(self.eagle.calls, [])
                self.assertFalse(self.state_path.exists())

    def test_cli_default_dry_run_json_and_apply_gate(self):
        from tools import eagle_tree_sync as cli
        with patch.object(el, "_fetch_eagle_tree", self.eagle.fetch), \
                patch.object(el, "_eagle_post_json", self.eagle.post), \
                tree_enabled(False):
            import io
            from contextlib import redirect_stdout, redirect_stderr
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = cli.main([
                    "--folders-file", str(self.folders_path),
                    "--state-file", str(self.state_path), "--json",
                ])
            self.assertEqual(code, 0)
            payload = json.loads(out.getvalue())
            self.assertTrue(payload["dry_run"])
            self.assertFalse(payload["applied"])
            self.assertEqual(payload["summary"]["create"], 9)
            self.assertEqual(self.eagle.calls, [])
            self.assertFalse(self.state_path.exists())
            err = io.StringIO()
            with redirect_stderr(err):
                code = cli.main([
                    "--folders-file", str(self.folders_path),
                    "--state-file", str(self.state_path), "--apply", "--json",
                ])
            self.assertEqual(code, 1)
            self.assertIn("EAGLE_TREE_SYNC_ENABLED", err.getvalue())
            self.assertEqual(self.eagle.calls, [])
            self.assertFalse(self.state_path.exists())


class ApplyStateMachineTests(TreeSyncTestBase):
    def test_first_apply_creates_only_folders_and_second_run_is_noop(self):
        self.eagle = FakeEagle([{"id": "K", "name": "画师收集器", "children": [{"id": "KC", "name": "插画师", "children": []}]}])
        result = self._run(apply=True, env=True)
        self.assertTrue(result["ok"], result.get("message"))
        self.assertTrue(result["applied"])
        self.assertFalse(result["dry_run"])
        self.assertEqual(len(self.eagle.calls), 9)
        self.assertTrue(all(path == "/api/v2/folder/create" for path, _ in self.eagle.calls))
        self.assertFalse(any("item" in path for path, _ in self.eagle.calls))
        mapping = result["mapping"]
        self.assertEqual(len(mapping), 8)
        self.assertTrue(all(not value.startswith("<") for value in mapping.values()))
        root_id = result["root_folder_id"]
        self.assertFalse(root_id.startswith("<"))
        self.assertEqual(self.eagle.node(root_id)["name"], "收藏集")
        self.assertEqual(self.eagle.parent_of(root_id), "")
        self.assertEqual(mapping["f_artist"], self.eagle.node(root_id)["children"][0]["id"])

        state = self._read_state()
        self.assertEqual(state["root_folder_id"], root_id)
        self.assertEqual(state["status"], "ok")
        self.assertEqual(state["verification_errors"], [])
        self.assertEqual(len(state["folders"]), 8)
        self.assertEqual(len(state["orphans"]), 0)
        for sf in state["folders"]:
            node = self.eagle.node(sf["eagle_folder_id"])
            self.assertEqual(node["name"], sf["name"])
            self.assertEqual(self.eagle.parent_of(sf["eagle_folder_id"]), sf["parent_eagle_folder_id"])
        self.assertEqual(len(self.eagle.all_nodes()), 11)  # 既有 2 个 + 新建根/8 子夹
        self.assertEqual(len(self.eagle.node("K")["children"]), 1)  # 其它根未动
        self.assertEqual(len(self.eagle.node("KC")["children"]), 0)
        # 目录内每级同名/结构正确
        self.assertEqual(self.eagle.parent_of(mapping["f_loli"]), mapping["f_artist"])
        self.assertEqual(self.eagle.parent_of(mapping["f_ai"]), mapping["f_loli"])
        self.assertEqual(self.eagle.parent_of(mapping["f_human"]), mapping["f_loli"])
        self.assertEqual(self.eagle.parent_of(mapping["f_outfit"]), root_id)
        self.assertEqual(self.eagle.parent_of(mapping["f_root_loli"]), root_id)
        self.assertEqual(self.eagle.node(mapping["f_news"])["name"], "游戏/资讯")

        # 第二次：0 写请求，0 新建，0 更新，全部 noop；目录/映射不变。
        baseline_nodes = sorted(n["id"] for n in self.eagle.all_nodes())
        self.eagle.calls.clear()
        again = self._run(apply=True, env=True)
        self.assertTrue(again["ok"], again.get("message"))
        self.assertEqual(self.eagle.calls, [])
        self.assertEqual(again["mapping"], mapping)
        self.assertEqual(again["root_folder_id"], root_id)
        self.assertEqual(again["summary"]["create"], 0)
        self.assertEqual(again["summary"]["eagle_writes"], 0)
        self.assertEqual(again["summary"]["noop"], 8)
        self.assertEqual({f["action"] for f in again["folders"]}, {"noop"})
        self.assertEqual(sorted(n["id"] for n in self.eagle.all_nodes()), baseline_nodes)
        self.assertEqual(len(self.eagle.all_nodes()), 11)

    def test_rename_move_then_dry_run_readonly_and_apply_only_changes(self):
        first = self._created_mirror()
        mapping = first["mapping"]
        root_id = first["root_folder_id"]
        state_before = self.state_path.read_text(encoding="utf-8")

        changed = copy.deepcopy(local_base())
        for node in changed:
            if node["id"] == "f_outfit":
                node["name"] = "每日穿搭"
            if node["id"] == "f_root_loli":
                node["parent_id"] = "f_outfit"
        self._write_local(changed)

        # 已有映射存在时的 dry-run：显示 rename/move，但既不发 POST 也不改 state。
        self.eagle.calls.clear()
        plan = self._run(apply=False)
        self.assertTrue(plan["ok"])
        self.assertTrue(plan["dry_run"])
        self.assertEqual(self.eagle.calls, [])
        self.assertEqual(self.state_path.read_text(encoding="utf-8"), state_before)
        actions = {f["local_id"]: f["action"] for f in plan["folders"]}
        self.assertEqual(actions["f_outfit"], "rename")
        self.assertEqual(actions["f_root_loli"], "move")
        self.assertEqual(plan["summary"]["rename"], 1)
        self.assertEqual(plan["summary"]["move"], 1)
        self.assertEqual(plan["summary"]["eagle_writes"], 2)
        self.assertEqual(plan["mapping"]["f_outfit"], mapping["f_outfit"])

        applied = self._run(apply=True, env=True)
        self.assertTrue(applied["ok"], applied.get("message"))
        self.assertEqual(len(self.eagle.calls), 2)
        self.assertTrue(all(path == "/api/v2/folder/update" for path, _ in self.eagle.calls))
        expected = [
            {"id": mapping["f_outfit"], "name": "每日穿搭"},
            {"id": mapping["f_root_loli"], "parent": mapping["f_outfit"]},
        ]
        self.assertCountEqual([payload for _, payload in self.eagle.calls], expected)
        self.assertEqual(self.eagle.node(mapping["f_outfit"])["name"], "每日穿搭")
        self.assertEqual(self.eagle.parent_of(mapping["f_root_loli"]), mapping["f_outfit"])
        self.assertEqual(self.eagle.parent_of(mapping["f_outfit"]), root_id)
        self.assertEqual(applied["mapping"], mapping)
        state = self._read_state()
        sf = {f["local_id"]: f for f in state["folders"]}
        self.assertEqual(sf["f_root_loli"]["parent_eagle_folder_id"], mapping["f_outfit"])
        self.assertEqual(sf["f_outfit"]["name"], "每日穿搭")
        self.assertEqual(state["status"], "ok")
        self.assertEqual(len(state["orphans"]), 0)

        self.eagle.calls.clear()
        settled = self._run(apply=True, env=True)
        self.assertEqual(self.eagle.calls, [])
        self.assertEqual(settled["summary"]["rename"], 0)
        self.assertEqual(settled["summary"]["move"], 0)
        self.assertEqual(settled["summary"]["noop"], 8)

    def test_adopt_existing_root_and_unmapped_same_name_child_without_changing_it(self):
        self.eagle = FakeEagle([
            {"id": "K", "name": "画师收集器", "children": [{"id": "KC", "name": "插画师", "children": [{"id": "KW", "name": "画师", "children": []}]}]},
            {"id": "R", "name": "收藏集", "children": [
                {"id": "T", "name": "穿搭", "children": [{"id": "TX", "name": "旧手工夹", "children": []}]},
            ]},
        ])
        before = copy.deepcopy(self.eagle.tree)
        plan = self._run(apply=False)
        self.assertTrue(plan["ok"], plan.get("message"))
        self.assertEqual(plan["root"]["action"], "adopt")
        self.assertEqual(plan["root_folder_id"], "R")
        actions = {f["local_id"]: f for f in plan["folders"]}
        self.assertEqual(actions["f_outfit"]["action"], "adopt")
        self.assertEqual(actions["f_outfit"]["eagle_folder_id"], "T")
        self.assertEqual(plan["summary"]["adopt"], 1)
        self.assertEqual(plan["summary"]["create"], 7)
        self.assertEqual(plan["summary"]["root_create"], 0)
        self.assertEqual(plan["summary"]["eagle_writes"], 7)
        self.assertEqual(self.eagle.calls, [])
        self.assertEqual(self.state_path.exists(), False)

        applied = self._run(apply=True, env=True)
        self.assertTrue(applied["ok"], applied.get("message"))
        self.assertEqual(applied["root_folder_id"], "R")
        self.assertEqual(applied["mapping"]["f_outfit"], "T")
        self.assertEqual(len(self.eagle.calls), 7)
        self.assertTrue(all(path == "/api/v2/folder/create" for path, _ in self.eagle.calls))
        # 被 adopt 的既有夹及其手工子夹、既有其它根都没被改/移/删。
        self.assertEqual(self.eagle.node("R")["name"], "收藏集")
        self.assertEqual(self.eagle.node("T")["name"], "穿搭")
        self.assertEqual(self.eagle.parent_of("T"), "R")
        self.assertEqual(self.eagle.node("TX")["name"], "旧手工夹")
        self.assertEqual(self.eagle.parent_of("TX"), "T")
        self.assertEqual(self.eagle.node("KC")["name"], "插画师")
        self.assertEqual(self.eagle.parent_of("KW"), "KC")
        self.assertEqual(self.eagle.node("K")["name"], "画师收集器")
        state = self._read_state()
        self.assertEqual(state["root_folder_id"], "R")
        self.assertEqual(state["status"], "ok")

        self.eagle.calls.clear()
        again = self._run(apply=True, env=True)
        self.assertEqual(self.eagle.calls, [])
        self.assertTrue(again["ok"])
        self.assertEqual(again["summary"]["noop"], 8)

    def test_ambiguous_root_and_adopt_optout_are_errors(self):
        self.eagle = FakeEagle([
            {"id": "R1", "name": "收藏集", "children": []},
            {"id": "R2", "name": "收藏集", "children": []},
        ])
        with self.assertRaises(EagleLinkError):
            self._run(apply=False)
        self.assertEqual(self.eagle.calls, [])
        self.assertFalse(self.state_path.exists())

        self.eagle = FakeEagle([{"id": "R", "name": "收藏集", "children": []}])
        with self.assertRaises(EagleLinkError):
            self._run(apply=False, adopt_existing_root=False)
        self.assertEqual(self.eagle.calls, [])
        self.assertFalse(self.state_path.exists())

    def test_mapped_folder_moved_outside_root_is_conflict_and_no_writes(self):
        first = self._created_mirror()
        mapping = first["mapping"]
        self.eagle.tree.append({"id": "OUT", "name": "画师收集器", "children": []})
        self.eagle.move_node(mapping["f_artist"], "OUT")
        state_before = self.state_path.read_text(encoding="utf-8")
        tree_before = copy.deepcopy(self.eagle.tree)

        result = self._run(apply=True, env=True)
        self.assertFalse(result["ok"])
        self.assertFalse(result["applied"])
        self.assertEqual(self.eagle.calls, [])
        self.assertTrue(result["conflicts"])
        self.assertTrue(all(c["code"] == "mapped_folder_outside_root" for c in result["conflicts"]))
        self.assertIn("f_artist", [c["local_id"] for c in result["conflicts"]])
        self.assertEqual(self.state_path.read_text(encoding="utf-8"), state_before)
        self.assertEqual(self.eagle.tree, tree_before)

    def test_reparent_cycle_is_conflict_and_no_writes(self):
        first = self._created_mirror()
        state_before = self.state_path.read_text(encoding="utf-8")
        changed = copy.deepcopy(local_base())
        for node in changed:
            if node["id"] == "f_loli":
                node["parent_id"] = ""
            if node["id"] == "f_artist":
                node["parent_id"] = "f_loli"
            if node["id"] == "f_root_loli":
                node["name"] = "萝莉根"  # 避免与“萝莉”成为同级重名（本地校验不允许）
        self._write_local(changed)

        result = self._run(apply=True, env=True)
        self.assertFalse(result["ok"])
        self.assertFalse(result["applied"])
        self.assertEqual(self.eagle.calls, [])
        codes = {c["code"] for c in result["conflicts"]}
        self.assertIn("reparent_cycle", codes)
        self.assertEqual(self.state_path.read_text(encoding="utf-8"), state_before)

    def test_local_delete_keeps_folder_as_orphan_and_reactivation_reuses_it(self):
        first = self._created_mirror()
        mapping = first["mapping"]
        root_id = first["root_folder_id"]
        total_nodes = len(self.eagle.all_nodes())

        no_news = [n for n in copy.deepcopy(local_base()) if n["id"] != "f_news"]
        self._write_local(no_news)
        deleted = self._run(apply=True, env=True)
        self.assertTrue(deleted["ok"], deleted.get("message"))
        self.assertEqual(self.eagle.calls, [])
        self.assertEqual(deleted["summary"]["orphans"], 1)
        self.assertEqual(deleted["summary"]["eagle_writes"], 0)
        self.assertEqual(deleted["summary"]["create"], 0)
        self.assertEqual(len(deleted["orphans"]), 1)
        orphan = deleted["orphans"][0]
        self.assertEqual(orphan["local_id"], "f_news")
        self.assertEqual(orphan["eagle_folder_id"], mapping["f_news"])
        self.assertIn("游戏/资讯", [c["name"] for c in self.eagle.node(root_id)["children"]])
        self.assertEqual(len(self.eagle.all_nodes()), total_nodes)  # 没有删除任何 Eagle 夹
        state = self._read_state()
        self.assertEqual(len(state["folders"]), 7)
        self.assertEqual(len(state["orphans"]), 1)
        self.assertEqual(state["orphans"][0]["eagle_folder_id"], mapping["f_news"])

        # 再次确认：孤儿保持稳定，仍无写入。
        self.eagle.calls.clear()
        again = self._run(apply=True, env=True)
        self.assertTrue(again["ok"])
        self.assertEqual(self.eagle.calls, [])
        self.assertEqual(again["summary"]["orphans"], 1)
        self.assertEqual(len(self.eagle.all_nodes()), total_nodes)

        # 本地重新加回同 id 文件夹：按原 Eagle id 复活映射，不新建重复夹。
        self._write_local(local_base())
        self.eagle.calls.clear()
        revived = self._run(apply=True, env=True)
        self.assertTrue(revived["ok"], revived.get("message"))
        self.assertEqual(self.eagle.calls, [])
        self.assertEqual(revived["summary"]["orphans"], 0)
        self.assertEqual(revived["summary"]["noop"], 8)
        self.assertEqual(revived["mapping"], mapping)
        self.assertEqual(revived["orphans"], [])
        state = self._read_state()
        self.assertEqual(len(state["folders"]), 8)
        self.assertEqual(state["orphans"], [])
        self.assertEqual(len(self.eagle.all_nodes()), total_nodes)

    def test_old_deleted_root_is_recreated_without_touching_other_folders(self):
        first = self._created_mirror()
        old_mapping = first["mapping"]
        old_root = first["root_folder_id"]
        # 模拟用户手动删除了「收藏集」根：Eagle 里只留下别的根。
        self.eagle.tree = [{"id": "K", "name": "画师收集器", "children": [{"id": "KC", "name": "插画师", "children": []}]}]
        self.eagle.calls.clear()
        result = self._run(apply=True, env=True)
        self.assertTrue(result["ok"], result.get("message"))
        new_root = result["root_folder_id"]
        self.assertNotEqual(new_root, old_root)
        self.assertNotIn(new_root, old_mapping.values())
        self.assertEqual(len(self.eagle.calls), 9)
        self.assertTrue(all(path == "/api/v2/folder/create" for path, _ in self.eagle.calls))
        self.assertEqual(len(self.eagle.node("K")["children"]), 1)
        self.assertEqual(len(self.eagle.node("KC")["children"]), 0)
        self.assertEqual(len(result["mapping"]), 8)
        self.assertEqual(self._read_state()["root_folder_id"], new_root)

    def test_orphan_id_is_not_name_adopted_by_another_local_folder(self):
        first = self._created_mirror()
        mapping = first["mapping"]
        no_news = [n for n in local_base() if n["id"] != "f_news"]
        no_news.append({"id": "f_news_copy", "name": "游戏/资讯", "parent_id": "", "order": 9})
        self._write_local(no_news)
        self.eagle.calls.clear()
        result = self._run(apply=True, env=True)
        self.assertTrue(result["ok"], result.get("message"))
        actions = {f["local_id"]: f["action"] for f in result["folders"]}
        self.assertEqual(actions["f_news_copy"], "create")
        self.assertNotEqual(result["mapping"]["f_news_copy"], mapping["f_news"])
        self.assertEqual(result["summary"]["orphans"], 1)
        self.assertEqual(result["summary"]["create"], 1)
        self.assertEqual(len(self.eagle.calls), 1)
        self.assertEqual(self.eagle.calls[0][0], "/api/v2/folder/create")
        names = [c["name"] for c in self.eagle.node(first["root_folder_id"])["children"]]
        self.assertEqual(names.count("游戏/资讯"), 2)  # 旧孤儿 + 新建，未互相覆盖


if __name__ == "__main__":
    unittest.main(verbosity=2)
