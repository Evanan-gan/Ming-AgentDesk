"""Read-only native session indexers and full structured JSONL transcript readers
for Codex, local Qwen, Claude Code, and Antigravity.
"""
import ast
from datetime import datetime
import json
import re
import sqlite3
from pathlib import Path

from config import PROJECT, ROOT, agent_command

HOME = Path.home()
CATALOG_FILE = ROOT / ".session_catalog.json"
SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,80}$")
CATEGORIES = ("研发实验", "文档与写作", "工具与运维", "日常讨论")
NOISE_TITLE_RE = re.compile(
    r"^(?:未命名会话|Antigravity 会话 \([0-9a-f]{8}\)|exit|ROUTE_OK_\d+|请只回复\s*ROUTE_OK|"
    r"<command-name>/(?:login|model|clear)</command-name>)$",
    re.I,
)


def _load_catalog():
    try:
        if CATALOG_FILE.is_file():
            d = json.loads(CATALOG_FILE.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                return d
    except Exception:
        pass
    return {}


def update_session_meta(agent_name, session_id, title=None, category=None, pinned=None, archived=None):
    if not SESSION_ID_RE.match(str(session_id or "")):
        raise ValueError("无效的会话 ID")
    cat = _load_catalog()
    bucket = cat.setdefault(agent_name, {})
    entry = dict(bucket.get(session_id) or {})
    if title is not None:
        t = re.sub(r"\s+", " ", str(title)).strip()[:80]
        if t:
            entry["title"] = t
        else:
            entry.pop("title", None)
    if category is not None:
        if category in CATEGORIES:
            entry["category"] = category
    if pinned is not None:
        entry["pinned"] = bool(pinned)
    if archived is not None:
        entry["archived"] = bool(archived)
        if entry["archived"]:
            entry["pinned"] = False
    bucket[session_id] = entry
    tmp = CATALOG_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cat, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(CATALOG_FILE)
    _SESSION_INFO_CACHE.pop((agent_name, session_id), None)
    return entry


def _infer_category(title, cwd_name):
    text = f"{title} {cwd_name}".lower()
    if any(k in text for k in ("论文", "paper", "readme", "doc", "文档", "审稿", "修改稿", "写作")):
        return "文档与写作"
    if any(k in text for k in ("desk", "工作台", "终端", "ssh", "磁盘", "同步", "部署", "docker", "config", "skill", "setup")):
        return "工具与运维"
    if any(k in text for k in ("杂项", "chat", "闲聊", "日常", "咨询")):
        return "日常讨论"
    return "研发实验"


def _apply_catalog(agent_name, items):
    cat = _load_catalog().get(agent_name) or {}
    out = []
    for it in items:
        sid = it["id"]
        meta = cat.get(sid) if isinstance(cat.get(sid), dict) else {}
        raw_title = it.get("title") or "未命名会话"
        curated_title = meta.get("title") or raw_title
        if "archived" in meta:
            archived = bool(meta["archived"])
        else:
            archived = bool(NOISE_TITLE_RE.match(raw_title.strip()))
        pinned = bool(meta.get("pinned")) and not archived
        category = meta.get("category") if meta.get("category") in CATEGORIES else _infer_category(curated_title, it.get("cwd_name", ""))
        item = dict(it)
        item["title"] = curated_title
        item["raw_title"] = raw_title
        item["category"] = category
        item["pinned"] = pinned
        item["archived"] = archived
        out.append(item)
    out.sort(key=lambda x: (1 if x["archived"] else 0, 0 if x["pinned"] else 1, -int(x.get("updated_at") or 0)))
    return out

BOILERPLATE_MARKERS = (
    "# Session title",
    "# Options",
    "# Plan mode with options",
    "# Happier-Managed Runs",
)
SYSTEM_USER_PREFIXES = (
    "# AGENTS.md",
    "<environment_context>",
    "<permissions",
    "<INSTRUCTIONS",
    "<turn_aborted",
    "<command-message>",
    "<local-command",
    "<system-reminder>",
    "<task-notification>",
    "<user-prompt-submit-hook>",
    "<artifact-content-authored-by-others",
    "This session is being continued from a previous conversation",
)
OPTIONS_BLOCK_RE = re.compile(r"<options>\s*(.*?)\s*</options>\s*$", re.S | re.I)
OPTION_ITEM_RE = re.compile(r"<option>(.*?)</option>", re.S | re.I)

TOOL_LABELS = {
    "exec_command": "执行命令",
    "shell_command": "执行命令",
    "run_command": "执行命令",
    "Bash": "执行命令",
    "read_file": "读取文件",
    "Read": "读取文件",
    "edit_file": "编辑文件",
    "Edit": "编辑文件",
    "apply_patch": "应用补丁",
    "write_file": "写入文件",
    "Write": "写入文件",
    "search_web": "联网搜索",
    "WebSearch": "联网搜索",
    "WebFetch": "读取网页",
    "Grep": "代码搜索",
    "Glob": "查找文件",
    "update_steps": "更新步骤",
    "Task": "子代理任务",
    "Agent": "子代理任务",
    "invoke_subagent": "子代理任务",
    "manage_task": "后台任务",
}


def _strip_user_boilerplate(raw):
    if not raw:
        return ""
    text = str(raw).strip()
    text = re.sub(r"^<USER_REQUEST>\s*", "", text)
    text = re.sub(r"\s*</USER_REQUEST>.*$", "", text, flags=re.S)
    text = re.sub(r"\s*<ADDITIONAL_METADATA>.*$", "", text, flags=re.S)
    if any(m in text for m in BOILERPLATE_MARKERS):
        parts = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
        picked = []
        # Walk backwards collecting real user paragraphs after the last boilerplate marker
        for p in reversed(parts):
            if p.startswith(
                (
                    "#",
                    "- ",
                    "This title-change",
                    "The tool may be",
                    "You have a way",
                    "You must output",
                    "Always prefer",
                    "When you",
                    "A `mermaid`",
                    "A user message",
                    "Treat these",
                    "Use the current",
                    "Explicit Happier",
                    "Prefer `subagents",
                    "In a session-agent",
                    "Resolve dependent",
                    "A typed retryable",
                    "Use start-and-wait",
                    "[attachments]",
                    "[/attachments]",
                    "<options>",
                )
            ):
                if picked:
                    break
                continue
            picked.append(p)
        text = "\n\n".join(reversed(picked)) if picked else (parts[-1] if parts else "")
    return text.strip()


def _clean_title(raw, fallback="未命名会话"):
    text = _strip_user_boilerplate(raw)
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return fallback
    return text[:68] + ("…" if len(text) > 68 else "")


def _extract_options(text):
    """Extract trailing Happier <options> XML into clickable chips."""
    m = OPTIONS_BLOCK_RE.search(text)
    if not m:
        return text, []
    opts = [re.sub(r"\s+", " ", o).strip() for o in OPTION_ITEM_RE.findall(m.group(1)) if o.strip()]
    cleaned = text[: m.start()].rstrip()
    return cleaned, opts[:6]


def _tool_summary(name, args_obj):
    label = TOOL_LABELS.get(name, name or "工具调用")
    target = ""
    if isinstance(args_obj, dict):
        for k in ("toolSummary", "description", "CommandLine", "command", "cmd", "Path", "file_path", "path", "query", "pattern", "url"):
            v = args_obj.get(k)
            if isinstance(v, str) and v.strip():
                target = v.strip().splitlines()[0]
                break
        if not target and args_obj:
            k0, v0 = next(iter(args_obj.items()))
            target = f"{k0}={str(v0).splitlines()[0]}"
    elif isinstance(args_obj, str) and args_obj.strip():
        target = args_obj.strip().splitlines()[0]
    if len(target) > 72:
        target = target[:69] + "…"
    return label, target


def _clip(text, limit=6000):
    s = str(text or "").strip()
    if len(s) > limit:
        return s[:limit] + f"\n…（已截断，共 {len(s)} 字符）"
    return s


def _normalize_step_status(raw):
    s = str(raw or "").strip().lower()
    if s in ("done", "completed", "complete", "finished", "success"):
        return "done"
    if s in ("in_progress", "in-progress", "running", "active", "working"):
        return "in_progress"
    if s in ("failed", "error"):
        return "failed"
    if s in ("skipped", "cancelled", "canceled"):
        return "skipped"
    return "pending"


def _normalize_steps_list(items):
    out = []
    if isinstance(items, str):
        try:
            items = json.loads(items)
        except Exception:
            return out
    if not isinstance(items, list):
        return out
    for it in items:
        if not isinstance(it, dict):
            continue
        title = str(
            it.get("title")
            or it.get("step")
            or it.get("activeForm")
            or it.get("content")
            or it.get("subject")
            or ""
        ).strip()
        if not title:
            continue
        out.append({"title": title[:120], "status": _normalize_step_status(it.get("status"))})
    return out


def _upsert_turn_steps(messages, steps, source="plan"):
    if not steps:
        return
    # Update existing steps card in the current turn (after the latest user message)
    for i in range(len(messages) - 1, -1, -1):
        role = messages[i].get("role")
        if role == "user":
            break
        if role == "steps":
            messages[i]["steps"] = steps
            messages[i]["source"] = source
            return
    messages.append({"role": "steps", "source": source, "steps": steps})


def _format_reset_ts(ts, kind="weekly"):
    try:
        dt = datetime.fromtimestamp(float(ts))
    except Exception:
        return None, None
    full = f"{dt.month:02d}-{dt.day:02d} {dt.hour:02d}:{dt.minute:02d}"
    if kind == "five_hour":
        return full, f"{dt.hour:02d}:{dt.minute:02d}"
    return full, full


def _extract_codex_rate_limits(rl):
    meta = {}
    if not isinstance(rl, dict):
        return meta
    for key in ("primary", "secondary"):
        win = rl.get(key)
        if not isinstance(win, dict):
            continue
        wm = win.get("window_minutes")
        used = win.get("used_percent")
        resets_at = win.get("resets_at")
        if wm is None:
            continue
        try:
            wm = int(wm)
        except Exception:
            continue
        left_str = None
        if used is not None:
            try:
                left = max(0, min(100, int(round(100.0 - float(used)))))
                left_str = f"{left}% left"
            except Exception:
                pass
        if wm <= 720:
            if left_str:
                meta["five_hour"] = left_str
            if resets_at:
                full, short = _format_reset_ts(resets_at, "five_hour")
                if full:
                    meta["five_hour_reset"] = full
                    meta["five_hour_reset_short"] = short
        else:
            if left_str:
                meta["weekly"] = left_str
            if resets_at:
                full, short = _format_reset_ts(resets_at, "weekly")
                if full:
                    meta["weekly_reset"] = full
                    meta["weekly_reset_short"] = short
    return meta


def _load_codex_index_names():
    names = {}
    idx = HOME / ".codex/session_index.jsonl"
    if not idx.exists():
        return names
    try:
        for line in idx.open(encoding="utf-8", errors="ignore"):
            try:
                d = json.loads(line)
            except Exception:
                continue
            sid = d.get("id")
            tn = d.get("thread_name")
            if sid and tn:
                names[sid] = tn
    except OSError:
        pass
    return names


def _list_codex_like(provider_filter, limit=40):
    db = HOME / ".codex/state_5.sqlite"
    if not db.exists():
        return []
    index_names = _load_codex_index_names()
    items = []
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=2.0)
        try:
            q = (
                "SELECT id, name, title, first_user_message, preview, model, cwd, updated_at, rollout_path "
                "FROM threads WHERE archived = 0 AND model_provider = ? "
                "ORDER BY updated_at DESC LIMIT ?"
            )
            for row in con.execute(q, (provider_filter, limit)):
                sid, name, title, first_msg, preview, model, cwd, updated_at, rollout_path = row
                if not sid or not SESSION_ID_RE.match(sid):
                    continue
                chosen = index_names.get(sid) or name
                chosen = _clean_title(chosen if chosen else (first_msg or title or preview))
                items.append(
                    {
                        "id": sid,
                        "title": chosen,
                        "updated_at": int(updated_at or 0),
                        "cwd": cwd or str(PROJECT),
                        "cwd_name": Path(cwd).name if cwd else PROJECT.name,
                        "model": model or "",
                        "path": rollout_path or "",
                    }
                )
        finally:
            con.close()
    except sqlite3.Error:
        return []
    return items


