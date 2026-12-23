import asyncio
import hashlib
import json
import re
import time
import unicodedata
import uuid
from pathlib import Path

from aiohttp import web, WSMsgType
from config import PROJECT, ROOT, TMUX_SOCKET, same_origin
from sessions import (
    base_command,
    list_sessions as list_agent_sessions,
    read_transcript,
    resume_command,
    transcript_stat,
    update_session_meta,
)

UPLOAD_DIR = ROOT / "uploads"
MAX_UPLOAD_BYTES = 100 * 1024 * 1024
TOOLS = {name: base_command(name) for name in ("codex", "claude", "antigravity", "qwen")}
STATE_FILE = ROOT / ".active_sessions.json"


def _load_active_sessions():
    try:
        if STATE_FILE.is_file():
            d = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                return {k: v for k, v in d.items() if k in TOOLS and isinstance(v, str)}
    except Exception:
        pass
    return {}


def _save_active_sessions():
    try:
        STATE_FILE.write_text(json.dumps(ACTIVE_SESSION_IDS, indent=2), encoding="utf-8")
    except OSError:
        pass


ACTIVE_SESSION_IDS = _load_active_sessions()
LAST_KNOWN_META = {}
BUSY_SINCE = {}
LAST_SENT_AT = {}
AGENT_META = {
    "codex": {"label": "Codex", "short": "兵", "desc": "兵部 · OpenAI Codex"},
    "claude": {"label": "Claude Code", "short": "吏", "desc": "吏部 · Anthropic Claude"},
    "antigravity": {"label": "Antigravity", "short": "工", "desc": "工部 · Gemini Agent"},
    "qwen": {"label": "本地 Qwen", "short": "户", "desc": "户部 · 本地模型"},
}
LOCKS = {name: asyncio.Lock() for name in TOOLS}

ALLOWED_KEYS = {
    "Escape": ("Escape",),
    "Enter": ("Enter",),
    "Up": ("Up",),
    "Down": ("Down",),
    "Left": ("Left",),
    "Right": ("Right",),
    "Tab": ("Tab",),
    "ShiftTab": ("BTab",),
    "CtrlC": ("C-c",),
    "CtrlD": ("C-d",),
    "r": ("r",),
    "y": ("y",),
    "n": ("n",),
    "1": ("1",),
    "2": ("2",),
    "3": ("3",),
}

PLACEHOLDER_RE = re.compile(
    r"^(?:Ask Codex to do anything|Try\s+\"|Type\s+(?:a|your)\s+message|Send a message|Message\s+\w+|输入消息).*$",
    re.I,
)
FOOTER_MARKER_RE = re.compile(
    r"(?:🔒\s*This conversation is open|"
    r"r\s+retry\s+f\s+fork|"
    r"←\s*for\s+agents|"
    r"⏵⏵\s*(?:auto|plan|accept)|"
    r"^\s*\[(?:Opus|Sonnet|Haiku|Gemini)[^\]]*\]|"
    r"^\s*(?:GPT-[\w.-]+|Qwen\S*)\s+.*·|"
    r"^\s*\?\s*for\s+shortcuts|"
    r"^\s*esc\s+to\s+(?:cancel|interrupt))",
    re.I,
)
TOOL_LEAD_RE = re.compile(
    r"^(?:Ran|Read|Edited|Updated|Created|Wrote|Deleted|Explored|Searched|Listed|Called|Calling|"
    r"Bash|Edit|Write|Glob|Grep|WebSearch|WebFetch|Task|Tool|Skill|MCP|Inspecting|Checking)\b"
    r"|^(?:⎿|✔|✓|✘|✗|⚡|🔧|▶|┌|├|│|└|\$\s)",
)
WORKED_RE = re.compile(r"^\s*(Worked for\s+[^\n]+?)\s*$")
BUSY_RE = re.compile(
    r"(?:^\s*(?:[•●○▸\u2801-\u28ff]\s*)?(?:esc\s+to\s+(?:cancel|interrupt)|ctrl\+c\s+to\s+(?:cancel|stop|interrupt))\b|"
    r"[•·]\s*esc\s+to\s+(?:cancel|interrupt)\b|"
    r"^ ?[•●○▸]\s*(?:Working|Thinking|Reasoning|Running|Streaming|Compacting|Searching)\s*[.…·(]|"
    r"^\s*[✢✳✶✻✽]\s+(?!.*?\bdone\b)(?:[^\n]{1,48}(?:…|\.\.\.|\(\d+s))|"
    r"^ ?[\u2801-\u28ff]\s+\S)",
    re.I | re.M,
)
PROMPT_WAIT_RE = re.compile(
    r"(?:Allow\s+(?:once|always|this)|Do you want to\s+(?:proceed|run|allow|make)|"
    r"Approve\s+command|Press Enter to confirm|\(y/n\)|\[Y/n\]|\[y/N\]|"
    r"Yes,\s+allow|Yes,\s+and\s+don't\s+ask)",
    re.I,
)
BANNER_NOISE_RE = re.compile(
    r"^(?:>_\s*OpenAI Codex|To get started,\s*describe a task|"
    r"/(?:init|status|permissions|model|review)\s+-|"
    r"~/Workspace/|⚠\s*Your login expires|✘\s*Auto-update failed|"
    r"Antigravity CLI\s+[\d.]+|Claude Code\s+v[\d.]+|"
    r"[\s▄▀▌▛█▝]+$)",
    re.I,
)


