"""Assistant hub — background scheduler + HTTP API.

Scheduling rules (keep the desk snappy):
  * HTTP handlers only read caches; they never SSH or hit the network.
  * One scheduler task; each job is single-flight, has a timeout, and failures are isolated.
  * Remote scans are read-only and run under `nice -n 19 ionice -c3` on the server.
"""
import asyncio
import json
import time
from datetime import date, datetime
from pathlib import Path

from aiohttp import ClientSession, ClientTimeout, web

import calendar_store as cs
import hub_core as hc
from config import HUB_HOSTS, same_origin

ROOT = Path(__file__).resolve().parent
SCAN_SCRIPT = (ROOT / "hub_remote_scan.py").read_bytes()
LINUX_PY = "nice -n 19 ionice -c3 python3 -"
# Configured via DESK_HUB_HOSTS in .env: { "node-name": [["ssh-alias"], "python3 -"] }
HOST_CFG = {
    k: (tuple(v[0]) if isinstance(v, (list, tuple)) and len(v) >= 2 else (k,),
        v[1] if isinstance(v, (list, tuple)) and len(v) >= 2 else LINUX_PY)
    for k, v in (HUB_HOSTS or {}).items()
}
HOSTS = list(HOST_CFG)
NO_STORE = {"Cache-Control": "no-store"}
STATUS_CN = {"running": "运行中", "stalled": "可能卡住", "waiting": "等待中", "done": "已完成", "failed": "失败", "stopped": "已停止", "idle": "空闲"}


def _json(data, status=200):
    return web.json_response(data, status=status, headers=NO_STORE)


async def _notify(title, body, key):
    try:
        from notify import send_notification
        await send_notification(title, body, key=key)
    except Exception as exc:
        print("hub notify error:", exc, flush=True)


# ---------------- jobs ----------------
async def _scan_host(host):
    aliases, cmd = HOST_CFG[host]
    last = None
    for alias in aliases:
        r = await _scan_alias(alias, cmd)
        if r.get("ok"):
            if alias != host:
                r["via"] = alias
            return r
        last = r
    return last


async def _scan_alias(host, remote_cmd):
    t0 = time.time()
    proc = await asyncio.create_subprocess_exec(
        "ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "-o", "ServerAliveInterval=10", "-o", "LogLevel=ERROR",
        host, remote_cmd,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(SCAN_SCRIPT), timeout=75)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        return {"ok": False, "err": "扫描超时", "ts": time.time()}
    line = next((l for l in out.decode(errors="replace").splitlines() if l.startswith("{")), None)
    if not line:
        msg = next((l for l in reversed(err.decode(errors="replace").splitlines())
                    if l.strip() and "post-quantum" not in l and "store now" not in l and "openssh.com" not in l and "upgraded" not in l), "无输出")
        return {"ok": False, "err": msg[:200], "ts": time.time()}
    d = json.loads(line)
    d["took"] = round(time.time() - t0, 1)
    return d


async def job_experiments():
    prev = hc.load_experiments()
    results = await asyncio.gather(*(_scan_host(h) for h in HOSTS), return_exceptions=True)
    hosts = {}
    for h, r in zip(HOSTS, results):
        if isinstance(r, Exception):
            r = {"ok": False, "err": str(r)[:200], "ts": time.time()}
        if not r.get("ok") and prev.get("hosts", {}).get(h, {}).get("experiments"):
            # keep last good list, flag the host as stale
            keep = prev["hosts"][h]
            r = {**keep, "ok": False, "err": r.get("err"), "staleSince": keep.get("staleSince") or time.time()}
        hosts[h] = r
    snap = {"hosts": hosts, "updated": time.time()}
    await asyncio.to_thread(hc._write, hc.F_EXP, snap)
    # transitions → notifications (skip on first ever scan)
    if not prev.get("updated"):
        return
    old = {(h, e["path"]): e["status"] for h, v in prev.get("hosts", {}).items() for e in v.get("experiments", [])}
    for h, v in hosts.items():
        if not v.get("ok"):
            continue
        for e in v.get("experiments", []):
            o = old.get((h, e["path"]))
            n = e["status"]
            if o is None or o == n:
                continue
            st = e.get("state") or {}
            prog = (f"，{st['done']}" + (f"/{st['total']}" if st.get("total") else "") + " 完成") if "done" in st else ""
            if o in ("running", "stalled", "waiting") and n in ("done", "failed", "stopped"):
                await _notify(f"实验{STATUS_CN[n]} · {e['name']}", f"{h}{prog}", key=f"gpu-exp:{h}:{e['name']}:{n}")
            elif o == "running" and n == "stalled":
                await _notify(f"实验可能卡住 · {e['name']}", f"{h}：进程在、占着 GPU，但 2 小时没写文件", key=f"gpu-exp:{h}:{e['name']}:stalled")