def _parse_claude_file(path):
    ai_title = ""
    custom_title = ""
    first_user = ""
    last_prompt = ""
    cwd = ""
    try:
        st = path.stat()
        with path.open("rb") as fb:
            head_bytes = fb.read(65536)
            tail_bytes = b""
            if st.st_size > 65536:
                fb.seek(max(65536, st.st_size - 65536))
                tail_bytes = fb.read()
        chunks = head_bytes.decode("utf-8", errors="ignore").splitlines()
        if tail_bytes:
            chunks.extend(tail_bytes.decode("utf-8", errors="ignore").splitlines()[1:])
        for line in chunks:
            if not line.startswith("{"):
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            t = d.get("type")
            if not cwd and isinstance(d.get("cwd"), str):
                cwd = d["cwd"]
            if t == "custom-title" and d.get("customTitle"):
                custom_title = str(d["customTitle"])
            elif t == "ai-title" and d.get("aiTitle"):
                ai_title = str(d["aiTitle"])
            elif t == "last-prompt" and d.get("lastPrompt"):
                last_prompt = str(d["lastPrompt"])
            elif t == "user" and not first_user:
                msg = d.get("message", {}).get("content", "")
                if isinstance(msg, list):
                    msg = " ".join(b.get("text", "") for b in msg if isinstance(b, dict) and b.get("type") == "text")
                s = str(msg).strip()
                if s and not s.startswith("<"):
                    first_user = s
    except OSError:
        return None
    title = _clean_title(custom_title or ai_title or first_user or last_prompt)
    return {
        "id": path.stem,
        "title": title,
        "updated_at": int(st.st_mtime),
        "cwd": cwd or str(PROJECT),
        "cwd_name": Path(cwd).name if cwd else PROJECT.name,
        "model": "",
        "path": str(path),
    }


