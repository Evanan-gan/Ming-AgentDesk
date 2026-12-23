"""HTTP API for the personal calendar (see calendar_store.py)."""
import asyncio

from aiohttp import web

import calendar_store as cs
from config import same_origin

NO_STORE = {"Cache-Control": "no-store"}


def _json(data, status=200):
    return web.json_response(data, status=status, headers=NO_STORE)


async def _body(req):
    if not same_origin(req):
        raise web.HTTPForbidden()
    try:
        body = await req.json()
    except Exception:
        raise web.HTTPBadRequest(text="JSON body required")
    if not isinstance(body, dict):
        raise web.HTTPBadRequest(text="object expected")
    return body


async def calendar_get_api(req):
    data = await asyncio.to_thread(cs.load)
    return _json({**data, "categories": cs.CATEGORIES})


async def calendar_settings_api(req):
    body = await _body(req)

    def fn(data):
        st = data["settings"]
        if "briefOn" in body:
            st["briefOn"] = bool(body["briefOn"])
        if "briefTime" in body:
            t = str(body["briefTime"])[:5]
            hh, _, mm = t.partition(":")
            if hh.isdigit() and mm.isdigit() and int(hh) < 24 and int(mm) < 60:
                st["briefTime"] = f"{int(hh):02d}:{int(mm):02d}"
        if "weekStart" in body and body["weekStart"] in (0, 1):
            st["weekStart"] = body["weekStart"]
        if "weeklyOn" in body:
            st["weeklyOn"] = bool(body["weeklyOn"])
        if "weeklyDay" in body and body["weeklyDay"] in range(7):
            st["weeklyDay"] = int(body["weeklyDay"])
        if "weeklyTime" in body:
            t = str(body["weeklyTime"])[:5]
            hh, _, mm = t.partition(":")
            if hh.isdigit() and mm.isdigit() and int(hh) < 24 and int(mm) < 60:
                st["weeklyTime"] = f"{int(hh):02d}:{int(mm):02d}"
        return st
    return _json(await asyncio.to_thread(cs.mutate, fn))


def _collection(kind):
    key = "events" if kind == "event" else "tasks"
    clean = cs.clean_event if kind == "event" else cs.clean_task
    add = cs.add_event if kind == "event" else cs.add_task

    async def create(req):
        body = await _body(req)
        try:
            item = await asyncio.to_thread(add, body)
        except (cs.Invalid, ValueError, TypeError) as exc:
            raise web.HTTPBadRequest(text=str(exc))
        return _json(item, 201)

    async def item(req):
        iid = req.match_info["iid"]
        if req.method == "DELETE":
            if not same_origin(req):
                raise web.HTTPForbidden()

            def rm(data):
                before = len(data[key])
                data[key] = [x for x in data[key] if x["id"] != iid]
                return before != len(data[key])
            if not await asyncio.to_thread(cs.mutate, rm):
                raise web.HTTPNotFound()
            return _json({"ok": True})
        body = await _body(req)

        def upd(data):
            for i, x in enumerate(data[key]):
                if x["id"] == iid:
                    new = clean(body, base=x)
                    new["id"] = iid
                    new["updated"] = __import__("time").time()
                    data[key][i] = new
                    return new
            return None
        try:
            res = await asyncio.to_thread(cs.mutate, upd)
        except (cs.Invalid, ValueError, TypeError) as exc:
            raise web.HTTPBadRequest(text=str(exc))
        if res is None:
            raise web.HTTPNotFound()
        return _json(res)

    return create, item


event_create_api, event_item_api = _collection("event")
task_create_api, task_item_api = _collection("task")


async def activity_api(req):
    import time as _t
    try:
        hours = max(1, min(24 * 14, int(req.query.get("hours", "24"))))
    except ValueError:
        hours = 24
    rows = await asyncio.to_thread(cs.read_activity, _t.time() - hours * 3600, 300)
    return _json({"activity": rows})


async def activity_log_api(req):
    body = await _body(req)
    title = str(body.get("title") or "").strip()
    if not title:
        raise web.HTTPBadRequest(text="title required")
    rec = await asyncio.to_thread(cs.log_activity, body.get("kind") or "log", title, body.get("body") or "")
    return _json(rec, 201)


async def weekly_api(req):
    from datetime import date
    data = await asyncio.to_thread(cs.load)
    return _json(await asyncio.to_thread(cs.weekly_report, data, date.today()))


def register(app):
    app.router.add_get("/api/calendar/activity", activity_api)
    app.router.add_post("/api/calendar/activity", activity_log_api)
    app.router.add_get("/api/calendar/weekly", weekly_api)
    app.router.add_get("/api/calendar", calendar_get_api)
    app.router.add_post("/api/calendar/settings", calendar_settings_api)
    app.router.add_post("/api/calendar/events", event_create_api)
    app.router.add_patch("/api/calendar/events/{iid}", event_item_api)
    app.router.add_delete("/api/calendar/events/{iid}", event_item_api)
    app.router.add_post("/api/calendar/tasks", task_create_api)
    app.router.add_patch("/api/calendar/tasks/{iid}", task_item_api)
    app.router.add_delete("/api/calendar/tasks/{iid}", task_item_api)
