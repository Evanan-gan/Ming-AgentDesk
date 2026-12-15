"""Multi-Agent Imperial Cabinet Meeting Room (内阁会议) backend for Ming AgentDesk.

Runs headless isolated turns for Codex, Claude Code, Antigravity, and local LLMs
in parallel or sequential round-table mode without disturbing individual tmux sessions.
Supports dynamic member add/remove, attaching solo chat history context, live WS streaming,
and one-click task dispatch into any Agent's live solo tmux session.
"""
import asyncio
import json
import os
import re
import tempfile
import time
import uuid
from pathlib import Path

from aiohttp import web, WSMsgType
from chat import AGENT_META, LOCKS, PROJECT, ROOT, TOOLS, _ensure_submitted, tmux
from config import agent_command, same_origin
from sessions import read_transcript

GROUPS_DIR = ROOT / "groups"
GROUP_ID_RE = re.compile(r"^grp_[A-Za-z0-9_-]{6,64}$")
VALID_AGENTS = ("codex", "claude", "antigravity", "qwen")

# Live state per group_id:
#   {"tasks": set[Task], "procs": set[Process], "run": {agent: {status, started_at, duration_s, error}}, "subscribers": set[Queue]}
LIVE_GROUPS = {}


def _ensure_dir():
    GROUPS_DIR.mkdir(parents=True, exist_ok=True)


def _group_path(gid):
    if not GROUP_ID_RE.match(str(gid or "")):
        raise ValueError("无效的组会 ID")
    return GROUPS_DIR / f"{gid}.json"


def _load_group(gid):
    p = _group_path(gid)
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def _save_group(data):
    _ensure_dir()
    p = _group_path(data["id"])
    data["updated_at"] = int(time.time())
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)


def _live_slot(gid):
    slot = LIVE_GROUPS.get(gid)
    if slot is None:
        slot = {"tasks": set(), "procs": set(), "run": {}, "mode": "parallel", "subscribers": set()}
        LIVE_GROUPS[gid] = slot
    return slot


def _build_snapshot(gid):
    data = _load_group(gid)
    if data is None:
        return None
    slot = LIVE_GROUPS.get(gid) or {}
    run_map = dict(slot.get("run") or {})
    busy = any(v.get("status") in ("queued", "running") for v in run_map.values())
    steps_items = []
    for ag, st in run_map.items():
        lbl = AGENT_META[ag]["label"]
        code = st.get("status")
        if code == "done":
            dur = st.get("duration_s")
            steps_items.append({"title": f"{lbl} · 已发言" + (f" ({dur:.1f}s)" if dur else ""), "status": "done"})
        elif code == "running":
            steps_items.append({"title": f"{lbl} · 正在思考与整理观点…", "status": "in_progress"})
        elif code == "queued":
            steps_items.append({"title": f"{lbl} · 等待接力发言", "status": "pending"})
        elif code == "error":
            steps_items.append({"title": f"{lbl} · 出错: {st.get('error', '执行失败')[:40]}", "status": "failed"})
        elif code == "cancelled":
            steps_items.append({"title": f"{lbl} · 已停止", "status": "skipped"})
    steps_obj = None
    if steps_items and busy:
        done_cnt = sum(1 for x in steps_items if x["status"] == "done")
        steps_obj = {
            "source": "plan",
            "activity": "接力讨论中" if slot.get("mode") == "sequential" else "并发讨论中",
            "done": done_cnt,
            "total": len(steps_items),
            "items": steps_items,
        }
    return {
        **data,
        "busy": busy,
        "run": run_map,
        "steps": steps_obj,
    }


def _broadcast(gid):
    slot = LIVE_GROUPS.get(gid)
    if not slot or not slot["subscribers"]:
        return
    snap = _build_snapshot(gid)
    if snap is None:
        return
    dead = []
    for q in list(slot["subscribers"]):
        try:
            q.put_nowait(snap)
        except Exception:
            dead.append(q)
    for q in dead:
        slot["subscribers"].discard(q)


