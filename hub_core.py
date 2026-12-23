"""Assistant hub — pure logic & storage (no aiohttp), shared by the server and desk-cal.

Pieces: decision inbox, submissions board, authorization ledger, literature radar,
supervisor report, away mode + digest buffer, morning-brief extras.
All state lives in data/hub_*.json; every writer goes through one lock.
"""
import json
import os
import re
import time
import uuid
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from pathlib import Path

import calendar_store as cs
from config import DATA_DIR, PROJECT, ROOT

DATA = DATA_DIR
LEDGER_SRC = PROJECT / "AGENTS.md"

F_EXP = DATA / "hub_experiments.json"
F_INBOX = DATA / "hub_inbox.json"
F_SUBS = DATA / "hub_submissions.json"
F_LIT = DATA / "hub_literature.json"
F_STATE = DATA / "hub_state.json"


# ---------------- tiny json store ----------------
def _read(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def _write(path, obj):
    DATA.mkdir(exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def update(path, default, fn):
    with cs._locked():
        obj = _read(path, default)
        res = fn(obj)
        _write(path, obj)
        return res


def load_experiments():
    return _read(F_EXP, {"hosts": {}, "updated": 0})


# ---------------- decision inbox ----------------
Q_PAT = re.compile(
    r"(是否|要不要|需不需要|要不|还是说|可以吗|行吗|好吗|可否|同意吗|你看|你(来)?(决定|定|选|确认|拍板)|"
    r"请(你)?(确认|选择|决定|批准|授权|回复)|等你|需(要)?(用户|你)(再)?(确认|决定|批准|授权|同意)|另行(确认|批准)|"
    r"which (one|option)|should (i|we)|do you want|shall i|confirm)", re.I)
MD_STRIP = re.compile(r"[*_`#>|]+")


MARK_RE = re.compile(r"^\s*[*_>#\-\s]*[【\[]\s*(待决|待你拍板|DECISION)\s*[】\]]\s*[:：]?\s*(.*)$", re.I)
OPT_RE = re.compile(r"^\s*[*_\-\s]*([A-Ha-h]|[1-8])[\.．、)）:：]\s*(.+)$")


def parse_marked(text):
    """Structured form agents are asked to use:
        【待决】要不要把 seed46/47 也补上？
        A. 补上（约 6 小时）
        B. 先写记录
    Returns (question, options) or None."""
    lines = (text or "").splitlines()
    for i, ln in enumerate(lines):
        m = MARK_RE.match(ln)
        if not m:
            continue
        q = MD_STRIP.sub("", m.group(2)).strip()
        opts = []
        for nxt in lines[i + 1:i + 10]:
            if not nxt.strip():
                if opts:
                    break
                continue
            om = OPT_RE.match(MD_STRIP.sub("", nxt))
            if om:
                opts.append(f"{om.group(1).upper()}. {om.group(2).strip()}"[:80])
            elif not q:
                q = MD_STRIP.sub("", nxt).strip()
            elif opts:
                break
        return (q or "请决定")[:400], opts[:6]
    return None


def detect_question(text, options=None):
    """Return the question sentence(s) if the reply is waiting on a decision, else None."""
    marked = parse_marked(text)
    if marked:
        return marked[0]
    if options:
        tail = [l for l in (text or "").strip().splitlines() if l.strip()][-3:]
        return MD_STRIP.sub("", " ".join(tail)).strip()[:400] or "请选择一个选项"
    if not text:
        return None
    paras = [p.strip() for p in re.split(r"\n\s*\n", text.strip()) if p.strip()][-3:]
    cands = []
    for p in paras:
        for line in p.splitlines():
            ln = MD_STRIP.sub("", line).strip(" -•\t")
            if not ln:
                continue
            asks = ("？" in ln or ln.endswith("?"))
            if asks and (Q_PAT.search(ln) or ln.endswith(("？", "?"))):
                cands.append(ln)
            elif Q_PAT.search(ln) and re.search(r"(确认|批准|授权|拍板|决定)", ln) and len(ln) < 160:
                cands.append(ln)
    if not cands:
        return None
    return " ".join(cands[-2:])[:400]


def inbox_load():
    return _read(F_INBOX, {"items": []})


def inbox_add(agent, label, session, text, options=None, kind="question", question=None):
    marked = parse_marked(text) if not question else None
    if marked and not options:
        options = marked[1]
    q = question or detect_question(text, options)
    if not q:
        return None
    item = {
        "id": uuid.uuid4().hex[:10], "agent": agent, "label": label, "session": session or "",
        "kind": kind, "question": q, "snippet": MD_STRIP.sub("", (text or ""))[-900:].strip(),
        "options": list(options or [])[:6], "ts": time.time(), "status": "open",
        "how": "alert" if kind == "alert" else "marked" if marked else "options" if options else "guess",
    }

    def fn(box):
        items = box.setdefault("items", [])
        for it in items:  # a newer reply from the same agent supersedes older open questions
            if it["agent"] == agent and it["status"] == "open":
                it["status"] = "superseded"
                it["closedAt"] = time.time()
        items.append(item)
        box["items"] = items[-300:]
        return item
    return update(F_INBOX, {"items": []}, fn)


def inbox_close_agent(agent, status="answered", note=""):
    def fn(box):
        n = 0
        for it in box.get("items", []):
            if it["agent"] == agent and it["status"] == "open":
                it["status"] = status
                it["closedAt"] = time.time()
                if note:
                    it["reply"] = note[:400]
                n += 1
        return n
    return update(F_INBOX, {"items": []}, fn)


def inbox_set(iid, status, reply=None):
    def fn(box):
        for it in box.get("items", []):
            if it["id"] == iid:
                it["status"] = status
                it["closedAt"] = time.time()
                if reply:
                    it["reply"] = reply[:400]
                return it
        return None
    return update(F_INBOX, {"items": []}, fn)


def inbox_feedback(iid, verdict):
    """verdict: 'false' (not a decision). Stored so the keyword rules can be tuned later."""
    box = inbox_load()
    it = next((i for i in box.get("items", []) if i["id"] == iid), None)
    if not it:
        return None
    DATA.mkdir(exist_ok=True)
    with open(DATA / "hub_inbox_feedback.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"ts": time.time(), "verdict": verdict, "how": it.get("how"), "question": it["question"],
                             "snippet": it.get("snippet", "")[-600:]}, ensure_ascii=False) + "\n")
    return inbox_set(iid, "dismissed", "（标记为误报）")