def _list_claude(limit=40):
    cdir = HOME / ".claude/projects"
    if not cdir.exists():
        return []
    candidates = []
    for p in cdir.iterdir():
        if not p.is_dir():
            continue
        for f in p.glob("*.jsonl"):
            if SESSION_ID_RE.match(f.stem) and f.stat().st_size > 200:
                candidates.append((f.stat().st_mtime, f))
    candidates.sort(key=lambda x: x[0], reverse=True)
    items = []
    for _, f in candidates[:limit]:
        parsed = _parse_claude_file(f)
        if parsed:
            items.append(parsed)
    return items


def _parse_agy_dir(d):
    tr_full = d / ".system_generated/logs/transcript_full.jsonl"
    tr = d / ".system_generated/logs/transcript.jsonl"
    src = tr if tr.exists() else None
    title = ""
    model = ""
    if src:
        try:
            with src.open(encoding="utf-8", errors="ignore") as f:
                for idx, line in enumerate(f):
                    if idx > 12:
                        break
                    try:
                        obj = json.loads(line)
                    except Exception:
                        continue
                    if not model and obj.get("model"):
                        model = str(obj["model"])
                    tc = str(obj.get("tool_calls") or "")
                    if not title and "change_title" in tc:
                        m = re.search(r"'title'\s*:\s*'\"?([^'\"]+)\"?'", tc)
                        if m:
                            title = m.group(1).strip()
                    if not title and obj.get("type") == "USER_INPUT":
                        content = str(obj.get("content") or "")
                        if "content" in str(obj.get("truncated_fields") or "") and tr_full.exists():
                            try:
                                with tr_full.open(encoding="utf-8", errors="ignore") as ff:
                                    for j, fline in enumerate(ff):
                                        if j == idx:
                                            content = str(json.loads(fline).get("content") or content)
                                            break
                            except Exception:
                                pass
                        cleaned = _clean_title(content, fallback="")
                        if cleaned:
                            title = cleaned
        except OSError:
            pass
    if not title:
        title = f"Antigravity 会话 ({d.name[:8]})"
    st = (tr_full if tr_full.exists() else (src or d)).stat()
    return {
        "id": d.name,
        "title": title,
        "updated_at": int(st.st_mtime),
        "cwd": str(PROJECT),
        "cwd_name": PROJECT.name,
        "model": model,
        "path": str(tr_full if tr_full.exists() else (src or "")),
    }