async def tmux(*args, data=None):
    proc = await asyncio.create_subprocess_exec(
        "tmux",
        "-L",
        TMUX_SOCKET,
        *args,
        stdin=asyncio.subprocess.PIPE if data is not None else None,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, err = await proc.communicate(data)
    return proc.returncode, out.decode(errors="replace"), err.decode(errors="replace")


def _clean_block(lines):
    # Trim leading/trailing empty lines and pure horizontal rules
    out = []
    for ln in lines:
        s = ln.strip()
        if s and re.fullmatch(r"[─━═┄┈\s]+", ln):
            continue
        out.append(ln.rstrip())
    while out and not out[0].strip():
        out.pop(0)
    while out and not out[-1].strip():
        out.pop()
    return "\n".join(out)


def _find_footer_start(lines, prompt_char):
    """Locate where the live composer / bottom status chrome starts without chopping the last reply."""
    prompt_re = re.compile(r"^\s*" + re.escape(prompt_char) + r"(?:[\s\u00a0]|$)")
    prompts = [i for i, line in enumerate(lines) if prompt_re.match(line)]

    # 1. Check if the last prompt line is actually the live bottom composer
    if prompts:
        last_p = prompts[-1]
        after = lines[last_p + 1 :]
        has_reply_after = any(re.match(r"^\s*[•●✦]\s+", l) for l in after)
        prompt_text = lines[last_p].lstrip()[1:].strip()
        is_empty_or_placeholder = (not prompt_text) or bool(PLACEHOLDER_RE.match(prompt_text))
        non_empty_after = [l for l in after if l.strip()]
        # If there is no assistant bullet after the last prompt AND either it's empty/placeholder
        # or there are only a few footer/status lines after it, then last_p is the composer.
        if not has_reply_after and (is_empty_or_placeholder or len(non_empty_after) <= 6):
            return last_p

    # 2. Otherwise (e.g., Codex locked screen or running state without bottom prompt),
    # scan upward from the bottom for footer/lock chrome markers.
    scan_limit = max(0, len(lines) - 18)
    footer_idx = len(lines)
    for i in range(len(lines) - 1, scan_limit - 1, -1):
        stripped = lines[i].strip()
        if not stripped:
            continue
        if FOOTER_MARKER_RE.search(lines[i]) or re.fullmatch(r"[─━═\s]+", lines[i]):
            footer_idx = i
        elif footer_idx < len(lines) and i >= footer_idx - 2 and re.search(
            r"Close it there and press|shortcuts|warnings|mode on|上下文|本周|Context",
            lines[i],
            re.I,
        ):
            footer_idx = i
        elif footer_idx < len(lines):
            # Stop once we hit normal conversation lines above the footer
            break
    return footer_idx


def _load_quota_cache(name):
    p = ROOT / f".quota_{name}.json"
    try:
        if not p.is_file():
            return {}
        d = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(d, dict):
            return {}
        ts = float(d.get("ts") or 0)
        if ts and (time.time() - ts) > 86400:
            return {}
        return {k: v for k, v in d.items() if isinstance(v, str) and v.strip()}
    except Exception:
        return {}


def _compact_reset_str(raw, kind="weekly"):
    if not raw:
        return None, None
    s = re.sub(r"\s+", " ", str(raw)).strip()
    # Direct MM.DD.HH format (e.g. "12.08.14") -> "12-08 14"
    m_mdh = re.match(r"^(\d{1,2})\.(\d{1,2})\.(\d{1,2})$", s)
    if m_mdh:
        mo, dy, hr = int(m_mdh.group(1)), int(m_mdh.group(2)), int(m_mdh.group(3))
        if not (1 <= mo <= 12 and 1 <= dy <= 31 and 0 <= hr <= 23):
            return None, None
        val = f"{mo:02d}-{dy:02d} {hr:02d}"
        return val, val
    # Normalize "12-08 14:40" or "12-08 14" -> weekly short "12-08 14", 5h short "14:40"
    m_dt = re.match(r"^(?:(\d{4})[-/.])?(\d{1,2})[-/.](\d{1,2})(?:\s+(\d{1,2})(?::(\d{2}))?)?$", s)
    if m_dt:
        mo, dy = int(m_dt.group(2)), int(m_dt.group(3))
        if not (1 <= mo <= 12 and 1 <= dy <= 31):
            return None, None
        md = f"{mo:02d}-{dy:02d}"
        if m_dt.group(4) is not None:
            hr = int(m_dt.group(4))
            mn = int(m_dt.group(5)) if m_dt.group(5) is not None else None
            if not (0 <= hr <= 23 and (mn is None or 0 <= mn <= 59)):
                return md, md
            if mn is not None:
                tm = f"{hr:02d}:{mn:02d}"
                full = f"{md} {tm}"
                if kind == "five_hour":
                    return full, tm
                return full, full
            val = f"{md} {hr:02d}"
            return val, val
        return md, md
    m_tm = re.match(r"^(\d{1,2}):(\d{2})$", s)
    if m_tm:
        hr, mn = int(m_tm.group(1)), int(m_tm.group(2))
        if not (0 <= hr <= 23 and 0 <= mn <= 59):
            return None, None
        t = f"{hr:02d}:{mn:02d}"
        return t, t
    return s, s


def _extract_meta(name, text, footer):
    sample = re.sub(r"\s+", " ", text)
    footer_flat = re.sub(r"\s+", " ", footer)

    def match(pattern, source):
        hits = list(re.finditer(pattern, source, re.I))
        return hits[-1].group(1).strip() if hits else None

    model = effort = None
    if name in ("codex", "qwen"):
        m = re.search(
            r"((?:GPT-[\w.-]+|Qwen[^\n·]*?(?:\s*·\s*\d+K)?))\s+(minimal|low|medium|high|xhigh|max|ultra)\s*·",
            footer_flat,
            re.I,
        )
        if m:
            model, effort = m.group(1).strip(), m.group(2).strip()
        else:
            model = match(r"(GPT-[\w.-]+|Qwen4\s+[\w.-]+(?:\s*·\s*\d+K)?)", footer_flat) or match(
                r"(GPT-[\w.-]+|Qwen4\s+[\w.-]+)", sample
            )
            effort = match(r"\b(minimal|low|medium|high|xhigh)\b", footer_flat)
    elif name == "claude":
        model = match(r"\[((?:Opus|Sonnet|Haiku)[^\]]*)\]", footer_flat) or match(
            r"((?:Opus|Sonnet|Haiku)\s+[\d.]+)", sample
        )
        effort = match(r"with\s+(\w+)\s+effort", sample)
    else:
        raw_model = match(r"\[([^\]]*Gemini[^\]]*)\]", footer_flat) or match(
            r"(Gemini\s+[\d.]+\s+\w+(?:\s*\([^)]+\))?)", sample
        )
        if raw_model:
            em = re.search(r"\((high|low|medium|minimal)\)", raw_model, re.I)
            if em:
                effort = em.group(1)
                model = re.sub(r"\s*\([^)]+\)\s*", "", raw_model).strip()
            else:
                model = raw_model

    weekly = match(r"weekly\s+(\d+%\s*(?:left|used))", footer_flat) or match(
        r"本周\s*(\d+%)", footer_flat
    )
    weekly_reset_raw = (
        match(r"本周\s*\d+%\s*\((?:(?:重置|resets?)\s*)?([^)]+)\)", footer_flat)
        or match(r"weekly\s+\d+%\s*(?:left|used)?\s*\((?:(?:重置|resets?)\s*)?([^)]+)\)", footer_flat)
        or match(r"本周\s*\d+%\s*\((?:(?:重置|resets?)\s*)?(\d{2}\.\d{2}\.\d{2}|\d{2}[-/.]\d{2}(?:\s+\d{2}(?::\d{2})?)?)", footer_flat)
    )
    context = match(r"Context\s+(\d+%\s*(?:used|left))", footer_flat) or match(
        r"上下文\s*(\d+%)", footer_flat
    )
    five_hour = match(r"5小时\s*(\d+%)", footer_flat) or match(r"5h\s+(\d+%\s*(?:left|used)?)", footer_flat)
    five_hour_reset_raw = (
        match(r"5小时\s*\d+%\s*\((?:(?:重置|resets?)\s*)?([^)]+)\)", footer_flat)
        or match(r"5h\s+\d+%\s*(?:left|used)?\s*\((?:(?:重置|resets?)\s*)?([^)]+)\)", footer_flat)
        or match(r"5小时\s*\d+%\s*\((?:(?:重置|resets?)\s*)?(\d{1,2}:\d{2})", footer_flat)
    )

    weekly_reset, weekly_reset_short = _compact_reset_str(weekly_reset_raw, "weekly")
    five_hour_reset, five_hour_reset_short = _compact_reset_str(five_hour_reset_raw, "five_hour")

    # Merge authoritative un-clipped quota cache written by CLI statusline scripts (immune to narrow tmux)
    qcache = _load_quota_cache(name)
    if qcache:
        weekly = weekly or qcache.get("weekly")
        if not weekly_reset_short:
            c_wk_full, c_wk_short = _compact_reset_str(qcache.get("weekly_reset") or qcache.get("weekly_reset_short"), "weekly")
            weekly_reset = weekly_reset or c_wk_full
            weekly_reset_short = weekly_reset_short or c_wk_short
        five_hour = five_hour or qcache.get("five_hour")
        if not five_hour_reset_short:
            c_fh_full, c_fh_short = _compact_reset_str(qcache.get("five_hour_reset") or qcache.get("five_hour_reset_short"), "five_hour")
            five_hour_reset = five_hour_reset or c_fh_full
            five_hour_reset_short = five_hour_reset_short or c_fh_short
        context = context or qcache.get("context")

    cache = LAST_KNOWN_META.setdefault(name, {})
    for k, v in (
        ("weekly_reset", weekly_reset),
        ("weekly_reset_short", weekly_reset_short),
        ("five_hour_reset", five_hour_reset),
        ("five_hour_reset_short", five_hour_reset_short),
    ):
        if v:
            cache[k] = v
    weekly_reset = weekly_reset or cache.get("weekly_reset")
    weekly_reset_short = weekly_reset_short or cache.get("weekly_reset_short")
    five_hour_reset = five_hour_reset or cache.get("five_hour_reset")
    five_hour_reset_short = five_hour_reset_short or cache.get("five_hour_reset_short")

    return {
        "model": model,
        "effort": effort,
        "weekly": weekly,
        "weekly_reset": weekly_reset,
        "weekly_reset_short": weekly_reset_short,
        "context": context,
        "five_hour": five_hour,
        "five_hour_reset": five_hour_reset,
        "five_hour_reset_short": five_hour_reset_short,
    }


def _extract_live_steps(lines, status_lines=None):
    """Parse live step checklist and current activity from the bottom of the tmux pane."""
    tail = lines[-45:]
    step_header_idx = None
    activity = None
    for i in range(len(tail) - 1, -1, -1):
        m = re.search(r"(\d+)\s*/\s*(\d+)\s*steps(?:\s*[·•]\s*(.+?))?\s*$", tail[i], re.I)
        if m:
            step_header_idx = i
            if m.group(3):
                activity = m.group(3).strip()
            break

    items = []
    if step_header_idx is not None:
        for ln in tail[step_header_idx + 1 :]:
            s = ln.strip()
            if not s:
                continue
            if re.fullmatch(r"[─━═┄┈\s]+", s) or FOOTER_MARKER_RE.search(s):
                break
            s_clean = re.sub(r"^⎿\s*", "", s).strip()
            m_it = re.match(r"^([✓✔☑●◉◐▶►○◯☐✕✗✘–—-])\s+(.+)$", s_clean)
            if not m_it:
                if items:
                    break
                continue
            glyph, title = m_it.group(1), m_it.group(2).strip()
            if glyph in ("✓", "✔", "☑"):
                st = "done"
            elif glyph in ("●", "◉", "◐", "▶", "►"):
                st = "in_progress"
            elif glyph in ("✕", "✗", "✘"):
                st = "failed"
            elif glyph in ("–", "—", "-"):
                st = "skipped"
            else:
                st = "pending"
            items.append({"title": title[:120], "status": st})

    # Also try to grab live activity line (e.g., "○ Running (...)" or "⣟ Reading file...")
    # Restrict strictly to live status lines near the footer so finished prose is never matched.
    if not activity:
        act_scan = status_lines if status_lines is not None else tail[-6:]
        for ln in reversed(act_scan):
            if not ln.strip() or re.fullmatch(r"[─━═┄┈\s]+", ln) or FOOTER_MARKER_RE.search(ln):
                continue
            m_act = re.match(
                r"^ ?[○●▸\u2801-\u28ff]+\s+((?:Running|Working|Thinking|Reasoning|Searching|Reading|Writing|Editing|Compacting|Exploring|Planning|Analyzing|Evaluating|Generating|Loading)\b.*)$",
                ln,
                re.I,
            )
            if m_act:
                act = re.sub(r"\s*\(ctrl\+o to expand\)\s*$", "", m_act.group(1), flags=re.I).strip()
                activity = act[:80]
                break

    if items:
        done = sum(1 for x in items if x["status"] == "done")
        return {"source": "plan", "activity": activity, "done": done, "total": len(items), "items": items}, activity
    return None, activity


def _build_turn_steps(messages, busy, live_steps=None, activity=None):
    """Build structured step progress for the current user turn."""
    # Slice messages after the last user turn
    last_user_idx = -1
    for i in range(len(messages) - 1, -1, -1):
        if messages[i].get("role") == "user":
            last_user_idx = i
            break
    turn_msgs = messages[last_user_idx + 1 :] if last_user_idx >= 0 else []

    # Priority 1: Live tmux checklist while busy (reflects latest state even before JSONL flush)
    if busy and live_steps and live_steps.get("items"):
        return live_steps

    # Priority 2: Explicit plan steps recorded in current turn JSONL
    plan_entry = None
    for m in reversed(turn_msgs):
        if m.get("role") == "steps" and m.get("steps"):
            plan_entry = m
            break
    if plan_entry:
        items = list(plan_entry["steps"])
        done = sum(1 for x in items if x.get("status") == "done")
        # Only surface as active progress bar when busy or not yet finished
        if busy or done < len(items):
            return {
                "source": "plan",
                "activity": activity,
                "done": done,
                "total": len(items),
                "items": items,
            }
        return None

    # Priority 3: Synthesize concise step checklist from current turn's tool calls while busy
    if not busy:
        return None
    tool_msgs = [m for m in turn_msgs if m.get("role") == "tool"]
    if not tool_msgs:
        return {
            "source": "auto",
            "activity": activity or "正在分析问题并规划步骤…",
            "done": 0,
            "total": 1,
            "items": [{"title": activity or "分析任务与准备执行", "status": "in_progress"}],
        }

    items = []
    for idx, tm in enumerate(tool_msgs[-8:]):
        tname = tm.get("tool_name") or "执行"
        title = tm.get("title") or tname
        label = title if title.startswith(tname) else f"{tname} · {title}"
        if len(label) > 68:
            label = label[:65] + "…"
        is_last = idx == len(tool_msgs[-8:]) - 1
        has_out = bool(tm.get("output") or tm.get("text"))
        if tm.get("status") == "error":
            st = "failed"
        elif is_last and not has_out:
            st = "in_progress"
        else:
            st = "done"
        items.append({"title": label, "status": st})

    # If all recorded tools already finished but agent is still busy, add active wrap-up step
    if all(x["status"] in ("done", "failed") for x in items):
        items.append({"title": activity or "整理结果并生成回复", "status": "in_progress"})

    done = sum(1 for x in items if x["status"] == "done")
    return {
        "source": "auto",
        "activity": activity,
        "done": done,
        "total": len(items),
        "items": items,
    }


def _extract_alert_and_busy(footer, tail_zone="", status_zone=""):
    bzone = status_zone or footer
    zone = tail_zone or footer
    busy = bool(BUSY_RE.search(bzone))
    busy_text = None
    alert = None

    compact_m = re.search(r"Compacting context\s*(\([^)]+\))?", bzone, re.I)
    queued = len(re.findall(r"^\s*↳\s+", bzone, re.M))
    if compact_m:
        busy = True
        dur = f" {compact_m.group(1)}" if compact_m.group(1) else ""
        qtxt = f" · 已有 {queued} 条消息排队" if queued else ""
        busy_text = f"正在压缩上下文{dur}{qtxt}"
    elif queued > 0 and re.search(r"Messages to be submitted", bzone, re.I):
        busy = True
        busy_text = f"正在执行中 · 已有 {queued} 条消息排队等待提交"

    if re.search(r"This conversation is open in another app", zone, re.I):
        alert = {
            "kind": "locked",
            "title": "会话正在另一端打开",
            "detail": "可在另一端关闭后点击「重试接管」，或切到终端查看。",
            "actions": [
                {"label": "重试接管 (r)", "key": "r", "primary": True},
                {"label": "打开终端", "tab": "terminal"},
            ],
        }
    elif (
        re.search(
            r"Settings\s+Status\s+Config|Switch\s+Model|Select\s+(?:a\s+)?model|Choose\s+(?:a\s+)?model|"
            r"Model\s+Selection|Model\s*&\s*Reasoning|Select\s+reasoning",
            zone,
            re.I,
        )
        and re.search(
            r"Esc\s+to\s+(?:cancel|close|exit)|Enter\s+to\s+(?:select|confirm)|Keyboard:\s*esc|Clear\s+search|↑.*↓",
            zone,
            re.I,
        )
    ) or re.search(r"No models match\b|Keyboard:\s*esc\s+Clear search", zone, re.I):
        alert = {
            "kind": "modal",
            "title": "终端当前停留在模型/菜单弹窗中",
            "detail": "弹窗未关闭时发送的文字会被弹窗拦截；可点「打开终端选择」，或点「退出弹窗 Esc」返回对话。",
            "actions": [
                {"label": "打开终端选择", "tab": "terminal", "primary": True},
                {"label": "退出弹窗 Esc", "key": "Escape"},
            ],
        }
    elif PROMPT_WAIT_RE.search(zone):
        alert = {
            "kind": "prompt",
            "title": "终端正在等待确认或权限选择",
            "detail": "可直接点下方快捷按钮回应，或切到终端查看完整选项。",
            "actions": [
                {"label": "确认 Enter", "key": "Enter", "primary": True},
                {"label": "↑", "key": "Up"},
                {"label": "↓", "key": "Down"},
                {"label": "取消 Esc", "key": "Escape"},
                {"label": "中断 Ctrl+C", "key": "CtrlC"},
            ],
        }
    return busy, busy_text, alert


def _summarize_tool_title(text):
    first = next((l.strip() for l in text.splitlines() if l.strip()), "工具输出")
    first = re.sub(r"^[•●✦⎿✔✓✘✗▶\s]+", "", first).strip()
    if len(first) > 64:
        first = first[:61] + "…"
    n_lines = len([l for l in text.splitlines() if l.strip()])
    return first or "工具输出", n_lines


def _char_display_width(ch):
    if ch == "\t":
        return 4
    if unicodedata.combining(ch):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def _strip_split_sidebar(lines):
    """Strip Antigravity TUI's optional left conversation-list sidebar ('... │ <chat>') by display column."""
    if not lines:
        return lines
    sample = lines[-36:]
    col_counts = {}
    for ln in sample:
        w = 0
        for ch in ln:
            if ch == "│" and w >= 20:
                col_counts[w] = col_counts.get(w, 0) + 1
            w += _char_display_width(ch)
    if not col_counts:
        return lines
    best_col, best_cnt = max(col_counts.items(), key=lambda kv: kv[1])
    if best_cnt < max(6, int(len(sample) * 0.4)):
        return lines
    out = []
    for ln in lines:
        w = 0
        cut = None
        for idx, ch in enumerate(ln):
            if ch == "│" and abs(w - best_col) <= 1:
                cut = idx + 1
                break
            w += _char_display_width(ch)
            if w > best_col + 1:
                break
        if cut is not None:
            piece = ln[cut:]
            out.append(piece[1:] if piece.startswith(" ") else piece)
        else:
            out.append(ln)
    return out


def parse_screen(name, text):
    # Normalize non-breaking spaces in prompts while keeping indentation
    lines = text.rstrip().splitlines()
    if name == "antigravity":
        lines = _strip_split_sidebar(lines)
        text = "\n".join(lines)
    prompt_char = {"codex": "›", "qwen": "›", "claude": "❯", "antigravity": ">"}[name]
    end = _find_footer_start(lines, prompt_char)
    footer_lines = lines[end:]
    footer = "\n".join(footer_lines)

    meta = _extract_meta(name, text, footer)
    pre_footer = [
        l for l in lines[max(0, end - 8) : end]
        if l.strip() and not re.fullmatch(r"[─━═┄┈\s]+", l)
    ][-4:]
    status_lines = pre_footer + footer_lines
    status_zone = "\n".join(status_lines)
    live_steps, live_activity = _extract_live_steps(lines, status_lines=status_lines)
    non_empty_lines = [l for l in lines if l.strip()]
    tail_zone = "\n".join(non_empty_lines[-24:])
    busy, busy_text, alert = _extract_alert_and_busy(footer, tail_zone, status_zone=status_zone)
    if live_steps and not busy:
        if any(it["status"] == "in_progress" for it in live_steps["items"]):
            busy = True
    if busy and not busy_text and live_activity:
        busy_text = live_activity

    prompt_re = re.compile(r"^\s*" + re.escape(prompt_char) + r"[\s\u00a0]+(.*)$")
    bullet_re = re.compile(r"^\s*[•●✦][\s\u00a0]+(.*)$")

    messages = []
    role = None
    body = []

    def finish():
        nonlocal role
        content = _clean_block(body)
        body.clear()
        if not role or not content:
            role = None
            return
        # Drop startup banner noise if it somehow leaked before real dialogue
        if role == "tool" and all(BANNER_NOISE_RE.match(l.strip()) for l in content.splitlines() if l.strip()):
            role = None
            return
        # Extract trailing "Worked for Xs" badge from assistant messages
        msg_meta = None
        if role == "assistant":
            clines = content.splitlines()
            if clines and WORKED_RE.match(clines[-1]):
                msg_meta = clines.pop().strip().replace("•", "·")
                content = "\n".join(clines).rstrip()
        if not content:
            role = None
            return
        if role == "tool":
            # Merge consecutive tool blocks into one clean collapsible card
            if messages and messages[-1]["role"] == "tool":
                messages[-1]["text"] += "\n\n" + content
                title, n_lines = _summarize_tool_title(messages[-1]["text"])
                messages[-1]["title"] = title
                messages[-1]["lines"] = n_lines
            else:
                title, n_lines = _summarize_tool_title(content)
                messages.append({"role": "tool", "title": title, "lines": n_lines, "text": content})
        else:
            entry = {"role": role, "text": content}
            if msg_meta:
                entry["meta"] = msg_meta
            messages.append(entry)
        role = None

    for raw_line in lines[:end]:
        stripped = raw_line.strip()
        if stripped and re.fullmatch(r"[─━═┄┈\s]+", raw_line):
            continue
        if role is None and (not stripped or BANNER_NOISE_RE.match(stripped)):
            continue

        pm = prompt_re.match(raw_line)
        if pm:
            ptext = pm.group(1).strip()
            if ptext and not PLACEHOLDER_RE.match(ptext):
                finish()
                role = "user"
                body.append(ptext)
            continue

        bm = bullet_re.match(raw_line)
        if bm:
            btext = bm.group(1)
            finish()
            if TOOL_LEAD_RE.match(btext.strip()):
                role = "tool"
            else:
                role = "assistant"
            body.append(btext)
            continue

        if WORKED_RE.match(raw_line) and role == "assistant":
            body.append(raw_line.strip())
            finish()
            continue

        if role == "user":
            # Blank line followed by indented/tool output means the agent started outputting
            if body and not body[-1].strip() and stripped:
                finish()
                role = "tool" if TOOL_LEAD_RE.match(stripped) else "assistant"
                body.append(raw_line[2:] if raw_line.startswith("  ") else raw_line)
            else:
                body.append(raw_line.strip() if stripped else "")
        elif role in ("assistant", "tool"):
            # Dedent Codex's 2-space hanging indent on assistant text so Markdown renders cleanly
            if role == "assistant" and raw_line.startswith("  "):
                body.append(raw_line[2:])
            else:
                body.append(raw_line)
        elif stripped and TOOL_LEAD_RE.match(stripped):
            role = "tool"
            body.append(raw_line)

    finish()

    # Check if the last non-empty line above footer looks like a waiting prompt too
    if not alert and messages:
        tail_text = messages[-1]["text"][-400:]
        if PROMPT_WAIT_RE.search(tail_text):
            _, _, alert = _extract_alert_and_busy(tail_text, tail_text)

    return {
        "name": name,
        "messages": messages,
        "model": meta["model"],
        "effort": meta["effort"],
        "weekly": meta["weekly"],
        "weekly_reset": meta["weekly_reset"],
        "weekly_reset_short": meta["weekly_reset_short"],
        "context": meta["context"],
        "five_hour": meta["five_hour"],
        "five_hour_reset": meta["five_hour_reset"],
        "five_hour_reset_short": meta["five_hour_reset_short"],
        "busy": busy,
        "busy_text": busy_text,
        "live_steps": live_steps,
        "live_activity": live_activity,
        "alert": alert,
        "project": PROJECT.name,
    }


async def _detect_active_session_from_tmux(name, tmux_snap):
    """If no active session ID is recorded yet, match the live tmux conversation to its native JSONL."""
    if not tmux_snap or not tmux_snap.get("messages"):
        return None
    user_msgs = [m["text"].strip() for m in tmux_snap["messages"] if m["role"] == "user" and m.get("text")]
    if not user_msgs:
        return None
    needle = re.sub(r"\s+", "", user_msgs[-1])[:40]
    if len(needle) < 4:
        return None
    candidates = await asyncio.to_thread(list_agent_sessions, name, 8)
    for c in candidates:
        tr = await asyncio.to_thread(read_transcript, name, c["id"], 120)
        if not tr:
            continue
        for m in reversed(tr["messages"]):
            if m["role"] == "user" and needle in re.sub(r"\s+", "", m.get("text", "")):
                ACTIVE_SESSION_IDS[name] = c["id"]
                _save_active_sessions()
                return c["id"]
    return None


async def capture_snapshot(name, limit=80):
    rc, screen, _ = await tmux("capture-pane", "-p", "-J", "-S", "-1800", "-t", name + ":")
    tmux_snap = None if rc else parse_screen(name, screen)

    sid = ACTIVE_SESSION_IDS.get(name)
    if not sid and tmux_snap is not None:
        sid = await _detect_active_session_from_tmux(name, tmux_snap)

    tr = await asyncio.to_thread(read_transcript, name, sid, limit) if sid else None

    # If tmux clearly moved to a newer conversation than cached ACTIVE_SESSION_IDS, re-sync
    if tr is not None and tmux_snap and tmux_snap.get("messages"):
        tmux_users = [m["text"].strip() for m in tmux_snap["messages"] if m["role"] == "user" and m.get("text")]
        if tmux_users:
            needle = re.sub(r"\s+", "", tmux_users[-1])[:36]
            if len(needle) >= 6:
                tr_users = [re.sub(r"\s+", "", m.get("text", "")) for m in tr["messages"] if m["role"] == "user"]
                if not any(needle in u for u in tr_users[-5:]):
                    new_sid = await _detect_active_session_from_tmux(name, tmux_snap)
                    if new_sid and new_sid != sid:
                        sid = new_sid
                        tr = await asyncio.to_thread(read_transcript, name, sid, limit)

    if tmux_snap is None and tr is None:
        return None

    if tr is not None:
        base = tmux_snap or {
            "name": name,
            "model": None,
            "effort": None,
            "weekly": None,
            "weekly_reset": None,
            "weekly_reset_short": None,
            "context": None,
            "five_hour": None,
            "five_hour_reset": None,
            "five_hour_reset_short": None,
            "busy": False,
            "live_steps": None,
            "live_activity": None,
            "alert": None,
            "project": PROJECT.name,
            "messages": [],
        }
        rm = tr.get("rate_meta") or {}
        msgs = list(tr["messages"])
        # If the agent is currently streaming a newer partial reply in tmux not yet flushed to JSONL
        if tmux_snap and tmux_snap.get("messages"):
            last_tmux = tmux_snap["messages"][-1]
            if last_tmux["role"] == "assistant" and tmux_snap.get("busy"):
                last_jsonl = next((m for m in reversed(msgs) if m["role"] == "assistant"), None)
                t_norm = re.sub(r"\s+", "", last_tmux["text"])[:40]
                j_norm = re.sub(r"\s+", "", last_jsonl["text"])[:40] if last_jsonl else ""
                if t_norm and t_norm != j_norm:
                    msgs.append({"role": "assistant", "text": last_tmux["text"], "streaming": True})
        steps_obj = _build_turn_steps(
            msgs,
            base["busy"],
            live_steps=base.get("live_steps"),
            activity=base.get("live_activity") or base.get("busy_text"),
        )
        is_busy = bool(base["busy"])
        if is_busy:
            if name not in BUSY_SINCE:
                sent_at = LAST_SENT_AT.get(name, 0)
                now_ts = time.time()
                BUSY_SINCE[name] = sent_at if (sent_at and (now_ts - sent_at) < 20) else now_ts
            busy_started_at = BUSY_SINCE[name]
        else:
            BUSY_SINCE.pop(name, None)
            busy_started_at = None
        return {
            "name": name,
            "session_id": tr["session_id"],
            "session_title": tr["session_title"],
            "source": "jsonl",
            "total_messages": tr["total_messages"],
            "truncated_count": tr["truncated_count"],
            "messages": msgs,
            "model": base["model"] or tr["model"],
            "effort": base["effort"] or tr["effort"],
            "weekly": base["weekly"] or rm.get("weekly"),
            "weekly_reset": base.get("weekly_reset") or rm.get("weekly_reset"),
            "weekly_reset_short": base.get("weekly_reset_short") or rm.get("weekly_reset_short"),
            "context": base["context"],
            "five_hour": base["five_hour"] or rm.get("five_hour"),
            "five_hour_reset": base.get("five_hour_reset") or rm.get("five_hour_reset"),
            "five_hour_reset_short": base.get("five_hour_reset_short") or rm.get("five_hour_reset_short"),
            "busy": is_busy,
            "busy_text": base.get("busy_text"),
            "busy_started_at": busy_started_at,
            "steps": steps_obj,
            "alert": base["alert"],
            "project": PROJECT.name,
        }

    is_busy = bool(tmux_snap["busy"])
    if is_busy:
        if name not in BUSY_SINCE:
            sent_at = LAST_SENT_AT.get(name, 0)
            now_ts = time.time()
            BUSY_SINCE[name] = sent_at if (sent_at and (now_ts - sent_at) < 20) else now_ts
        tmux_snap["busy_started_at"] = BUSY_SINCE[name]
    else:
        BUSY_SINCE.pop(name, None)
        tmux_snap["busy_started_at"] = None
    tmux_snap["session_id"] = None
    tmux_snap["session_title"] = None
    tmux_snap["source"] = "tmux"
    tmux_snap["total_messages"] = len(tmux_snap["messages"])
    tmux_snap["truncated_count"] = 0
    tmux_snap["steps"] = _build_turn_steps(
        tmux_snap["messages"],
        tmux_snap["busy"],
        live_steps=tmux_snap.get("live_steps"),
        activity=tmux_snap.get("live_activity") or tmux_snap.get("busy_text"),
    )
    tmux_snap.pop("live_steps", None)
    tmux_snap.pop("live_activity", None)
    return tmux_snap


async def _ensure_submitted(name, target, msg):
    """Background guard verifying the pasted text wasn't left unsubmitted in the TUI composer."""
    first_line = next((l.strip() for l in msg.splitlines() if l.strip()), "")
    needle = re.sub(r"\s+", "", first_line)[:12]
    if not needle:
        return
    prompt_ch = {"codex": "›", "qwen": "›", "claude": "❯", "antigravity": ">"}[name]
    prompt_any_re = re.compile(r"^\s*" + re.escape(prompt_ch) + r"(?:[\s\u00a0]+(.*)|\s*)$")
    is_slash = msg.lstrip().startswith("/")
    for delay in (0.25, 0.55):
        await asyncio.sleep(delay)
        probe_rc, probe_scr, _ = await tmux("capture-pane", "-p", "-J", "-S", "-20", "-t", target)
        if probe_rc:
            return
        if parse_screen(name, probe_scr).get("busy"):
            return
        if is_slash and re.search(
            r"Select\s+model|Esc\s+to\s+(?:cancel|close|exit)|Enter\s+to\s+(?:select|confirm)|↑.*↓",
            probe_scr,
            re.I,
        ):
            return
        probe_lines = probe_scr.splitlines()
        if name == "antigravity":
            probe_lines = _strip_split_sidebar(probe_lines)
        non_empty = [ln for ln in probe_lines if ln.strip()][-12:]
        last_prompt_idx = None
        last_prompt_text = ""
        for idx in range(len(non_empty) - 1, -1, -1):
            pm = prompt_any_re.match(non_empty[idx])
            if pm:
                last_prompt_idx = idx
                last_prompt_text = pm.group(1) or ""
                break
        if last_prompt_idx is None:
            return
        combined = last_prompt_text
        if last_prompt_idx + 1 < len(non_empty) and not re.fullmatch(r"[─━═┄┈\s]+", non_empty[last_prompt_idx + 1]):
            combined += non_empty[last_prompt_idx + 1]
        stuck = needle in re.sub(r"\s+", "", combined)
        if stuck:
            async with LOCKS[name]:
                if name in ("codex", "qwen") and not is_slash:
                    above = non_empty[max(0, last_prompt_idx - 3):last_prompt_idx]
                    if any(re.match(r"^\s*enter\s+insert\s*[·•]\s*esc\s+close\s*$", ln, re.I) for ln in above):
                        await tmux("send-keys", "-t", target, "Escape")
                        await asyncio.sleep(0.12)
                await tmux("send-keys", "-t", target, "Enter")
        else:
            return


async def overview(req):
    async def inspect_one(name):
        meta = AGENT_META[name]
        snap = await capture_snapshot(name)
        if snap is None:
            return {
                "id": name,
                **meta,
                "online": False,
                "busy": False,
                "model": None,
                "effort": None,
                "context": None,
                "weekly": None,
                "preview": "会话未启动，点击连接",
                "alert": None,
                "count": 0,
            }
        preview = "暂无对话消息"
        for m in reversed(snap["messages"]):
            if m["role"] in ("assistant", "user"):
                line = next((l.strip() for l in m["text"].splitlines() if l.strip()), "")
                if line:
                    prefix = "你: " if m["role"] == "user" else ""
                    preview = (prefix + line)[:72]
                    break
        return {
            "id": name,
            **meta,
            "online": True,
            "busy": snap["busy"],
            "model": snap["model"],
            "effort": snap["effort"],
            "context": snap["context"],
            "weekly": snap["weekly"],
            "preview": preview,
            "alert": snap["alert"]["kind"] if snap["alert"] else None,
            "count": len(snap["messages"]),
        }

    agents = await asyncio.gather(*(inspect_one(name) for name in TOOLS))
    return web.json_response({"agents": agents}, headers={"Cache-Control": "no-store"})


async def sessions_api(req):
    name = req.match_info["name"]
    if name not in TOOLS:
        raise web.HTTPNotFound()
    if req.method == "POST":
        if not same_origin(req):
            raise web.HTTPForbidden()
        packet = await req.json()
        sid = str(packet.get("session_id") or "").strip()
        try:
            updated = await asyncio.to_thread(
                update_session_meta,
                name,
                sid,
                title=packet.get("title") if "title" in packet else None,
                category=packet.get("category") if "category" in packet else None,
                pinned=packet.get("pinned") if "pinned" in packet else None,
                archived=packet.get("archived") if "archived" in packet else None,
            )
        except ValueError as exc:
            raise web.HTTPBadRequest(text=str(exc))
        return web.json_response({"ok": True, "meta": updated}, headers={"Cache-Control": "no-store"})
    items = await asyncio.to_thread(list_agent_sessions, name, 40)
    active_id = ACTIVE_SESSION_IDS.get(name)
    for item in items:
        item["active"] = (item["id"] == active_id)
    return web.json_response(
        {"agent": name, "active_id": active_id, "sessions": items},
        headers={"Cache-Control": "no-store"},
    )


def _safe_filename(raw):
    name = Path(str(raw or "file")).name
    # Keep CJK, alphanumeric, dot, dash, underscore; replace other chars with underscore
    name = re.sub(r"[^\w.\-\u4e00-\u9fff]+", "_", name).strip("._")
    if not name:
        name = "upload.bin"
    if len(name) > 120:
        stem = Path(name).stem[:95]
        suf = Path(name).suffix[:20]
        name = stem + suf
    return name


async def upload_api(req):
    if not same_origin(req):
        raise web.HTTPForbidden()
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    reader = await req.multipart()
    saved = []
    stamp = time.strftime("%Y%m%d_%H%M%S")
    while True:
        part = await reader.next()
        if part is None:
            break
        if part.name != "file" and not part.filename:
            continue
        orig_name = part.filename or "upload.bin"
        safe = _safe_filename(orig_name)
        mime = part.headers.get("Content-Type", "application/octet-stream")
        uniq = f"{stamp}_{uuid.uuid4().hex[:6]}_{safe}"
        dest = UPLOAD_DIR / uniq
        total = 0
        try:
            with dest.open("wb") as fh:
                while True:
                    chunk = await part.read_chunk(65536)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_UPLOAD_BYTES:
                        raise web.HTTPRequestEntityTooLarge(
                            max_size=MAX_UPLOAD_BYTES,
                            actual_size=total,
                            text="单个文件不能超过 100 MB。",
                        )
                    fh.write(chunk)
        except Exception:
            try:
                dest.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        if total == 0:
            try:
                dest.unlink(missing_ok=True)
            except OSError:
                pass
            continue
        saved.append(
            {
                "name": orig_name,
                "saved_name": uniq,
                "path": str(dest),
                "size": total,
                "mime": mime,
            }
        )
    if not saved:
        raise web.HTTPBadRequest(text="未接收到有效文件。")
    return web.json_response({"ok": True, "files": saved}, headers={"Cache-Control": "no-store"})


async def chat(req):
    name = req.match_info["name"]
    if name not in TOOLS:
        raise web.HTTPNotFound()
    target = name + ":"
    if req.method == "GET":
        try:
            limit = max(20, min(600, int(req.query.get("limit", "80"))))
        except ValueError:
            limit = 80
        snap = await capture_snapshot(name, limit=limit)
        if snap is None:
            raise web.HTTPConflict(text="会话已结束，重新连接即可。")
        return web.json_response(snap, headers={"Cache-Control": "no-store"})
    if not same_origin(req):
        raise web.HTTPForbidden()
    packet = await req.json()
    action = packet.get("action")
    async with LOCKS[name]:
        if action == "connect":
            rc, _, _ = await tmux("has-session", "-t", "=" + name)
            if rc:
                rc, _, _ = await tmux(
                    "new-session", "-d", "-x", "110", "-y", "36", "-s", name, "-c", str(PROJECT), *TOOLS[name]
                )
        elif action in ("restart", "new"):
            ACTIVE_SESSION_IDS.pop(name, None)
            _save_active_sessions()
            await tmux("kill-session", "-t", "=" + name)
            rc, _, _ = await tmux(
                "new-session", "-d", "-x", "110", "-y", "36", "-s", name, "-c", str(PROJECT), *TOOLS[name]
            )
        elif action == "resume":
            sid = str(packet.get("session_id") or "").strip()
            known = await asyncio.to_thread(list_agent_sessions, name, 80)
            match = next((s for s in known if s["id"] == sid), None)
            if not match:
                raise web.HTTPBadRequest(text="未找到对应的历史会话，请刷新列表重试。")
            try:
                cmd = resume_command(name, sid)
            except ValueError as exc:
                raise web.HTTPBadRequest(text=str(exc))
            work_dir = match.get("cwd") or str(PROJECT)
            if not Path(work_dir).is_dir():
                work_dir = str(PROJECT)
            await tmux("kill-session", "-t", "=" + name)
            rc, _, _ = await tmux(
                "new-session", "-d", "-x", "110", "-y", "36", "-s", name, "-c", work_dir, *cmd
            )
            if not rc:
                ACTIVE_SESSION_IDS[name] = sid
                _save_active_sessions()
        elif action == "send":
            try:
                from notify import note_user_activity
                note_user_activity()
            except Exception:
                pass
            msg = packet.get("text")
            if isinstance(msg, str):
                msg = msg.replace("\r\n", "\n").replace("\r", "\n")
            if (
                not isinstance(msg, str)
                or not msg.strip()
                or len(msg) > 24000
                or re.search(r"[\x00-\x08\x0b-\x1f\x7f]", msg)
            ):
                raise web.HTTPBadRequest(text="请输入不超过 24000 字的文本。")
            # Auto-revive tmux session if it exited while JSONL was still displayed
            has_rc, _, _ = await tmux("has-session", "-t", "=" + name)
            if has_rc:
                sid = ACTIVE_SESSION_IDS.get(name)
                try:
                    cmd = resume_command(name, sid) if sid else TOOLS[name]
                except ValueError:
                    cmd = TOOLS[name]
                rc_new, _, _ = await tmux(
                    "new-session", "-d", "-x", "110", "-y", "36", "-s", name, "-c", str(PROJECT), *cmd
                )
                if not rc_new:
                    await asyncio.sleep(1.5)
            # Guard against Antigravity's left sidebar stealing focus from the chat composer
            if name == "antigravity":
                p_rc, p_tail, _ = await tmux("capture-pane", "-p", "-S", "-4", "-t", target)
                if not p_rc and re.search(r"alt\+\]\s*chat", p_tail, re.I):
                    await tmux("send-keys", "-t", target, "M-]")
                    await asyncio.sleep(0.12)
            buf = "desk-" + uuid.uuid4().hex
            rc, _, _ = await tmux("load-buffer", "-b", buf, "-", data=msg.encode())
            if not rc:
                # Single-line messages don't need bracketed paste (avoids Ink/Claude swallowing Enter)
                paste_args = ["paste-buffer", "-d", "-b", buf, "-t", target]
                if "\n" in msg:
                    paste_args.insert(1, "-p")
                rc, _, _ = await tmux(*paste_args)
            if not rc:
                # Wait briefly so TUI input loop ingests pasted bytes before Enter
                await asyncio.sleep(0.14 if "\n" not in msg else 0.22)
                rc, _, _ = await tmux("send-keys", "-t", target, "Enter")
            if rc:
                await tmux("delete-buffer", "-b", buf)
            else:
                if not msg.lstrip().startswith("/"):
                    LAST_SENT_AT[name] = time.time()
                asyncio.create_task(_ensure_submitted(name, target, msg))
        elif action == "key":
            key_name = packet.get("key")
            if key_name not in ALLOWED_KEYS:
                raise web.HTTPBadRequest(text="不支持的按键")
            rc, _, _ = await tmux("send-keys", "-t", target, *ALLOWED_KEYS[key_name])
        else:
            raise web.HTTPBadRequest()
    if rc:
        raise web.HTTPConflict(text="投递未确认，请先查看终端再重试。")
    return web.json_response({"ok": True})


async def chat_ws(req):
    """Real-time WebSocket stream pushing parsed chat snapshots whenever tmux or JSONL changes."""
    name = req.match_info["name"]
    if name not in TOOLS or not same_origin(req, require_origin=True):
        raise web.HTTPForbidden()
    try:
        limit = max(20, min(600, int(req.query.get("limit", "80"))))
    except ValueError:
        limit = 80
    ws = web.WebSocketResponse(heartbeat=25, max_msg_size=65536)
    await ws.prepare(req)

    last_digest = None

    async def push_loop():
        nonlocal last_digest
        while not ws.closed:
            rc, screen, _ = await tmux("capture-pane", "-p", "-J", "-S", "-1800", "-t", name + ":")
            sid = ACTIVE_SESSION_IDS.get(name)
            tstat = await asyncio.to_thread(transcript_stat, name, sid) if sid else None
            if rc and not tstat:
                if last_digest != "__OFFLINE__":
                    last_digest = "__OFFLINE__"
                    try:
                        if not ws.closed:
                            await ws.send_json({"type": "offline", "error": "会话已结束，点击重新连接。"})
                    except (ConnectionResetError, RuntimeError):
                        break
                await asyncio.sleep(1.0)
                continue
            screen_hash = hashlib.blake2b(screen.encode(errors="ignore"), digest_size=10).hexdigest() if not rc else "no"
            digest = f"{sid or ''}:{tstat or ''}:{screen_hash}:{limit}"
            if digest != last_digest:
                last_digest = digest
                snap = await capture_snapshot(name, limit=limit)
                if snap is not None:
                    try:
                        if not ws.closed:
                            await ws.send_json({"type": "snapshot", "data": snap})
                    except (ConnectionResetError, RuntimeError):
                        break
            await asyncio.sleep(0.32)

    task = asyncio.create_task(push_loop())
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
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    return ws