def _list_groups():
    _ensure_dir()
    out = []
    for p in GROUPS_DIR.glob("grp_*.json"):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        gid = d.get("id")
        if not gid:
            continue
        slot = LIVE_GROUPS.get(gid) or {}
        run_map = slot.get("run") or {}
        busy = any(v.get("status") in ("queued", "running") for v in run_map.values())
        msgs = d.get("messages") or []
        preview = "暂无发言，开始本次内阁议事"
        for m in reversed(msgs):
            txt = next((ln.strip() for ln in str(m.get("text") or "").splitlines() if ln.strip()), "")
            if txt:
                who = "你" if m.get("role") == "user" else AGENT_META.get(m.get("agent"), {}).get("label", "Agent")
                preview = f"{who}: {txt}"[:68]
                break
        out.append(
            {
                "id": gid,
                "title": d.get("title") or "未命名内阁会议",
                "members": [a for a in (d.get("members") or []) if a in VALID_AGENTS],
                "default_mode": d.get("default_mode") or "parallel",
                "count": len(msgs),
                "context_count": len(d.get("context_refs") or []),
                "updated_at": int(d.get("updated_at") or p.stat().st_mtime),
                "busy": busy,
                "preview": preview,
            }
        )
    out.sort(key=lambda x: x["updated_at"], reverse=True)
    return out


def _format_context_refs(refs):
    if not refs:
        return ""
    blocks = []
    for ref in refs[:4]:
        ag = ref.get("agent")
        sid = ref.get("session_id")
        if ag not in VALID_AGENTS or not sid:
            continue
        tr = read_transcript(ag, sid, limit=180)
        if not tr or not tr.get("messages"):
            continue
        lines = []
        for m in tr["messages"]:
            if m.get("role") not in ("user", "assistant"):
                continue
            who = "用户" if m["role"] == "user" else AGENT_META[ag]["label"]
            txt = str(m.get("text") or "").strip()
            if len(txt) > 500:
                txt = txt[:500] + "…"
            lines.append(f"[{who}]: {txt}")
        if lines:
            title = ref.get("title") or tr.get("session_title") or sid[:8]
            snippet = "\n".join(lines[-10:])
            blocks.append(f"### 来自 {AGENT_META[ag]['label']} 单聊「{title}」的近期背景\n{snippet}")
    return "\n\n".join(blocks)


def _build_agent_prompt(group_data, agent_name, mode, round_replies=None):
    my_label = AGENT_META[agent_name]["label"]
    members_desc = "、".join(AGENT_META[a]["label"] for a in group_data.get("members") or [] if a in AGENT_META)
    other_desc = "、".join(
        AGENT_META[a]["label"] for a in group_data.get("members") or [] if a in AGENT_META and a != agent_name
    ) or "无"

    parts = [
        f"你现在正在「Ming AgentDesk」的内阁会议《{group_data.get('title') or '内阁会议'}》中发言。",
        f"- 你的身份：{my_label}（{AGENT_META[agent_name]['short']}部 / {agent_name}）",
        f"- 参会成员：{members_desc}（其他参会者：{other_desc}）",
        f"- 当前项目工作区：{PROJECT}",
        "- 议事纪律：",
        "  1. 这是多 Agent 内阁会议讨论阶段（头脑风暴、方案论证、分工规划）。你可以只读查阅项目文件或上传的附件，但**不要修改代码文件、不要启动训练任务**，等主持人确认并派发到单聊后再执行。",
        "  2. 直接以你自己的视角给出清晰、有建设性的意见（可用要点/表格/方案对比），尽量精炼、避免寒暄和重复别人的废话。",
        "  3. 若其他 Agent 已经发言，请明确指出你赞同、补充或持不同意见的地方，并可建议如何将任务拆解分配给各 Agent 各自去执行。",
    ]

    ctx_block = _format_context_refs(group_data.get("context_refs") or [])
    if ctx_block:
        parts.append("\n## 已引入的单聊背景记录\n" + ctx_block)

    history = (group_data.get("messages") or [])[-28:]
    transcript_lines = []
    for m in history:
        if m.get("role") == "user":
            t_names = "、".join(AGENT_META[a]["label"] for a in (m.get("targets") or []) if a in AGENT_META)
            tag = f"主持人（点名：{t_names}）" if t_names else "主持人"
            transcript_lines.append(f"【{tag}】\n{m.get('text', '')}")
        elif m.get("role") == "assistant" and m.get("status", "done") == "done":
            who = AGENT_META.get(m.get("agent"), {}).get("label", m.get("agent") or "Agent")
            txt = str(m.get("text") or "").strip()
            if len(txt) > 2200:
                txt = txt[:2200] + "\n…（前文略）"
            transcript_lines.append(f"【{who}】\n{txt}")

    if round_replies:
        for ag, txt in round_replies:
            who = AGENT_META.get(ag, {}).get("label", ag)
            t = txt[:2200] + ("\n…（略）" if len(txt) > 2200 else "")
            transcript_lines.append(f"【{who}（本轮刚发言）】\n{t}")

    parts.append("\n## 组会聊天记录\n" + "\n\n".join(transcript_lines))
    if mode == "sequential" and round_replies:
        parts.append(f"\n现在轮到你（{my_label}）接力发言，请结合上面本轮已发言成员的观点补充、质疑或收敛方案：")
    else:
        parts.append(f"\n现在请你（{my_label}）针对主持人的最新发言发表你的看法：")

    prompt = "\n".join(parts)
    # Keep comfortably under OS ARG_MAX for agy -p=...
    if len(prompt) > 36000:
        prompt = prompt[:6000] + "\n\n…（更早会议记录已省略）…\n\n" + prompt[-28000:]
    return prompt