def _list_antigravity(limit=40):
    adir = HOME / ".gemini/antigravity-cli/brain"
    if not adir.exists():
        return []
    candidates = []
    for d in adir.iterdir():
        if not d.is_dir() or not SESSION_ID_RE.match(d.name):
            continue
        tr = d / ".system_generated/logs/transcript.jsonl"
        tr_full = d / ".system_generated/logs/transcript_full.jsonl"
        if not tr.exists():
            continue
        src = tr_full if tr_full.exists() else tr
        try:
            mtime = src.stat().st_mtime
        except OSError:
            continue
        candidates.append((mtime, d))
    candidates.sort(key=lambda x: x[0], reverse=True)
    return [_parse_agy_dir(d) for _, d in candidates[:limit]]


def list_sessions(agent_name, limit=40):
    raw_limit = max(limit, 80)
    if agent_name == "codex":
        raw = _list_codex_like("openai", limit=raw_limit)
    elif agent_name == "qwen":
        raw = _list_codex_like("qwen_server", limit=raw_limit)
    elif agent_name == "claude":
        raw = _list_claude(limit=raw_limit)
    elif agent_name == "antigravity":
        raw = _list_antigravity(limit=raw_limit)
    else:
        return []
    enriched = _apply_catalog(agent_name, raw)
    # Keep all non-archived items (up to limit) plus archived items so UI can collapse them cleanly
    active_items = [x for x in enriched if not x["archived"]][:limit]
    archived_items = [x for x in enriched if x["archived"]][:30]
    return active_items + archived_items


