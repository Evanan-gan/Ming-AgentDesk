"""Personal calendar + tasks for agent-desk.

Storage: data/calendar.json (atomic write, fcntl lock) so the web UI and the
desk-cal CLI (used by agents) share one source of truth.
Reminders and an optional morning brief are pushed via notify.send_notification.
"""
import asyncio
import fcntl
import json
import os
import time
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

from config import DATA_DIR, ROOT
CAL_PATH = DATA_DIR / "calendar.json"
LOCK_PATH = DATA_DIR / ".calendar.lock"
SENT_PATH = DATA_DIR / ".calendar_sent.json"
ACTIVITY_PATH = DATA_DIR / "activity.jsonl"

CATEGORIES = [
    {"id": "research", "name": "科研", "color": "#06b6d4"},
    {"id": "writing", "name": "写作", "color": "#3b82f6"},
    {"id": "meeting", "name": "会议", "color": "#6366f1"},
    {"id": "experiment", "name": "实验", "color": "#14b8a6"},
    {"id": "deadline", "name": "截稿", "color": "#8b5cf6"},
    {"id": "personal", "name": "生活", "color": "#64748b"},
]
CAT_IDS = {c["id"] for c in CATEGORIES}
REPEATS = {"none", "daily", "weekdays", "weekly", "monthly"}
DEFAULT_SETTINGS = {"briefOn": False, "briefTime": "08:00", "weekStart": 1,
                    "weeklyOn": True, "weeklyDay": 0, "weeklyTime": "21:00"}

ISO_MIN = "%Y-%m-%dT%H:%M"


def _empty():
    return {"version": 1, "events": [], "tasks": [], "settings": dict(DEFAULT_SETTINGS)}


@contextmanager
def _locked():
    DATA_DIR.mkdir(exist_ok=True)
    with open(LOCK_PATH, "a+") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def _read_unlocked():
    if not CAL_PATH.exists():
        return _empty()
    try:
        data = json.loads(CAL_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return _empty()
    data.setdefault("events", [])
    data.setdefault("tasks", [])
    data["settings"] = {**DEFAULT_SETTINGS, **(data.get("settings") or {})}
    return data


def _write_unlocked(data):
    tmp = CAL_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, CAL_PATH)


def load():
    with _locked():
        return _read_unlocked()


def mutate(fn):
    """Run fn(data) under the lock, persist, return fn's result."""
    with _locked():
        data = _read_unlocked()
        result = fn(data)
        _write_unlocked(data)
        return result


# ---------------- validation ----------------
class Invalid(ValueError):
    pass


def _parse_dt(s):
    try:
        return datetime.strptime(str(s)[:16], ISO_MIN)
    except ValueError:
        raise Invalid(f"bad datetime: {s!r}")


def _parse_d(s):
    try:
        return date.fromisoformat(str(s)[:10])
    except ValueError:
        raise Invalid(f"bad date: {s!r}")


def clean_event(raw, base=None):
    ev = dict(base or {})
    for k in ("title", "location", "notes"):
        if k in raw:
            ev[k] = str(raw[k] or "").strip()[: 2000 if k == "notes" else 200]
    if "allDay" in raw:
        ev["allDay"] = bool(raw["allDay"])
    for k in ("start", "end"):
        if k in raw:
            ev[k] = _parse_dt(raw[k]).strftime(ISO_MIN)
    if "cat" in raw:
        ev["cat"] = raw["cat"] if raw["cat"] in CAT_IDS else "research"
    if "repeat" in raw:
        ev["repeat"] = raw["repeat"] if raw["repeat"] in REPEATS else "none"
    if "until" in raw:
        ev["until"] = _parse_d(raw["until"]).isoformat() if raw["until"] else None
    if "remind" in raw:
        r = raw["remind"]
        ev["remind"] = None if r in (None, "", "none") else max(0, min(10080, int(r)))
    if "exdates" in raw and isinstance(raw["exdates"], list):
        ev["exdates"] = sorted({_parse_d(d).isoformat() for d in raw["exdates"]})[-500:]
    ev.setdefault("title", "")
    ev.setdefault("allDay", False)
    ev.setdefault("cat", "research")
    ev.setdefault("repeat", "none")
    ev.setdefault("remind", None)
    ev.setdefault("exdates", [])
    if not ev["title"]:
        raise Invalid("title required")
    if "start" not in ev:
        raise Invalid("start required")
    if not ev.get("end") or _parse_dt(ev["end"]) <= _parse_dt(ev["start"]):
        ev["end"] = (_parse_dt(ev["start"]) + (timedelta(days=1) if ev["allDay"] else timedelta(hours=1))).strftime(ISO_MIN)
    return ev


