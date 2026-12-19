# -*- coding: utf-8 -*-
"""离线 mock DSH CLI：供 tools/test_dsh_classify.py 与本地联调使用（不调用任何模型）。

用法（runner 会把自己的 CLI 指向本文件并通过 stdin 喂 prompt）：
    DSH_MOCK_SCENARIO=valid python -X utf8 tools/dsh_classify_mock.py
忽略 argv；从 stdin 读取 prompt，按 prompt 中的画师/缩略图输出与真实 dsh --json 相同形状的事件流。

环境：
    DSH_MOCK_SCENARIO  valid(默认) / invalid_once / garbage_always / missing_once / fenced /
                       fail / fatal / no_final / bad_final / slow / no_tools / read_fail
    DSH_MOCK_PLAN      JSON 对象：{id: {main_tag, sub_tags, reason}}（缺省：插画师/人物插画/日系）
    DSH_MOCK_DELAY     slow 场景在输出前等待的秒数（默认 5）
    DSH_MOCK_STATE_DIR 可选：慢场景记录 PID/启动次数，便于测试断言进程树被清理
"""
import json
import os
import re
import sys
import time
import uuid


def emit(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def parse_prompt(prompt):
    artists = []
    current = None
    for line in prompt.splitlines():
        m = re.match(r"^【\d+】id：\s*(.+?)\s*$", line)
        if m:
            current = {"id": m.group(1), "thumbs": []}
            artists.append(current)
            continue
        m = re.match(r"^\s+图\d+ 路径：\s*(.+?)(?:\s+｜.*)?$", line)
        if m and current is not None:
            current["thumbs"].append(m.group(1).strip())
    return artists


def load_plan():
    raw = os.environ.get("DSH_MOCK_PLAN", "").strip()
    if not raw:
        return {}
    try:
        plan = json.loads(raw)
    except Exception:
        return {}
    return plan if isinstance(plan, dict) else {}


def item_for(aid, plan):
    val = plan.get(aid)
    if isinstance(val, dict):
        item = {"id": aid, "main_tag": "插画师", "sub_tags": ["人物插画", "日系"], "reason": "mock 判定（默认）"}
        item.update(val)
        item["id"] = aid
        return item
    if isinstance(val, str):
        return {"id": aid, "main_tag": val, "sub_tags": [], "reason": "mock 判定（plan）"}
    return {"id": aid, "main_tag": "插画师", "sub_tags": ["人物插画", "日系"], "reason": "mock 判定（默认）"}


def main():
    scenario = os.environ.get("DSH_MOCK_SCENARIO", "valid").strip() or "valid"
    prompt = sys.stdin.read()

    if scenario == "fail":
        sys.stderr.write("mock: simulated upstream failure (HTTP 502 Bad Gateway)\n")
        sys.stderr.flush()
        return 7
    if scenario == "fatal":
        sys.stderr.write('Error: MISSING_CREDENTIAL: no API key for provider route "commandcode"\n')
        sys.stderr.flush()
        return 1

    artists = parse_prompt(prompt)
    session_id = "mock-" + uuid.uuid4().hex[:12]
    emit({"type": "session", "sessionId": session_id, "cwd": os.getcwd()})
    emit({"type": "status", "phase": "turn_start", "turn": 1})

    if scenario == "slow":
        try:
            delay = float(os.environ.get("DSH_MOCK_DELAY", "5") or 5)
        except ValueError:
            delay = 5.0
        state_dir = os.environ.get("DSH_MOCK_STATE_DIR", "").strip()
        if state_dir:
            try:
                os.makedirs(state_dir, exist_ok=True)
                with open(os.path.join(state_dir, "mock_pids.txt"), "a", encoding="utf-8") as fh:
                    fh.write("%d %s\n" % (os.getpid(), time.time()))
            except OSError:
                pass
        # 分片 sleep，便于取消时尽快退出（被 taskkill 时立即结束）
        end = time.monotonic() + delay
        while time.monotonic() < end:
            time.sleep(0.05)

    if scenario == "no_final":
        emit({"type": "status", "phase": "turn_end", "turn": 1, "usage": {"inputTokens": 10, "outputTokens": 2, "totalTokens": 12}})
        return 0
    if scenario == "bad_final":
        emit({"type": "final", "sessionId": session_id, "reason": {"kind": "error", "message": "mock upstream exploded"},
              "text": ""})
        return 0

    is_repair = "上一次输出存在的问题" in prompt
    if scenario == "no_tools":
        use_tools = False
    else:
        use_tools = True
    call_no = 0
    for artist in artists:
        for path in artist["thumbs"]:
            if not use_tools:
                break
            call_no += 1
            call_id = "call-%d" % call_no
            emit({"type": "tool_call", "callId": call_id, "tool": "read_image", "input": {"file_path": path}})
            if scenario == "read_fail":
                emit({"type": "tool_result", "callId": call_id, "status": "error", "result": "mock: cannot read image"})
            else:
                emit({"type": "tool_result", "callId": call_id, "status": "completed",
                      "result": "<path>%s</path>\n<type>image</type>" % path})

    plan = load_plan()
    full = [item_for(a["id"], plan) for a in artists]
    if scenario == "invalid_once" and not is_repair:
        out = [{"id": a["id"], "main_tag": "插画师", "sub_tags": ["人物插画"],
                "reason": "mock 首次输出故意缺少画风"} for a in artists]
        text = json.dumps(out, ensure_ascii=False)
    elif scenario == "garbage_always":
        text = "抱歉，我无法按 JSON 输出，这里只是普通文本，没有数组。"
    elif scenario == "missing_once" and not is_repair and full:
        text = json.dumps(full[1:], ensure_ascii=False)
    elif scenario == "fenced":
        text = "好的，结果如下：\n```json\n" + json.dumps(full, ensure_ascii=False, indent=2) + "\n```\n希望有帮助。"
    else:
        text = json.dumps(full, ensure_ascii=False)

    emit({"type": "text", "text": text[:200]})
    emit({"type": "status", "phase": "step_end", "turn": 1, "step": 1,
          "usage": {"inputTokens": 1200 + 80 * len(artists), "outputTokens": 200 + 20 * len(artists),
                    "totalTokens": 1400 + 100 * len(artists), "cacheReadTokens": 0}})
    emit({"type": "final", "sessionId": session_id, "reason": {"kind": "completed"}, "text": text,
          "usage": {"inputTokens": 1200 + 80 * len(artists), "outputTokens": 200 + 20 * len(artists),
                    "totalTokens": 1400 + 100 * len(artists), "cacheReadTokens": 0}})
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BrokenPipeError:
        sys.exit(0)