ARXIV_URL = "https://export.arxiv.org/api/query"


async def job_literature():
    params = {"search_query": hc.ARXIV_QUERY, "sortBy": "submittedDate", "sortOrder": "descending", "max_results": "60"}
    async with ClientSession(timeout=ClientTimeout(total=40), headers={"User-Agent": "agent-desk-literature/1.0"}) as s:
        async with s.get(ARXIV_URL, params=params) as r:
            if r.status != 200:
                raise RuntimeError(f"arXiv HTTP {r.status}")
            xml = await r.text()
    items = await asyncio.to_thread(hc.parse_arxiv, xml)
    await asyncio.to_thread(hc.lit_merge, items)


async def job_digest():
    away = await asyncio.to_thread(hc.away_status)
    items = await asyncio.to_thread(hc.digest_take, not away["away"])
    if not items:
        return
    lines = [f"{datetime.fromtimestamp(i['ts']):%H:%M} {i['title']}" for i in items[-12:]]
    more = f"\n…另有 {len(items) - 12} 条" if len(items) > 12 else ""
    try:
        from notify import send_notification
        await send_notification(f"外出汇总 · {len(items)} 条", "\n".join(lines) + more, key=f"digest:{int(time.time())}", force=True)
    except Exception as exc:
        print("digest error:", exc, flush=True)


class Job:
    def __init__(self, name, every, fn, timeout, first_delay=5):
        self.name, self.every, self.fn, self.timeout = name, every, fn, timeout
        self.next = time.time() + first_delay
        self.running = False
        self.last_ok = None
        self.last_err = None
        self.last_run = None

    async def run(self):
        self.running = True
        self.last_run = time.time()
        try:
            await asyncio.wait_for(self.fn(), timeout=self.timeout)
            self.last_ok, self.last_err = time.time(), None
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self.last_err = f"{type(exc).__name__}: {exc}"[:200]
            print(f"hub job {self.name} failed:", self.last_err, flush=True)
        finally:
            self.running = False
            self.next = time.time() + self.every


JOBS = {
    "experiments": Job("experiments", 180, job_experiments, 120, first_delay=8),
    "literature": Job("literature", 48 * 3600, job_literature, 60, first_delay=60),
    "digest": Job("digest", 300, job_digest, 30, first_delay=30),
}


def _resume_schedule():
    """Don't refetch literature on every restart: continue from the last successful fetch."""
    fetched = (hc._read(hc.F_LIT, {}) or {}).get("fetched")
    if fetched:
        j = JOBS["literature"]
        j.next = max(time.time() + 60, fetched + j.every)
        j.last_ok = fetched


async def hub_loop():
    _resume_schedule()
    tasks = set()
    while True:
        now = time.time()
        for j in JOBS.values():
            if not j.running and now >= j.next:
                t = asyncio.create_task(j.run())
                tasks.add(t)
                t.add_done_callback(tasks.discard)
        await asyncio.sleep(3)


def kick(name):
    j = JOBS.get(name)
    if j and not j.running:
        j.next = 0


# ---------------- hooks used by notify / chat ----------------
async def on_agent_reply(agent, label, session, text, options):
    """Called by the notify watcher when an agent finishes a turn. Returns the inbox item if it's a decision."""
    item = await asyncio.to_thread(hc.inbox_add, agent, label, session, text, options)
    if not item:  # the agent moved on without asking: older open questions are stale
        await asyncio.to_thread(hc.inbox_close_agent, agent, "superseded")
    return item


async def on_agent_alert(agent, label, title, detail):
    return await asyncio.to_thread(hc.inbox_add, agent, label, "", detail or title, None, "alert", f"{title}：{detail}"[:300])


def on_user_message(agent):
    try:
        hc.inbox_close_agent(agent, "answered")
    except Exception:
        pass


def should_buffer(key, title):
    """Away mode: fold routine 'done' pushes into a 2-hourly digest; never hold decisions or reminders."""
    k = key or ""
    if not (k.startswith("gpu-exp:") or (k.startswith("agent:") and title.startswith("任务完成"))):
        return False
    try:
        return hc.away_status()["away"]
    except Exception:
        return False