def inbox_open():
    return [it for it in inbox_load().get("items", []) if it.get("status") == "open"]


# ---------------- venue registry ----------------
# submit = login page of the submission/status system; only URLs verified on 2026-12-21 are filled in.
# Others keep submit=None: the user pastes the link once (stored as submitUrl) after first login.
VENUES = {
    "TBME": {"full": "IEEE Transactions on Biomedical Engineering", "publisher": "IEEE EMBS", "system": "ScholarOne",
             "submit": "https://mc.manuscriptcentral.com/tbme-embs", "authors": "https://www.embs.org/tbme/for-authors/prepare-and-submit-manuscript/"},
    "TNNLS": {"full": "IEEE Transactions on Neural Networks and Learning Systems", "publisher": "IEEE CIS", "system": "ScholarOne",
              "submit": "https://mc.manuscriptcentral.com/tnnls", "authors": "https://s3-us-west-2.amazonaws.com/clarivate-scholarone-prod-us-west-2-s1m-public/wwwRoot/prod1/societyimages/tnnls/tnnls-cover4-2235317-x.pdf"},
    "JBHI": {"full": "IEEE Journal of Biomedical and Health Informatics", "publisher": "IEEE EMBS", "system": "ScholarOne",
             "submit": "https://mc.manuscriptcentral.com/jbhi-embs", "authors": "https://embs.org/jbhi/prepare-and-submit-your-manuscript"},
    "TNSRE": {"full": "IEEE Transactions on Neural Systems and Rehabilitation Engineering", "publisher": "IEEE EMBS（金色 OA，收 APC）", "system": "ScholarOne",
              "submit": None, "authors": "https://www.embs.org/tnsre/for-authors/submission-guidelines/"},
    "TASLP": {"full": "IEEE/ACM Transactions on Audio, Speech, and Language Processing", "publisher": "IEEE SPS / ACM", "system": "ScholarOne",
              "submit": None, "authors": None},
    "BSPC": {"full": "Biomedical Signal Processing and Control", "publisher": "Elsevier", "system": "Editorial Manager",
             "submit": None, "authors": "https://www.sciencedirect.com/journal/biomedical-signal-processing-and-control"},
    "JNE": {"full": "Journal of Neural Engineering", "publisher": "IOP Publishing", "system": "IOP 投稿系统",
            "submit": None, "authors": "https://publishingsupport.iopscience.iop.org/journals/journal-of-neural-engineering/about-journal-neural-engineering/"},
    "TPAMI": {"full": "IEEE Transactions on Pattern Analysis and Machine Intelligence", "publisher": "IEEE Computer Society", "system": "ScholarOne",
              "submit": None, "authors": None},
    "TAFFC": {"full": "IEEE Transactions on Affective Computing", "publisher": "IEEE Computer Society", "system": "IEEE Author Portal / ScholarOne",
              "submit": None, "authors": "https://www.computer.org/csdl-pub-home-tac"},
    "NEUROIMAGE": {"full": "NeuroImage", "publisher": "Elsevier", "system": "Editorial Manager", "submit": None, "authors": None},
    "THESIS": {"full": "博士学位论文", "publisher": "学校研究生院", "system": "学位论文系统", "submit": None, "authors": None},
}
ALIASES = {"JNEURALENG": "JNE", "J NEURAL ENG": "JNE", "T-BME": "TBME", "TBIOMEDENG": "TBME", "TNSE": None,
           "IEEE/ACM TASLP": "TASLP", "TAC": "TAFFC", "博士学位论文": "THESIS", "PHD": "THESIS", "PHD THESIS": "THESIS"}