_SESSION_INFO_CACHE = {}


def find_session(agent_name, session_id):
    if not session_id or not SESSION_ID_RE.match(session_id):
        return None
    ckey = (agent_name, session_id)
    cached = _SESSION_INFO_CACHE.get(ckey)
    if cached and cached.get("path") and Path(cached["path"]).is_file():
        return cached
    for s in list_sessions(agent_name, limit=80):
        _SESSION_INFO_CACHE[(agent_name, s["id"])] = s
        if s["id"] == session_id:
            return s
    return None


def base_command(agent_name):
    return agent_command(agent_name)


def resume_command(agent_name, session_id):
    if not SESSION_ID_RE.match(session_id):
        raise ValueError("无效的会话 ID")
    base = base_command(agent_name)
    if agent_name in ("codex", "qwen"):
        return [*base, "resume", session_id]
    if agent_name in ("claude", "antigravity"):
        return [*base, "--resume", session_id]
    raise ValueError("未知 Agent")


# ---------------- Native Structured Transcript Readers ----------------

def _read_codex_transcript(path):
    messages = []
    tool_by_call_id = {}
    model = None
    effort = None
    rate_meta = {}
    if not path or not Path(path).is_file():
        return messages, model, effort, rate_meta

    with Path(path).open(encoding="utf-8", errors="ignore") as f:
        for line in f:
            if not line.startswith("{"):
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            t = d.get("type")
            pl = d.get("payload")
            if not isinstance(pl, dict):
                continue
            if t == "turn_context":
                if pl.get("model"):
                    model = str(pl["model"])
                if pl.get("effort"):
                    effort = str(pl["effort"])
                continue
            if t == "event_msg" and pl.get("type") == "token_count":
                rl = pl.get("rate_limits")
                extracted = _extract_codex_rate_limits(rl)
                if extracted:
                    rate_meta.update(extracted)
                continue
            if t == "event_msg" and pl.get("type") == "task_complete":
                err = pl.get("error")
                if err and not pl.get("last_agent_message"):
                    raw_msg = err.get("message") if isinstance(err, dict) else str(err)
                    err_text = str(raw_msg or "").strip()
                    try:
                        parsed_err = json.loads(err_text)
                        if isinstance(parsed_err, dict):
                            inner = parsed_err.get("error")
                            if isinstance(inner, dict) and inner.get("message"):
                                err_text = str(inner["message"]).strip()
                            elif parsed_err.get("message"):
                                err_text = str(parsed_err["message"]).strip()
                    except Exception:
                        pass
                    if err_text:
                        hint = ""
                        if "exceeds the available context size" in err_text.lower():
                            hint = "\n\n💡 提示：当前会话上下文已超出所选模型上限，可运行 `/compact` 压缩、通过 `/model` 切换更大上下文模型，或用 `/new` 开启新会话。"
                        messages.append({"role": "assistant", "text": f"⚠️ **请求失败**：`{err_text}`{hint}"})
                continue
            if t != "response_item":
                continue
            pt = pl.get("type")
            if pt == "message":
                role = pl.get("role")
                blocks = pl.get("content") or []
                parts = []
                for b in blocks:
                    if isinstance(b, dict) and isinstance(b.get("text"), str):
                        parts.append(b["text"])
                text = "\n".join(parts).strip()
                if not text:
                    continue
                if role == "user":
                    if any(text.startswith(p) for p in SYSTEM_USER_PREFIXES):
                        continue
                    cleaned = _strip_user_boilerplate(text)
                    if cleaned:
                        messages.append({"role": "user", "text": cleaned})
                elif role == "assistant":
                    cleaned, opts = _extract_options(text)
                    if cleaned:
                        entry = {"role": "assistant", "text": cleaned}
                        if opts:
                            entry["options"] = opts
                        messages.append(entry)
            elif pt == "reasoning":
                summ = pl.get("summary") or []
                txt = "\n\n".join(
                    s.get("text", "").strip() for s in summ if isinstance(s, dict) and s.get("text", "").strip()
                )
                if txt:
                    messages.append({"role": "thinking", "text": _clip(txt, 4000)})
            elif pt in ("function_call", "custom_tool_call"):
                cid = pl.get("call_id") or pl.get("id") or ""
                tname = pl.get("name") or "tool"
                raw_args = pl.get("arguments") or pl.get("input") or ""
                args_obj = raw_args
                if isinstance(raw_args, str):
                    try:
                        args_obj = json.loads(raw_args)
                    except Exception:
                        pass
                if tname == "update_plan" and isinstance(args_obj, dict):
                    steps = _normalize_steps_list(args_obj.get("plan"))
                    if steps:
                        _upsert_turn_steps(messages, steps, source="plan")
                    continue
                label, target = _tool_summary(tname, args_obj)
                arg_str = json.dumps(args_obj, ensure_ascii=False, indent=2) if isinstance(args_obj, (dict, list)) else str(args_obj)
                item = {
                    "role": "tool",
                    "tool_name": label,
                    "title": target or label,
                    "input": _clip(arg_str, 2500),
                    "output": "",
                    "status": "done",
                }
                messages.append(item)
                if cid:
                    tool_by_call_id[cid] = item
            elif pt in ("function_call_output", "custom_tool_call_output"):
                cid = pl.get("call_id") or ""
                out = pl.get("output") or ""
                if isinstance(out, list):
                    out = "\n".join(str(x.get("text", x)) if isinstance(x, dict) else str(x) for x in out)
                out_str = _clip(out, 5000)
                if cid in tool_by_call_id:
                    tool_by_call_id[cid]["output"] = out_str
                    if re.search(r"Process exited with code [1-9]|Error:|Traceback", out_str):
                        tool_by_call_id[cid]["status"] = "error"
    return messages, model, effort, rate_meta