async def _run_single_agent(gid, agent_name, prompt, timeout_s=240):
    slot = _live_slot(gid)
    out_file = None
    stdin_bytes = None
    if agent_name in ("codex", "qwen"):
        fd, out_file = tempfile.mkstemp(prefix=f"grp_{agent_name}_", suffix=".md")
        os.close(fd)
        base = agent_command(agent_name)
        cmd = [
            *base,
            "exec",
            "--ephemeral",
            "--skip-git-repo-check",
            "-C",
            str(PROJECT),
            "-o",
            out_file,
            "-",
        ]
        stdin_bytes = prompt.encode("utf-8")
    elif agent_name == "claude":
        base = agent_command("claude")
        cmd = [
            *base,
            "-p",
            "--no-session-persistence",
            "--output-format",
            "text",
        ]
        stdin_bytes = prompt.encode("utf-8")
    elif agent_name == "antigravity":
        base = agent_command("antigravity")
        cmd = [
            *base,
            "--output-format",
            "text",
            "--disable-slash-commands",
            "--print-timeout",
            f"{timeout_s}s",
            f"-p={prompt}",
        ]
        stdin_bytes = None
    else:
        raise ValueError(f"不支持的 Agent: {agent_name}")

    env = {**os.environ, "NO_COLOR": "1", "TERM": "dumb"}
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        cwd=str(PROJECT),
        stdin=asyncio.subprocess.PIPE if stdin_bytes is not None else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=env,
        start_new_session=True,
    )
    slot["procs"].add(proc)
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(stdin_bytes), timeout=timeout_s + 15)
    except asyncio.TimeoutError:
        try:
            os.killpg(proc.pid, 9)
        except Exception:
            proc.kill()
        raise RuntimeError(f"响应超时（>{timeout_s}s）")
    except asyncio.CancelledError:
        try:
            os.killpg(proc.pid, 15)
        except Exception:
            proc.terminate()
        raise
    finally:
        slot["procs"].discard(proc)

    text = ""
    if out_file:
        try:
            if os.path.isfile(out_file):
                text = Path(out_file).read_text(encoding="utf-8", errors="replace").strip()
        finally:
            try:
                os.unlink(out_file)
            except OSError:
                pass
    if not text:
        text = stdout.decode("utf-8", errors="replace").strip()
    # Strip any leaked ANSI codes just in case
    text = re.sub(r"\x1b\[[0-9;?]*[ -/]*[@-~]", "", text).strip()
    if proc.returncode != 0 and not text:
        err = stderr.decode("utf-8", errors="replace").strip()
        err = re.sub(r"\x1b\[[0-9;?]*[ -/]*[@-~]", "", err).strip()
        raise RuntimeError(err[-240:] if err else f"进程退出码 {proc.returncode}")
    if not text:
        raise RuntimeError("返回内容为空")
    return text