# ---------------- HTTP ----------------
async def _body(req):
    if not same_origin(req):
        raise web.HTTPForbidden()
    try:
        b = await req.json()
    except Exception:
        b = {}
    return b if isinstance(b, dict) else {}


_PAPERS_CACHE = {"ts": 0, "items": []}


async def _papers():
    if time.time() - _PAPERS_CACHE["ts"] > 60:
        try:
            from papers import list_papers
            _PAPERS_CACHE["items"] = await asyncio.to_thread(list_papers)
            _PAPERS_CACHE["ts"] = time.time()
        except Exception:
            pass
    return _PAPERS_CACHE["items"]


async def overview_api(req):
    exps = await asyncio.to_thread(hc.exp_rows)
    snap = await asyncio.to_thread(hc.load_experiments)
    inbox = await asyncio.to_thread(hc.inbox_open)
    away = await asyncio.to_thread(hc.away_status)
    lit = await asyncio.to_thread(hc.lit_unread)
    subs = await asyncio.to_thread(hc.subs_load)
    return _json({
        "experiments": {"counts": await asyncio.to_thread(hc.exp_counts), "active": [e for e in exps if e["status"] in ("running", "stalled", "failed")][:8],
                        "updated": snap.get("updated"), "hosts": {h: {"ok": v.get("ok"), "err": v.get("err"), "ts": v.get("ts"), "took": v.get("took"), "gpus": v.get("gpus", [])} for h, v in snap.get("hosts", {}).items()}},
        "inbox": inbox[-6:][::-1], "inboxCount": len(inbox),
        "away": away, "litNew": len(lit), "litTop": lit[:3],
        "subs": subs,
        "jobs": {k: {"running": j.running, "lastOk": j.last_ok, "lastErr": j.last_err, "next": j.next} for k, j in JOBS.items()},
    })


async def experiments_api(req):
    if req.method == "POST":
        await _body(req)
        kick("experiments")
        return _json({"ok": True, "queued": True})
    snap = await asyncio.to_thread(hc.load_experiments)
    return _json({**snap, "job": {"running": JOBS["experiments"].running, "next": JOBS["experiments"].next, "lastErr": JOBS["experiments"].last_err}})


async def inbox_api(req):
    box = await asyncio.to_thread(hc.inbox_load)
    items = box.get("items", [])
    open_items = [i for i in items if i["status"] == "open"][::-1]
    closed = [i for i in items if i["status"] != "open"][-30:][::-1]
    return _json({"open": open_items, "closed": closed})


async def inbox_item_api(req):
    iid = req.match_info["iid"]
    action = req.match_info["action"]
    body = await _body(req)
    if action == "false":
        it = await asyncio.to_thread(hc.inbox_feedback, iid, "false")
        return _json(it or {}, 200 if it else 404)
    if action == "dismiss":
        it = await asyncio.to_thread(hc.inbox_set, iid, "dismissed")
        return _json(it or {}, 200 if it else 404)
    if action == "reply":
        text = str(body.get("text") or "").strip()
        if not text or len(text) > 4000:
            raise web.HTTPBadRequest(text="回复内容为空或过长")
        box = await asyncio.to_thread(hc.inbox_load)
        it = next((i for i in box.get("items", []) if i["id"] == iid), None)
        if not it:
            raise web.HTTPNotFound()
        from chat import send_to_agent
        try:
            how = await send_to_agent(it["agent"], text)
        except ValueError as exc:
            raise web.HTTPBadRequest(text=str(exc))
        if how == "failed":
            raise web.HTTPBadGateway(text="发送失败：该 Agent 会话可能未启动")
        it = await asyncio.to_thread(hc.inbox_set, iid, "answered", text)
        return _json({"ok": True, "delivery": how, "item": it})
    raise web.HTTPNotFound()


async def submissions_api(req):
    papers = await _papers()
    subs = await asyncio.to_thread(hc.subs_load)
    rows = []
    for p in papers:
        r = subs.get(p["id"], {})
        venue = r.get("venue") or p.get("venue") or ""
        info = hc.venue_info(venue, r.get("venueCustom"))
        if info:
            info = {**info, **hc.venue_search_links(info, venue)}
            if r.get("submitUrl"):
                info["submit"] = r["submitUrl"]
                info["submitCustom"] = True
        rows.append({"id": p["id"], "name": p.get("name"), "title": p.get("title"), "venue": venue, "venueInfo": info, "msid": r.get("msid", ""),
                     "version": p.get("latest_version"), "updatedAt": p.get("updated_at"),
                     "score": (p.get("four_review_summary") or {}).get("mean"), "rounds": (p.get("four_review_summary") or {}).get("round_count"),
                     "stage": r.get("stage"), "next": r.get("next", ""), "deadline": r.get("deadline"), "note": r.get("note", ""),
                     "history": r.get("history", [])})
    return _json({"rows": rows, "stages": hc.STAGES})