def venue_key(text):
    t = (text or "").strip().upper()
    t = re.sub(r"^(IEEE/ACM|IEEE|ELSEVIER|IOP|ACM|SPRINGER)\s+", "", t).strip()
    if t in ALIASES:
        return ALIASES[t]
    if t.replace("-", "") in VENUES:
        return t.replace("-", "")
    return t if t in VENUES else None


def venue_info(text, custom=None):
    """Resolve an abbreviation like 'TBME' / 'IEEE TBME' to full info. custom = cached lookup for unknown venues."""
    k = venue_key(text)
    if k:
        return {"key": k, "known": True, **VENUES[k]}
    if custom:
        return {"key": (text or "").strip(), "known": False, **custom}
    if not (text or "").strip():
        return None
    q = (text or "").strip()
    return {"key": q, "known": False, "full": None, "publisher": None, "system": None, "submit": None, "authors": None}


def venue_search_links(info, text):
    q = info.get("full") or text
    from urllib.parse import quote_plus
    return {"searchSubmit": f"https://www.google.com/search?q={quote_plus(q + ' submit manuscript')}",
            "searchHome": f"https://www.google.com/search?q={quote_plus(q + ' journal')}"}


# ---------------- submissions board ----------------
STAGES = ["构思", "实验", "写作", "内审", "已投", "审稿中", "返修", "接收", "拒稿", "搁置"]


def subs_load():
    return _read(F_SUBS, {})