async def _execute_round(gid, targets, mode):
    slot = _live_slot(gid)
    slot["mode"] = mode
    slot["run"] = {ag: {"status": "queued" if mode == "sequential" else "running", "started_at": time.time()} for ag in targets}
    _broadcast(gid)

    round_replies = []

    async def invoke_one(ag, prior_replies):
        t0 = time.time()
        slot["run"][ag] = {"status": "running", "started_at": t0}
        _broadcast(gid)
        data = _load_group(gid)
        if data is None:
            return
        prompt = await asyncio.to_thread(_build_agent_prompt, data, ag, mode, prior_replies)
        try:
            reply_text = await _run_single_agent(gid, ag, prompt)
            dur = round(time.time() - t0, 1)
            # Re-load latest file before appending so parallel finishes never overwrite each other
            latest = _load_group(gid)
            if latest is not None:
                latest.setdefault("messages", []).append(
                    {
                        "id": "m_" + uuid.uuid4().hex[:10],
                        "role": "assistant",
                        "agent": ag,
                        "text": reply_text,
                        "duration_s": dur,
                        "status": "done",
                        "ts": int(time.time()),
                    }
                )
                _save_group(latest)
            slot["run"][ag] = {"status": "done", "duration_s": dur}
            round_replies.append((ag, reply_text))
        except asyncio.CancelledError:
            slot["run"][ag] = {"status": "cancelled"}
            raise
        except Exception as exc:
            dur = round(time.time() - t0, 1)
            err_msg = str(exc).strip() or "执行失败"
            latest = _load_group(gid)
            if latest is not None:
                latest.setdefault("messages", []).append(
                    {
                        "id": "m_" + uuid.uuid4().hex[:10],
                        "role": "assistant",
                        "agent": ag,
                        "text": f"（发言失败：{err_msg}）",
                        "duration_s": dur,
                        "status": "error",
                        "ts": int(time.time()),
                    }
                )
                _save_group(latest)
            slot["run"][ag] = {"status": "error", "error": err_msg, "duration_s": dur}
        finally:
            _broadcast(gid)

    try:
        if mode == "sequential":
            for ag in targets:
                await invoke_one(ag, list(round_replies))
        else:
            await asyncio.gather(*(invoke_one(ag, None) for ag in targets), return_exceptions=False)
        if round_replies:
            try:
                from notify import notify_group_round_done
                latest_g = _load_group(gid) or {}
                asyncio.create_task(
                    notify_group_round_done(
                        latest_g.get("title") or "内阁会议",
                        targets,
                        mode,
                        list(round_replies),
                    )
                )
            except Exception:
                pass
    except asyncio.CancelledError:
        for ag, st in slot["run"].items():
            if st.get("status") in ("queued", "running"):
                st["status"] = "cancelled"
        _broadcast(gid)
    finally:
        # Clear run badge once all finished
        if not any(v.get("status") in ("queued", "running") for v in slot["run"].values()):
            slot["run"] = {}
            _broadcast(gid)


# ---------------- HTTP & WebSocket Handlers ----------------


async def groups_list_api(req):
    if req.method == "GET":
        items = await asyncio.to_thread(_list_groups)
        return web.json_response({"groups": items}, headers={"Cache-Control": "no-store"})
    if not same_origin(req):
        raise web.HTTPForbidden()
    packet = await req.json()
    title = re.sub(r"\s+", " ", str(packet.get("title") or "")).strip()[:60] or f"内阁会议 · {time.strftime('%m-%d %H:%M')}"
    raw_members = packet.get("members")
    if isinstance(raw_members, list):
        members = [a for a in raw_members if a in VALID_AGENTS]
    else:
        members = ["codex", "claude", "antigravity"]
    if not members:
        members = ["codex", "claude", "antigravity"]
    gid = f"grp_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
    now = int(time.time())
    data = {
        "id": gid,
        "title": title,
        "members": members,
        "default_mode": "parallel",
        "context_refs": [],
        "created_at": now,
        "updated_at": now,
        "messages": [],
    }
    await asyncio.to_thread(_save_group, data)
    return web.json_response({"ok": True, "group": _build_snapshot(gid)}, headers={"Cache-Control": "no-store"})