def _read_claude_transcript(path):
    messages = []
    tool_by_id = {}
    claude_tasks = {}
    model = None
    if not path or not Path(path).is_file():
        return messages, model, None, {}

    with Path(path).open(encoding="utf-8", errors="ignore") as f:
        for line in f:
            if not line.startswith("{"):
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            t = d.get("type")
            if d.get("isCompactSummary") or d.get("isMeta") or d.get("isVisibleInTranscriptOnly"):
                continue
            msg = d.get("message")
            if not isinstance(msg, dict):
                continue
            if t == "assistant" and msg.get("model"):
                model = str(msg["model"])
            content = msg.get("content")
            if t == "user":
                if isinstance(content, str):
                    s = content.strip()
                    if s and not any(s.startswith(p) for p in SYSTEM_USER_PREFIXES):
                        cleaned = _strip_user_boilerplate(s)
                        if cleaned:
                            claude_tasks.clear()
                            messages.append({"role": "user", "text": cleaned})
                elif isinstance(content, list):
                    text_parts = []
                    for b in content:
                        if not isinstance(b, dict):
                            continue
                        bt = b.get("type")
                        if bt == "text":
                            s = str(b.get("text") or "").strip()
                            if s and not any(s.startswith(p) for p in SYSTEM_USER_PREFIXES):
                                text_parts.append(s)
                        elif bt == "tool_result":
                            tid = b.get("tool_use_id") or ""
                            rc = b.get("content") or ""
                            if isinstance(rc, list):
                                rc = "\n".join(
                                    str(x.get("text", "")) for x in rc if isinstance(x, dict) and x.get("type") == "text"
                                )
                            if tid in tool_by_id:
                                tool_by_id[tid]["output"] = _clip(rc, 5000)
                                if b.get("is_error"):
                                    tool_by_id[tid]["status"] = "error"
                    if text_parts:
                        cleaned = _strip_user_boilerplate("\n".join(text_parts))
                        if cleaned:
                            claude_tasks.clear()
                            messages.append({"role": "user", "text": cleaned})
            elif t == "assistant" and isinstance(content, list):
                for b in content:
                    if not isinstance(b, dict):
                        continue
                    bt = b.get("type")
                    if bt == "thinking":
                        th = str(b.get("thinking") or "").strip()
                        if th:
                            messages.append({"role": "thinking", "text": _clip(th, 4000)})
                    elif bt == "tool_use":
                        tid = b.get("id") or ""
                        tname = b.get("name") or "tool"
                        inp = b.get("input") or {}
                        if tname == "TodoWrite" and isinstance(inp, dict):
                            steps = _normalize_steps_list(inp.get("todos"))
                            if steps:
                                _upsert_turn_steps(messages, steps, source="plan")
                            continue
                        if tname == "TaskCreate" and isinstance(inp, dict):
                            subj = str(inp.get("subject") or inp.get("description") or "").strip()
                            if subj:
                                key = str(len(claude_tasks) + 1)
                                claude_tasks[key] = {"title": subj[:120], "status": "pending"}
                                _upsert_turn_steps(messages, list(claude_tasks.values()), source="plan")
                            continue
                        if tname == "TaskUpdate" and isinstance(inp, dict):
                            task_id = str(inp.get("taskId") or "")
                            if task_id in claude_tasks:
                                if inp.get("status"):
                                    claude_tasks[task_id]["status"] = _normalize_step_status(inp.get("status"))
                                if inp.get("subject"):
                                    claude_tasks[task_id]["title"] = str(inp["subject"])[:120]
                                _upsert_turn_steps(messages, list(claude_tasks.values()), source="plan")
                            continue
                        label, target = _tool_summary(tname, inp)
                        item = {
                            "role": "tool",
                            "tool_name": label,
                            "title": target or label,
                            "input": _clip(json.dumps(inp, ensure_ascii=False, indent=2), 2500),
                            "output": "",
                            "status": "done",
                        }
                        messages.append(item)
                        if tid:
                            tool_by_id[tid] = item
                    elif bt == "text":
                        txt = str(b.get("text") or "").strip()
                        if txt:
                            cleaned, opts = _extract_options(txt)
                            if cleaned:
                                entry = {"role": "assistant", "text": cleaned}
                                if opts:
                                    entry["options"] = opts
                                messages.append(entry)
    return messages, model, None, {}