def subs_patch(pid, body):
    pid = str(pid)[:80]

    def fn(store):
        rec = store.setdefault(pid, {})
        if "stage" in body and body["stage"] in STAGES:
            if rec.get("stage") != body["stage"]:
                rec.setdefault("history", []).append({"stage": body["stage"], "ts": time.time()})
                rec["history"] = rec["history"][-30:]
            rec["stage"] = body["stage"]
        for k, lim in (("next", 300), ("note", 1000), ("venue", 80), ("submitUrl", 400), ("msid", 60)):
            if k in body:
                rec[k] = str(body[k] or "").strip()[:lim]
        if "submitUrl" in body and rec.get("submitUrl") and not re.match(r"^https?://", rec["submitUrl"]):
            rec["submitUrl"] = "https://" + rec["submitUrl"]
        if "venueCustom" in body and isinstance(body["venueCustom"], dict):
            rec["venueCustom"] = {k: str(v)[:200] for k, v in body["venueCustom"].items() if k in ("full", "publisher", "issn")}
        if "deadline" in body:
            d = str(body["deadline"] or "").strip()[:10]
            rec["deadline"] = date.fromisoformat(d).isoformat() if d else None
        rec["updatedAt"] = time.time()
        return dict(rec)
    rec = update(F_SUBS, {}, fn)
    _sync_deadline_event(pid, rec)
    return rec


def _sync_deadline_event(pid, rec):
    """Keep one all-day 'deadline' calendar event per paper in step with the board."""
    eid = rec.get("eventId")
    dl = rec.get("deadline")

    def fn(data):
        evs = data["events"]
        cur = next((e for e in evs if e["id"] == eid), None) if eid else None
        if not dl:
            if cur:
                evs.remove(cur)
            return None
        title = f"{pid} 截稿" + (f"（{rec['venue']}）" if rec.get("venue") else "")
        raw = {"title": title, "start": f"{dl}T00:00", "end": f"{(date.fromisoformat(dl) + timedelta(days=1)).isoformat()}T00:00",
               "allDay": True, "cat": "deadline", "remind": 9 * 60}  # 9 h before 00:00 = 15:00 the day before
        if cur:
            cur.update(cs.clean_event(raw, base=cur))
            return cur["id"]
        ev = cs.clean_event(raw)
        ev["id"] = cs.new_id()
        ev["created"] = ev["updated"] = time.time()
        evs.append(ev)
        return ev["id"]
    new_id = cs.mutate(fn)
    if new_id != eid:
        update(F_SUBS, {}, lambda s: s.setdefault(pid, {}).__setitem__("eventId", new_id))


# ---------------- authorization ledger (AGENTS.md) ----------------
_LEDGER_CACHE = {"mtime": None, "entries": []}
DATE_RE = re.compile(r"(20\d\d-\d\d-\d\d)(?:[ _T]?(\d\d):?(\d\d))?")
QUOTE_RE = re.compile(r"用户[^“\"「]{0,12}[“\"「]([^”\"」]{1,120})[”\"」]")
PATH_RE = re.compile(r"`?((?:Version/)?v\d\d[\w.\-]*/[\w./\-]+|Version_\d+[\w./\-]+|[A-Za-z][\w]*-[\w\-]+(?:/[A-Za-z][\w.\-]+)*)`?")
STOP_RE = re.compile(r"(止损|已停止|停止|取消|结项|STOP|stopped_by_user|放弃|撤回|不再|暂停)")
DONE_RE = re.compile(r"(已完成|完成标记|全部完成|已于.*完成|completed|ALL-DONE)")


def ledger(q=""):
    try:
        mtime = LEDGER_SRC.stat().st_mtime
    except OSError:
        return []
    if _LEDGER_CACHE["mtime"] != mtime:
        text = LEDGER_SRC.read_text(encoding="utf-8", errors="replace")
        entries, cur = [], None
        for line in text.splitlines():
            if line.startswith("- "):
                if cur:
                    entries.append(cur)
                cur = [line[2:]]
            elif line.startswith("## "):
                if cur:
                    entries.append(cur)
                cur = None
            elif cur is not None and line.strip():
                cur.append(line.strip())
        if cur:
            entries.append(cur)
        out = []
        for i, lines in enumerate(entries):
            body = "\n".join(lines)
            m = DATE_RE.search(body[:80])
            if not m:
                continue
            qm = QUOTE_RE.search(body)
            head = body[:240]
            status = "stopped" if STOP_RE.search(head) else "done" if DONE_RE.search(body) else "active"
            paths = []
            for p in PATH_RE.findall(body):
                p = p.strip("`.,，。；;:：）)")
                if len(p) < 6 or p.lower() in ("kebab-case", "cross-subject", "within-subject") or re.fullmatch(r"[a-z]+-[a-z]+", p) and "/" not in p and p.count("-") == 1 and len(p) < 10:
                    continue
                if p not in paths:
                    paths.append(p)
            out.append({
                "id": i, "date": m.group(1), "time": f"{m.group(2)}:{m.group(3)}" if m.group(2) else "",
                "quote": qm.group(1) if qm else "", "status": status, "paths": paths[:6],
                "title": re.sub(r"\s+", " ", MD_STRIP.sub("", body))[:160], "text": body,
            })
        out.sort(key=lambda e: (e["date"], e["time"]), reverse=True)
        _LEDGER_CACHE.update(mtime=mtime, entries=out)
    rows = _LEDGER_CACHE["entries"]
    if q:
        ql = q.lower()
        rows = [e for e in rows if ql in e["text"].lower()]
    return rows