async def group_detail_api(req):
    gid = req.match_info["gid"]
    try:
        _group_path(gid)
    except ValueError as exc:
        raise web.HTTPBadRequest(text=str(exc))

    if req.method == "GET":
        snap = await asyncio.to_thread(_build_snapshot, gid)
        if snap is None:
            raise web.HTTPNotFound(text="未找到该组会")
        return web.json_response(snap, headers={"Cache-Control": "no-store"})

    if not same_origin(req):
        raise web.HTTPForbidden()

    if req.method == "DELETE":
        await _cancel_group_runs(gid)
        p = _group_path(gid)
        try:
            p.unlink(missing_ok=True)
        except OSError:
            pass
        LIVE_GROUPS.pop(gid, None)
        return web.json_response({"ok": True})

    if req.method in ("PATCH", "POST"):
        data = await asyncio.to_thread(_load_group, gid)
        if data is None:
            raise web.HTTPNotFound(text="未找到该组会")
        packet = await req.json()
        if "title" in packet:
            t = re.sub(r"\s+", " ", str(packet.get("title") or "")).strip()[:60]
            if t:
                data["title"] = t
        if "members" in packet and isinstance(packet["members"], list):
            members = []
            for a in packet["members"]:
                if a in VALID_AGENTS and a not in members:
                    members.append(a)
            if not members:
                raise web.HTTPBadRequest(text="群聊至少保留 1 位 Agent。")
            data["members"] = members
        if "default_mode" in packet and packet["default_mode"] in ("parallel", "sequential"):
            data["default_mode"] = packet["default_mode"]
        if "context_refs" in packet and isinstance(packet["context_refs"], list):
            cleaned = []
            seen = set()
            for r in packet["context_refs"][:6]:
                if not isinstance(r, dict):
                    continue
                ag = r.get("agent")
                sid = str(r.get("session_id") or "").strip()
                if ag in VALID_AGENTS and sid and (ag, sid) not in seen:
                    seen.add((ag, sid))
                    cleaned.append({"agent": ag, "session_id": sid, "title": str(r.get("title") or sid[:8])[:60]})
            data["context_refs"] = cleaned
        await asyncio.to_thread(_save_group, data)
        _broadcast(gid)
        return web.json_response({"ok": True, "group": _build_snapshot(gid)}, headers={"Cache-Control": "no-store"})

    raise web.HTTPMethodNotAllowed(req.method, ["GET", "PATCH", "DELETE"])


async def _cancel_group_runs(gid):
    slot = LIVE_GROUPS.get(gid)
    if not slot:
        return
    for proc in list(slot["procs"]):
        try:
            os.killpg(proc.pid, 15)
        except Exception:
            try:
                proc.terminate()
            except Exception:
                pass
    for t in list(slot["tasks"]):
        t.cancel()
    if slot["tasks"]:
        await asyncio.gather(*list(slot["tasks"]), return_exceptions=True)
    slot["tasks"].clear()
    slot["procs"].clear()
    slot["run"] = {}
    _broadcast(gid)