def clean_task(raw, base=None):
    t = dict(base or {})
    if "title" in raw:
        t["title"] = str(raw["title"] or "").strip()[:200]
    if "notes" in raw:
        t["notes"] = str(raw["notes"] or "").strip()[:2000]
    if "due" in raw:
        t["due"] = _parse_d(raw["due"]).isoformat() if raw["due"] else None
    if "done" in raw:
        t["done"] = bool(raw["done"])
        t["doneAt"] = time.time() if t["done"] else None
    if "cat" in raw:
        t["cat"] = raw["cat"] if raw["cat"] in CAT_IDS else "research"
    if "important" in raw:
        t["important"] = bool(raw["important"])
    t.setdefault("due", None)
    t.setdefault("done", False)
    t.setdefault("cat", "research")
    t.setdefault("important", False)
    if not t.get("title"):
        raise Invalid("title required")
    return t


def new_id():
    return uuid.uuid4().hex[:12]


def add_event(raw):
    ev = clean_event(raw)
    ev["id"] = new_id()
    ev["created"] = ev["updated"] = time.time()

    def fn(data):
        data["events"].append(ev)
        return ev
    return mutate(fn)


def add_task(raw):
    t = clean_task(raw)
    t["id"] = new_id()
    t["created"] = time.time()

    def fn(data):
        data["tasks"].append(t)
        return t
    return mutate(fn)