# ---------------- literature radar ----------------
ARXIV_QUERY = (
    '(abs:"imagined speech" OR abs:"covert speech" OR abs:"inner speech" OR abs:"silent speech" OR '
    'abs:"speech imagery" OR abs:"speech decoding" OR abs:"phoneme decoding" OR abs:"speech BCI" OR abs:"speech neuroprosthesis") '
    'AND (abs:EEG OR abs:MEG OR abs:ECoG OR abs:intracranial OR abs:brain OR abs:neural)'
)
KW = [
    (r"\b(imagined|covert|inner|silent) speech\b|speech imagery", 3),
    (r"\bEEG\b", 2), (r"\bphonem", 2), (r"\bCTC\b|connectionist temporal", 2),
    (r"cross[- ]subject|subject[- ]independent|zero[- ]shot|calibration", 1.5),
    (r"foundation model|pre[- ]?train|self[- ]supervised|large brain model", 1.5),
    (r"\bMEG\b|\bECoG\b|intracortical|stereo[- ]?EEG", 1), (r"transformer|attention", 0.5),
    (r"articulat", 1.5), (r"temporal order|optimal transport|alignment", 1),
]
RELATED = [
    ("Alignment", r"temporal order|optimal transport|region|cross[- ]subject"),
    ("Sequence", r"phonem|CTC|path signature|sequence"),
    ("Representation", r"articulat|prototype|embedding"),
    ("FM", r"foundation|pre[- ]?train|self[- ]supervised|multi[- ]dataset"),
]


def parse_arxiv(xml_text):
    ns = {"a": "http://www.w3.org/2005/Atom"}
    root = ET.fromstring(xml_text)
    out = []
    for e in root.findall("a:entry", ns):
        aid = (e.findtext("a:id", "", ns) or "").rsplit("/", 1)[-1]
        title = re.sub(r"\s+", " ", e.findtext("a:title", "", ns) or "").strip()
        summ = re.sub(r"\s+", " ", e.findtext("a:summary", "", ns) or "").strip()
        authors = [a.findtext("a:name", "", ns) for a in e.findall("a:author", ns)]
        pub = (e.findtext("a:published", "", ns) or "")[:10]
        blob = f"{title} {summ}"
        score = sum(w for pat, w in KW if re.search(pat, blob, re.I))
        rel = [name for name, pat in RELATED if re.search(pat, blob, re.I)]
        out.append({"id": aid, "title": title, "summary": summ[:900], "authors": authors[:6], "nAuthors": len(authors),
                    "published": pub, "url": f"https://arxiv.org/abs/{aid}", "score": round(score, 1), "related": rel})
    return out


def lit_merge(items):
    def fn(store):
        known = {it["id"]: it for it in store.get("items", [])}
        now = time.time()
        new = 0
        for it in items:
            base = re.sub(r"v\d+$", "", it["id"])
            old = known.get(base)
            it["id"] = base
            it["firstSeen"] = old["firstSeen"] if old else now
            it["read"] = old.get("read", False) if old else False
            new += 0 if old else 1
            known[base] = it
        rows = sorted(known.values(), key=lambda x: (x["published"], x["score"]), reverse=True)[:200]
        store["items"] = rows
        store["fetched"] = now
        return new
    return update(F_LIT, {"items": []}, fn)