def _read_agy_transcript(path):
    messages = []
    model = None
    if not path or not Path(path).is_file():
        return messages, model, None, {}

    pending_tools = []
    with Path(path).open(encoding="utf-8", errors="ignore") as f:
        for line in f:
            if not line.startswith("{"):
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            t = d.get("type")
            if t == "USER_INPUT":
                pending_tools.clear()
                cleaned = _strip_user_boilerplate(d.get("content") or "")
                if cleaned:
                    messages.append({"role": "user", "text": cleaned})
            elif t == "PLANNER_RESPONSE":
                pending_tools.clear()
                if d.get("model"):
                    model = str(d["model"])
                th = str(d.get("thinking") or "").strip()
                if th:
                    messages.append({"role": "thinking", "text": _clip(th, 4000)})
                raw_tcs = d.get("tool_calls")
                if raw_tcs:
                    tcs = raw_tcs
                    if isinstance(raw_tcs, str):
                        try:
                            tcs = ast.literal_eval(raw_tcs)
                        except Exception:
                            tcs = []
                    if isinstance(tcs, list):
                        for tc in tcs:
                            if not isinstance(tc, dict):
                                continue
                            tname = str(tc.get("name") or "tool")
                            args_obj = tc.get("args") or {}
                            if tname == "mcp_happier_change_title":
                                continue
                            if tname == "update_steps":
                                if isinstance(args_obj, dict):
                                    steps = _normalize_steps_list(args_obj.get("steps"))
                                    if steps:
                                        _upsert_turn_steps(messages, steps, source="plan")
                                # Consume its GENERIC response placeholder so subsequent tool outputs align
                                pending_tools.append(None)
                                continue
                            label, target = _tool_summary(tname, args_obj)
                            item = {
                                "role": "tool",
                                "tool_name": label,
                                "title": target or label,
                                "input": _clip(json.dumps(args_obj, ensure_ascii=False, indent=2), 2500),
                                "output": "",
                                "status": "done",
                            }
                            messages.append(item)
                            pending_tools.append(item)
                content = str(d.get("content") or "").strip()
                if content:
                    cleaned, opts = _extract_options(content)
                    if cleaned:
                        entry = {"role": "assistant", "text": cleaned}
                        if opts:
                            entry["options"] = opts
                        messages.append(entry)
            elif t == "GENERIC" and pending_tools:
                item = pending_tools.pop(0)
                if item is None:
                    continue
                out = str(d.get("content") or d.get("error") or "").strip()
                item["output"] = _clip(out, 5000)
                if d.get("status") == "ERROR" or d.get("error"):
                    item["status"] = "error"
    return messages, model, None, {}