async def _crossref(q):
    """Best-effort full name + publisher for an unknown journal abbreviation (Crossref public API)."""
    try:
        async with ClientSession(timeout=ClientTimeout(total=8), headers={"User-Agent": "agent-desk/1.0"}) as s:
            async with s.get("https://api.crossref.org/journals", params={"query": q, "rows": "3"}) as r:
                if r.status != 200:
                    return None
                items = (await r.json()).get("message", {}).get("items", [])
    except Exception:
        return None
    if not items:
        return None
    it = items[0]
    return {"full": it.get("title"), "publisher": it.get("publisher"), "issn": ",".join(it.get("ISSN") or [])}


async def submission_patch_api(req):
    body = await _body(req)
    pid = req.match_info["pid"]
    if "venue" in body and body["venue"] and not hc.venue_key(body["venue"]):
        found = await _crossref(str(body["venue"])[:80])
        body["venueCustom"] = found or {}
    try:
        rec = await asyncio.to_thread(hc.subs_patch, pid, body)
    except ValueError as exc:
        raise web.HTTPBadRequest(text=str(exc))
    return _json(rec)


async def ledger_api(req):
    q = (req.query.get("q") or "").strip()[:100]
    rows = await asyncio.to_thread(hc.ledger, q)
    exps = await asyncio.to_thread(hc.exp_rows)
    live = {}
    for e in exps:
        tail = e["name"].split("/")[-1]
        live.setdefault(tail, e)
        live.setdefault(e["name"], e)
    out = []
    for r in rows[:400]:
        link = None
        for p in r["paths"]:
            for cand in (p.rstrip("/"), p.rstrip("/").split("/")[-1]):
                if cand in live:
                    e = live[cand]
                    link = {"name": e["name"], "host": e["host"], "status": e["status"]}
                    break
            if link:
                break
        out.append({**{k: v for k, v in r.items() if k != "text"}, "text": r["text"][:3000], "live": link})
    return _json({"rows": out, "total": len(rows)})


async def literature_api(req):
    if req.method == "POST":
        body = await _body(req)
        if body.get("action") == "refresh":
            kick("literature")
            return _json({"ok": True})
        ids = set(body.get("ids") or [])

        def fn(store):
            for it in store.get("items", []):
                if not ids or it["id"] in ids:
                    it["read"] = True
        await asyncio.to_thread(hc.update, hc.F_LIT, {"items": []}, fn)
        return _json({"ok": True})
    store = await asyncio.to_thread(hc._read, hc.F_LIT, {"items": []})
    return _json({**store, "job": {"running": JOBS["literature"].running, "lastErr": JOBS["literature"].last_err}})


async def report_api(req):
    text = await asyncio.to_thread(hc.build_report)
    return _json({"text": text})


async def away_api(req):
    if req.method == "POST":
        body = await _body(req)
        hours = body.get("hours")
        await asyncio.to_thread(hc.set_away, bool(body.get("on")), float(hours) if hours else None)
        if not body.get("on"):
            kick("digest")
    st = await asyncio.to_thread(hc.away_status)
    pend = len((await asyncio.to_thread(hc.state_load)).get("digest", []))
    return _json({**st, "pending": pend})


def register(app):
    r = app.router
    r.add_get("/api/hub/overview", overview_api)
    r.add_get("/api/hub/experiments", experiments_api)
    r.add_post("/api/hub/experiments", experiments_api)
    r.add_get("/api/hub/inbox", inbox_api)
    r.add_post("/api/hub/inbox/{iid}/{action}", inbox_item_api)
    r.add_get("/api/hub/submissions", submissions_api)
    r.add_patch("/api/hub/submissions/{pid}", submission_patch_api)
    r.add_get("/api/hub/ledger", ledger_api)
    r.add_get("/api/hub/literature", literature_api)
    r.add_post("/api/hub/literature", literature_api)
    r.add_get("/api/hub/report", report_api)
    r.add_get("/api/hub/away", away_api)
    r.add_post("/api/hub/away", away_api)