def lit_unread(min_score=3):
    return [it for it in _read(F_LIT, {"items": []}).get("items", []) if not it.get("read") and it.get("score", 0) >= min_score]


# ---------------- away mode + digest ----------------
AWAY_RE = re.compile(r"(外出|✈|不在电脑前|出差|飞机|航班)")


def state_load():
    return _read(F_STATE, {"away": {"manual": False, "until": None}, "digest": [], "lastDigest": 0})


def away_status(now=None):
    now = now or datetime.now()
    st = state_load()
    man = st.get("away", {})
    if man.get("manual") and (not man.get("until") or man["until"] > now.timestamp()):
        return {"away": True, "source": "manual", "until": man.get("until"), "label": "手动开启"}
    data = cs.load()
    for o in cs.agenda_for(data, now.date() - timedelta(days=1), 2):
        if not o["allDay"] and o["start"] <= now < o["end"] and AWAY_RE.search(o["title"]):
            return {"away": True, "source": "calendar", "until": o["end"].timestamp(), "label": o["title"]}
        if o["allDay"] and o["start"].date() <= now.date() < o["end"].date() and AWAY_RE.search(o["title"]):
            return {"away": True, "source": "calendar", "until": o["end"].timestamp(), "label": o["title"]}
    return {"away": False}


def set_away(on, hours=None):
    def fn(st):
        st["away"] = {"manual": bool(on), "until": (time.time() + hours * 3600) if (on and hours) else None}
        return st["away"]
    return update(F_STATE, state_load(), fn)


def digest_push(title, body):
    def fn(st):
        st.setdefault("digest", []).append({"ts": time.time(), "title": title[:160], "body": (body or "")[:200]})
        st["digest"] = st["digest"][-200:]
    update(F_STATE, state_load(), fn)


def digest_take(force=False, every=2 * 3600):
    """Return pending digest items if it's time to send them (and clear them)."""
    def fn(st):
        items = st.get("digest", [])
        if not items:
            return []
        if not force and time.time() - st.get("lastDigest", 0) < every:
            return []
        st["digest"] = []
        st["lastDigest"] = time.time()
        return items
    return update(F_STATE, state_load(), fn)


# ---------------- experiments summary ----------------
def exp_rows():
    snap = load_experiments()
    rows = []
    for host, h in (snap.get("hosts") or {}).items():
        for e in h.get("experiments", []):
            rows.append({**e, "host": host})
    return rows


def exp_counts():
    c = {"running": 0, "stalled": 0, "failed": 0, "done24": 0, "waiting": 0}
    cutoff = time.time() - 86400
    for e in exp_rows():
        if e["status"] in c and e["status"] != "done24":
            c[e["status"]] += 1
        if e["status"] == "done" and e.get("last", 0) >= cutoff:
            c["done24"] += 1
    return c


# ---------------- morning-brief extras ----------------
def brief_extra():
    lines = []
    since = time.time() - 16 * 3600
    acts = [a for a in cs.read_activity(since, 500) if a["kind"] == "gpu"]
    c = exp_counts()
    if acts or c["running"] or c["stalled"]:
        s = f"实验：{c['running']} 个在跑"
        if acts:
            s += f"，昨晚以来 {len(acts)} 条结束（" + "；".join(a["title"].replace("实验", "")[:40] for a in acts[:3]) + "）"
        if c["stalled"]:
            s += f"，{c['stalled']} 个可能卡住"
        lines.append(s)
    op = inbox_open()
    if op:
        lines.append(f"待你拍板 {len(op)} 件：" + "；".join(f"{it['label']}：{it['question'][:30]}" for it in op[:3]))
    subs = subs_load()
    soon = []
    for pid, r in subs.items():
        if r.get("deadline"):
            d = (date.fromisoformat(r["deadline"]) - date.today()).days
            if 0 <= d <= 14:
                soon.append(f"{pid} {d} 天")
    if soon:
        lines.append("截稿：" + "，".join(soon))
    lit = lit_unread()
    if lit:
        lines.append(f"新文献 {len(lit)} 篇，如：" + lit[0]["title"][:60])
    return lines