_TRANSCRIPT_CACHE = {}


def read_transcript(agent_name, session_id, limit=80):
    info = find_session(agent_name, session_id)
    if not info or not info.get("path"):
        return None
    p = Path(info["path"])
    if not p.is_file():
        return None
    st = p.stat()
    ckey = (agent_name, session_id)
    cached = _TRANSCRIPT_CACHE.get(ckey)
    if cached and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
        msgs, model, effort, rate_meta = cached[2]
    else:
        if agent_name in ("codex", "qwen"):
            msgs, model, effort, rate_meta = _read_codex_transcript(p)
        elif agent_name == "claude":
            msgs, model, effort, rate_meta = _read_claude_transcript(p)
        elif agent_name == "antigravity":
            msgs, model, effort, rate_meta = _read_agy_transcript(p)
        else:
            return None
        _TRANSCRIPT_CACHE[ckey] = (st.st_mtime_ns, st.st_size, (msgs, model, effort, rate_meta))
        if len(_TRANSCRIPT_CACHE) > 12:
            _TRANSCRIPT_CACHE.pop(next(iter(_TRANSCRIPT_CACHE)))

    total = len(msgs)
    truncated = 0
    sliced = msgs
    if limit and total > limit:
        truncated = total - limit
        sliced = msgs[-limit:]
    return {
        "session_id": session_id,
        "session_title": info["title"],
        "source": "jsonl",
        "total_messages": total,
        "truncated_count": truncated,
        "messages": sliced,
        "model": model or info.get("model") or None,
        "effort": effort,
        "rate_meta": rate_meta,
        "mtime_ns": st.st_mtime_ns,
        "size": st.st_size,
    }


def transcript_stat(agent_name, session_id):
    info = find_session(agent_name, session_id)
    if not info or not info.get("path"):
        return None
    p = Path(info["path"])
    if not p.is_file():
        return None
    st = p.stat()
    return f"{st.st_mtime_ns}:{st.st_size}"