async def group_send_api(req):
    if not same_origin(req):
        raise web.HTTPForbidden()
    gid = req.match_info["gid"]
    data = await asyncio.to_thread(_load_group, gid)
    if data is None:
        raise web.HTTPNotFound(text="未找到该组会")
    slot = _live_slot(gid)
    if any(v.get("status") in ("queued", "running") for v in slot["run"].values()):
        raise web.HTTPConflict(text="当前一轮讨论尚未结束，请等待或先点击停止。")

    packet = await req.json()
    text = str(packet.get("text") or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text or len(text) > 24000:
        raise web.HTTPBadRequest(text="请输入不超过 24000 字的内容。")

    mode = packet.get("mode") if packet.get("mode") in ("parallel", "sequential") else (data.get("default_mode") or "parallel")
    raw_targets = packet.get("targets")
    if isinstance(raw_targets, list) and raw_targets:
        targets = []
        for a in raw_targets:
            if a in VALID_AGENTS and a not in targets:
                targets.append(a)
    else:
        targets = list(data.get("members") or [])
    if not targets:
        raise web.HTTPBadRequest(text="请至少选择 1 位参与回答的 Agent。")

    # Ensure any explicitly selected responder is also in the meeting's member roster
    for a in targets:
        if a not in data["members"]:
            data["members"].append(a)

    # Auto-title new untitled meeting from first user message
    if not data.get("messages") and str(data.get("title", "")).startswith(("内阁会议 · ", "组会 · ")):
        first_line = re.sub(r"\s+", " ", text.splitlines()[0]).strip()
        if first_line and not first_line.startswith("[已上传文件]"):
            data["title"] = first_line[:36] + ("…" if len(first_line) > 36 else "")

    data.setdefault("messages", []).append(
        {
            "id": "m_" + uuid.uuid4().hex[:10],
            "role": "user",
            "text": text,
            "targets": targets,
            "mode": mode,
            "ts": int(time.time()),
        }
    )
    data["default_mode"] = mode
    await asyncio.to_thread(_save_group, data)
    _broadcast(gid)

    task = asyncio.create_task(_execute_round(gid, targets, mode))
    slot["tasks"].add(task)
    task.add_done_callback(lambda t: slot["tasks"].discard(t))
    return web.json_response({"ok": True, "group": _build_snapshot(gid)}, headers={"Cache-Control": "no-store"})


async def group_stop_api(req):
    if not same_origin(req):
        raise web.HTTPForbidden()
    gid = req.match_info["gid"]
    await _cancel_group_runs(gid)
    return web.json_response({"ok": True, "group": _build_snapshot(gid)}, headers={"Cache-Control": "no-store"})


async def group_dispatch_api(req):
    """Dispatch an agreed task from the group meeting straight into an Agent's live solo tmux session."""
    if not same_origin(req):
        raise web.HTTPForbidden()
    gid = req.match_info["gid"]
    data = await asyncio.to_thread(_load_group, gid)
    if data is None:
        raise web.HTTPNotFound(text="未找到该组会")
    packet = await req.json()
    target_agent = str(packet.get("agent") or "").strip()
    task_text = str(packet.get("text") or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if target_agent not in TOOLS:
        raise web.HTTPBadRequest(text="无效的目标 Agent")
    if not task_text or len(task_text) > 24000:
        raise web.HTTPBadRequest(text="派发内容不能为空")

    target_pane = target_agent + ":"
    async with LOCKS[target_agent]:
        rc, _, _ = await tmux("has-session", "-t", "=" + target_agent)
        if rc:
            rc, _, _ = await tmux(
                "new-session", "-d", "-x", "110", "-y", "36", "-s", target_agent, "-c", str(PROJECT), *TOOLS[target_agent]
            )
            if not rc:
                await asyncio.sleep(1.2)
        if not rc:
            buf = "desk-grp-" + uuid.uuid4().hex
            rc, _, _ = await tmux("load-buffer", "-b", buf, "-", data=task_text.encode("utf-8"))
            if not rc:
                paste_args = ["paste-buffer", "-d", "-b", buf, "-t", target_pane]
                if "\n" in task_text:
                    paste_args.insert(1, "-p")
                rc, _, _ = await tmux(*paste_args)
            if not rc:
                await asyncio.sleep(0.18 if "\n" not in task_text else 0.28)
                rc, _, _ = await tmux("send-keys", "-t", target_pane, "Enter")
            if rc:
                await tmux("delete-buffer", "-b", buf)
            else:
                asyncio.create_task(_ensure_submitted(target_agent, target_pane, task_text))
    if rc:
        raise web.HTTPConflict(text=f"派发给 {AGENT_META[target_agent]['label']} 失败，请先检查其会话状态。")

    # Record a lightweight dispatch note in the group log
    data.setdefault("messages", []).append(
        {
            "id": "m_" + uuid.uuid4().hex[:10],
            "role": "system",
            "text": f"已将任务派发给 {AGENT_META[target_agent]['label']} 单聊执行",
            "agent": target_agent,
            "ts": int(time.time()),
        }
    )
    await asyncio.to_thread(_save_group, data)
    _broadcast(gid)
    return web.json_response({"ok": True, "agent": target_agent}, headers={"Cache-Control": "no-store"})


async def group_ws(req):
    gid = req.match_info["gid"]
    if not same_origin(req, require_origin=True):
        raise web.HTTPForbidden()
    snap = await asyncio.to_thread(_build_snapshot, gid)
    if snap is None:
        raise web.HTTPNotFound()
    ws = web.WebSocketResponse(heartbeat=25, max_msg_size=65536)
    await ws.prepare(req)
    slot = _live_slot(gid)
    q = asyncio.Queue(maxsize=32)
    slot["subscribers"].add(q)
    await ws.send_json({"type": "group_snapshot", "data": snap})

    async def writer():
        while not ws.closed:
            next_snap = await q.get()
            await ws.send_json({"type": "group_snapshot", "data": next_snap})

    wt = asyncio.create_task(writer())
    try:
        async for msg in ws:
            if msg.type == WSMsgType.TEXT:
                try:
                    pkt = json.loads(msg.data)
                    if pkt.get("type") == "ping":
                        await ws.send_json({"type": "pong"})
                except Exception:
                    pass
            elif msg.type in (WSMsgType.ERROR, WSMsgType.CLOSE):
                break
    finally:
        slot["subscribers"].discard(q)
        wt.cancel()
        await asyncio.gather(wt, return_exceptions=True)
    return ws