# ---------------- supervisor weekly report ----------------
def recent_records(days=7, limit=14):
    cutoff = time.time() - days * 86400
    out = []
    base = PROJECT / "Version"
    if not base.is_dir():
        return out
    for p in base.glob("*/experiments/**/records/*.md"):
        try:
            mt = p.stat().st_mtime
        except OSError:
            continue
        if mt < cutoff:
            continue
        title = ""
        try:
            with open(p, encoding="utf-8", errors="replace") as fh:
                for ln in fh:
                    if ln.startswith("#"):
                        title = ln.lstrip("# ").strip()
                        break
        except OSError:
            pass
        exp = str(p.parent.parent.relative_to(base))
        out.append({"mtime": mt, "exp": exp, "title": title or p.stem, "path": str(p.relative_to(PROJECT))})
    out.sort(key=lambda r: -r["mtime"])
    return out[:limit]


def build_report(end=None):
    end = end or date.today()
    start = end - timedelta(days=6)
    data = cs.load()
    wk = cs.weekly_report(data, end)
    ws = datetime.combine(start, datetime.min.time()).timestamp()
    gpu_acts = [a for a in cs.read_activity(ws, 2000) if a["kind"] == "gpu"]
    running = [e for e in exp_rows() if e["status"] in ("running", "stalled")]
    recs = recent_records()
    subs = subs_load()
    nxt = [o for o in cs.agenda_for(data, end + timedelta(days=1), 7) if o["cat"] != "personal"]
    open_tasks = [t for t in data["tasks"] if not t.get("done") and t.get("cat") != "personal"]
    L = [f"# 周报 {start:%Y-%m-%d} – {end:%Y-%m-%d}", ""]
    L.append("## 本周完成")
    if gpu_acts:
        L += [f"- {datetime.fromtimestamp(a['ts']):%m/%d} {a['title']}" for a in gpu_acts[-10:]]
    if recs:
        L += [f"- [{r['exp']}] {r['title']}" for r in recs]
    done_tasks = [t for t in data["tasks"] if t.get("done") and (t.get("doneAt") or 0) >= ws]
    L += [f"- 完成：{t['title']}" for t in done_tasks[:8]]
    if len(L) == 3:
        L.append("- （本周没有自动记录到的完成项，请补充）")
    L += ["", "## 正在进行"]
    if running:
        for e in running[:8]:
            st = e.get("state") or {}
            prog = f"{st['done']}" + (f"/{st['total']}" if st.get("total") else "") + " 完成" if "done" in st else f"{e['nproc']} 个进程"
            L.append(f"- {e['name']}（{e['host']}，{prog}{'，可能卡住' if e['status'] == 'stalled' else ''}）")
    else:
        L.append("- 当前无在跑实验")
    if subs:
        L += ["", "## 论文与投稿"]
        for pid, r in subs.items():
            seg = [r.get("stage") or "未设阶段"]
            if r.get("venue"):
                seg.append(r["venue"])
            if r.get("deadline"):
                seg.append(f"截稿 {r['deadline']}")
            L.append(f"- {pid}：" + "，".join(seg) + (f"。下一步：{r['next']}" if r.get("next") else ""))
    L += ["", "## 下周计划"]
    L += [f"- {o['start']:%m/%d} {o['title']}" for o in nxt[:8]]
    imp = sorted(open_tasks, key=lambda t: (not t.get("important"), t.get("due") or "9999"))
    L += [f"- 待办：{t['title']}" + (f"（{t['due']}）" if t.get("due") else "") for t in imp[:8]]
    if L[-1] == "## 下周计划":
        L.append("- （请补充）")
    L += ["", "## 时间投入", wk["text"].split("\n")[0]]
    if len(wk["text"].split("\n")) > 1:
        L.append(wk["text"].split("\n")[1])
    return "\n".join(L)