# ---------------- recurrence ----------------
def occurrences(ev, win_start, win_end):
    """Yield (start_dt, end_dt) of ev overlapping [win_start, win_end)."""
    s0 = _parse_dt(ev["start"])
    e0 = _parse_dt(ev["end"])
    dur = e0 - s0
    rep = ev.get("repeat") or "none"
    ex = set(ev.get("exdates") or [])
    until = _parse_d(ev["until"]) if ev.get("until") else None
    if rep == "none":
        if s0 < win_end and e0 > win_start:
            yield s0, e0
        return
    # jump close to the window
    cur = s0
    if rep in ("daily", "weekdays", "weekly") and win_start - dur > s0:
        step = 7 if rep == "weekly" else 1
        skip = ((win_start - dur - s0).days // step) * step
        cur = s0 + timedelta(days=max(0, skip))
    n = 0
    month_k = 0
    while cur < win_end and n < 1000:
        n += 1
        if until and cur.date() > until:
            break
        ok = rep != "weekdays" or cur.weekday() < 5
        if ok and cur.date().isoformat() not in ex and cur + dur > win_start:
            yield cur, cur + dur
        if rep in ("daily", "weekdays"):
            cur += timedelta(days=1)
        elif rep == "weekly":
            cur += timedelta(days=7)
        elif rep == "monthly":
            month_k += 1
            y, m = divmod(s0.month - 1 + month_k, 12)
            try:
                cur = s0.replace(year=s0.year + y, month=m + 1)
            except ValueError:  # e.g. 31st in a short month: skip that month
                continue
        else:
            break


def agenda_for(data, day_from, days):
    ws = datetime.combine(day_from, datetime.min.time())
    we = ws + timedelta(days=days)
    out = []
    for ev in data["events"]:
        for s, e in occurrences(ev, ws, we):
            out.append({"id": ev["id"], "title": ev["title"], "start": s, "end": e,
                        "allDay": ev.get("allDay"), "cat": ev.get("cat"), "location": ev.get("location", "")})
    out.sort(key=lambda o: (o["start"], not o["allDay"]))
    return out


# ---------------- reminders & brief ----------------
def _load_sent():
    try:
        return json.loads(SENT_PATH.read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def _save_sent(sent):
    cutoff = time.time() - 3 * 86400
    sent = {k: v for k, v in sent.items() if v > cutoff}
    DATA_DIR.mkdir(exist_ok=True)
    SENT_PATH.write_text(json.dumps(sent))


def _fmt_item(o):
    if o["allDay"]:
        return f"全天 {o['title']}"
    t = f"{o['start']:%H:%M}–{o['end']:%H:%M} {o['title']}"
    return t + (f" @{o['location']}" if o.get("location") else "")


async def _tick(send):
    data = load()
    now = datetime.now()
    sent = _load_sent()
    changed = False
    # event reminders
    for ev in data["events"]:
        r = ev.get("remind")
        if r is None:
            continue
        for s, _e in occurrences(ev, now - timedelta(minutes=2), now + timedelta(minutes=r + 2)):
            fire = s - timedelta(minutes=r)
            key = f"ev:{ev['id']}:{s:%Y%m%d%H%M}"
            if fire <= now < fire + timedelta(minutes=3) and key not in sent:
                when = "现在开始" if r == 0 else f"{r} 分钟后开始"
                body = f"{s:%H:%M} {when}" + (f" · {ev.get('location')}" if ev.get("location") else "")
                await send(f"日程提醒：{ev['title']}", body, key=key, force=True)
                sent[key] = time.time()
                changed = True
    # morning brief
    st = data["settings"]
    if st.get("briefOn"):
        try:
            hh, mm = map(int, str(st.get("briefTime", "08:00")).split(":"))
        except ValueError:
            hh, mm = 8, 0
        bt = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        key = f"brief:{now:%Y%m%d}"
        if bt <= now < bt + timedelta(minutes=10) and key not in sent:
            items = agenda_for(data, now.date(), 1)
            due = [t for t in data["tasks"] if not t.get("done") and t.get("due") and t["due"] <= now.date().isoformat()]
            lines = [_fmt_item(o) for o in items] or ["今天没有安排"]
            if due:
                lines.append(f"待办 {len(due)} 项：" + "；".join(t["title"] for t in due[:5]))
            try:
                import hub_core
                lines += hub_core.brief_extra()
            except Exception as exc:
                print("brief extra error:", exc, flush=True)
            await send(f"今日日程 · {now:%m月%d日}", "\n".join(lines), key=key, force=True)
            sent[key] = time.time()
            changed = True
    # weekly report
    if st.get("weeklyOn"):
        try:
            wh, wm = map(int, str(st.get("weeklyTime", "21:00")).split(":"))
        except ValueError:
            wh, wm = 21, 0
        wd = int(st.get("weeklyDay", 0))  # 0 = Sunday
        wt = now.replace(hour=wh, minute=wm, second=0, microsecond=0)
        key = f"weekly:{now:%Y%m%d}"
        if (now.weekday() + 1) % 7 == wd and wt <= now < wt + timedelta(minutes=10) and key not in sent:
            rep = weekly_report(data, now.date())
            await send(rep["title"], rep["text"], key=key, force=True)
            sent[key] = time.time()
            changed = True
    if changed:
        _save_sent(sent)


async def reminder_loop():
    from notify import send_notification
    while True:
        try:
            await _tick(send_notification)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # keep the loop alive
            print("calendar reminder error:", exc, flush=True)
        await asyncio.sleep(30)


# ---------------- activity log ----------------
def log_activity(kind, title, body=""):
    """Append one line to data/activity.jsonl (agent done, GPU job finished, ...)."""
    DATA_DIR.mkdir(exist_ok=True)
    rec = {"ts": time.time(), "kind": str(kind)[:32], "title": str(title)[:200], "body": str(body or "")[:400]}
    with _locked():
        with open(ACTIVITY_PATH, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        # keep the file bounded
        try:
            if ACTIVITY_PATH.stat().st_size > 2_000_000:
                lines = ACTIVITY_PATH.read_text(encoding="utf-8").splitlines()[-5000:]
                ACTIVITY_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
        except OSError:
            pass
    return rec


def read_activity(since_ts=0.0, limit=200):
    if not ACTIVITY_PATH.exists():
        return []
    out = []
    try:
        lines = ACTIVITY_PATH.read_text(encoding="utf-8").splitlines()[-5000:]
    except OSError:
        return []
    for ln in lines:
        try:
            r = json.loads(ln)
        except json.JSONDecodeError:
            continue
        if r.get("ts", 0) >= since_ts:
            out.append(r)
    return out[-limit:]


# ---------------- deadlines ----------------
def deadlines(data, today, horizon=90):
    ws = datetime.combine(today, datetime.min.time())
    out = []
    for o in agenda_for(data, today, horizon):
        if o["cat"] == "deadline":
            out.append({"id": o["id"], "title": o["title"], "date": o["start"].date().isoformat(),
                        "days": (o["start"].date() - today).days})
    return out


# ---------------- weekly report ----------------
def weekly_report(data, end_day):
    """Summary of the 7 days ending on end_day (inclusive) + what is coming next."""
    start = end_day - timedelta(days=6)
    ws = datetime.combine(start, datetime.min.time())
    we = datetime.combine(end_day + timedelta(days=1), datetime.min.time())
    names = {c["id"]: c["name"] for c in CATEGORIES}
    hours = {}
    n_events = 0
    for o in agenda_for(data, start, 7):
        n_events += 1
        if o["allDay"]:
            continue
        h = (min(o["end"], we) - max(o["start"], ws)).total_seconds() / 3600
        hours[o["cat"]] = hours.get(o["cat"], 0) + max(0.0, h)
    done = [t for t in data["tasks"] if t.get("done") and t.get("doneAt") and ws.timestamp() <= t["doneAt"] < we.timestamp()]
    open_tasks = [t for t in data["tasks"] if not t.get("done")]
    overdue = [t for t in open_tasks if t.get("due") and t["due"] < end_day.isoformat()]
    acts = read_activity(ws.timestamp(), 5000)
    acts = [a for a in acts if a["ts"] < we.timestamp()]
    kinds = {}
    for a in acts:
        kinds[a["kind"]] = kinds.get(a["kind"], 0) + 1
    upcoming = agenda_for(data, end_day + timedelta(days=1), 7)
    dls = deadlines(data, end_day + timedelta(days=1), 21)

    total_h = sum(hours.values())
    lines = [f"{start:%m/%d}–{end_day:%m/%d} 共 {n_events} 项日程，已排 {total_h:.1f} 小时"]
    if hours:
        lines.append("时间分布：" + "，".join(f"{names.get(k, k)} {v:.1f}h" for k, v in sorted(hours.items(), key=lambda kv: -kv[1])))
    lines.append(f"待办：完成 {len(done)} 项，未完成 {len(open_tasks)} 项" + (f"（逾期 {len(overdue)}）" if overdue else ""))
    if done:
        lines.append("已完成：" + "；".join(t["title"] for t in done[:8]))
    if acts:
        kind_names = {"agent": "Agent 完成", "group": "内阁会议轮次", "gpu": "GPU 任务", "log": "记录"}
        lines.append("工作台动态：" + "，".join(f"{kind_names.get(k, k)} {v}" for k, v in kinds.items()))
    if dls:
        lines.append("截稿：" + "；".join(f"{d['title']}（{d['days'] + 1} 天后）" for d in dls[:5]))
    if upcoming:
        lines.append(f"下周 {len(upcoming)} 项安排：" + "；".join(f"{o['start']:%m/%d} {o['title']}" for o in upcoming[:6]))
    return {
        "title": f"本周周报 · {start:%m/%d}–{end_day:%m/%d}",
        "text": "\n".join(lines),
        "stats": {"events": n_events, "hours": round(total_h, 1), "byCat": {k: round(v, 1) for k, v in hours.items()},
                  "done": len(done), "open": len(open_tasks), "overdue": len(overdue), "activity": kinds},
    }


# ---------------- chat codewords ----------------
CODEWORDS = ("#导师周报", "＃导师周报", "#日程", "＃日程", "#待办", "＃待办", "#周报", "＃周报")


def expand_codeword(msg):
    """Turn '#日程 明天下午三点组会' into a full instruction for the agent. None if not a codeword."""
    head = msg.lstrip()
    hit = next((c for c in CODEWORDS if head.startswith(c)), None)
    if not hit:
        return None
    body = head[len(hit):].strip(" ：:，,")
    kind = hit.lstrip("#＃")
    now = datetime.now()
    ctx = f"现在是 {now:%Y-%m-%d} 周{'一二三四五六日'[now.weekday()]} {now:%H:%M}（新加坡时间）"
    rules = ("用命令 desk-cal 操作我的日历（不熟悉先运行 desk-cal -h）。直接执行，不要追问；"
             "时间说得模糊就按常理补全（上午=09:00，下午=14:00，晚上=20:00，默认 1 小时，默认 --remind 15；"
             "会/组会/讨论 用 --cat meeting，截稿/DDL 用 --allday --cat deadline，实验/跑 用 --cat experiment，写/改稿 用 --cat writing）。"
             "做完只回一句话说明结果。")
    if kind == "日程":
        req = body or "列出未来 7 天的日程和待办（desk-cal agenda），用三五行总结要点。"
    elif kind == "待办":
        req = f"添加待办（desk-cal task，有日期就加 --due，说重要就加 --important）：{body}" if body else "列出所有未完成待办（desk-cal tasks）。"
    elif kind == "导师周报":
        req = ("运行 desk-cal report 拿到本周素材，结合我近期的实验记录，写一封发给导师的英文周报邮件："
               "Subject 一行，正文分 Progress / Ongoing / Next week / Issues 四段，每段 2–4 条要点，数字照抄素材不要编，语气简洁专业。"
               "只输出邮件正文供我复制，不要发送。" + (f" 补充：{body}" if body else ""))
        return f"【日程助理】{ctx}。\n请求：{req}"
    else:
        req = "运行 desk-cal weekly，把本周周报转述给我，并给出下周最该优先的 3 件事。" + (f" 补充：{body}" if body else "")
    return f"【日程助理】{ctx}。{rules}\n请求：{req}"
