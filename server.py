"""Ming AgentDesk — Local-only Multi-Agent Collaboration & Cabinet Meeting Web Server."""
import asyncio
import fcntl
import gzip
import json
import os
import signal
import struct
import subprocess
import termios

from aiohttp import web, WSMsgType
import calendar_api
import hub_api
from chat import chat, chat_ws, overview, sessions_api, upload_api, TOOLS
from config import HOST, PORT, PROJECT, ROOT, TMUX_SOCKET, request_host, same_origin
from papers import (
    paper_asset_api,
    paper_backups_api,
    paper_compile_api,
    paper_detail_api,
    paper_docx_media_api,
    paper_preview_api,
    paper_restore_api,
    paper_review_check_api,
    paper_save_api,
    papers_list_api,
)
from groups import (
    group_detail_api,
    group_dispatch_api,
    group_send_api,
    group_stop_api,
    group_ws,
    groups_list_api,
)
from gpu_monitor import gpu_ws
from notify import (
    notify_api,
    presence_api,
    push_subscribe_api,
    push_unsubscribe_api,
    push_vapid_api,
    watcher_loop,
)

FILES = {
    "/": "index.html",
    "/manifest.webmanifest": "manifest.webmanifest",
    "/sw.js": "sw.js",
    "/icon.svg": "icon.svg",
    "/xterm.js": "node_modules/@xterm/xterm/lib/xterm.js",
    "/i18n.js": "i18n.js",
    "/chat.js": "chat.js",
    "/desk.css": "desk.css",
    "/fonts.css": "fonts.css",
    "/papers": "papers.html",
    "/papers.js": "papers.js",
    "/papers.css": "papers.css",
    "/calendar": "calendar.html",
    "/calendar.js": "calendar.js",
    "/calendar.css": "calendar.css",
    "/today-card.js": "today-card.js",
    "/mobile-menu.js": "mobile-menu.js",
    "/hub": "hub.html",
    "/hub.js": "hub.js",
    "/hub.css": "hub.css",
    "/katex/katex.min.js": "node_modules/katex/dist/katex.min.js",
    "/katex/katex.min.css": "node_modules/katex/dist/katex.min.css",
    "/katex/auto-render.min.js": "node_modules/katex/dist/contrib/auto-render.min.js",
    "/marked.js": "node_modules/marked/lib/marked.umd.js",
    "/purify.js": "node_modules/dompurify/dist/purify.min.js",
    "/fit.js": "node_modules/@xterm/addon-fit/lib/addon-fit.js",
    "/xterm.css": "node_modules/@xterm/xterm/css/xterm.css",
}


_COMPRESSIBLE_CT = (
    "application/json",
    "application/javascript",
    "text/css",
    "text/html",
    "text/plain",
    "image/svg+xml",
)


async def asset(req):
    headers = {"X-Frame-Options": "DENY"}
    has_ver = bool(req.query.get("v"))
    if req.path == "/manifest.webmanifest":
        headers["Content-Type"] = "application/manifest+json; charset=utf-8"
    elif req.path == "/sw.js":
        headers["Content-Type"] = "application/javascript; charset=utf-8"
        headers["Cache-Control"] = "no-cache"
        headers["Service-Worker-Allowed"] = "/"
    elif req.path == "/icon.svg":
        headers["Content-Type"] = "image/svg+xml"
        headers["Cache-Control"] = "public, max-age=86400"
    elif req.path.endswith(".js"):
        headers["Content-Type"] = "application/javascript; charset=utf-8"
        headers["Cache-Control"] = "public, max-age=31536000, immutable" if has_ver else "no-cache"
    elif req.path.endswith(".css"):
        headers["Content-Type"] = "text/css; charset=utf-8"
        headers["Cache-Control"] = "public, max-age=31536000, immutable" if has_ver else "no-cache"
    elif req.path in ("/", "/papers", "/calendar", "/hub"):
        headers["Cache-Control"] = "no-cache"
    file_path = ROOT / FILES[req.path]
    if (
        "gzip" in req.headers.get("Accept-Encoding", "").lower()
        and file_path.suffix.lower() in (".html", ".css", ".js", ".svg", ".webmanifest")
    ):
        raw = file_path.read_bytes()
        if len(raw) > 1024:
            ct = headers.pop("Content-Type", None) or "text/html; charset=utf-8"
            headers["Content-Encoding"] = "gzip"
            headers["Vary"] = "Accept-Encoding"
            return web.Response(
                body=gzip.compress(raw, compresslevel=5),
                content_type=ct.split(";")[0],
                charset="utf-8",
                headers=headers,
            )
    return web.FileResponse(file_path, headers=headers)


async def terminal(req):
    name = req.match_info["name"]
    if name not in TOOLS or not same_origin(req, require_origin=True):
        raise web.HTTPForbidden()
    try:
        init_cols = max(20, min(500, int(req.query.get("cols", "110"))))
        init_rows = max(8, min(200, int(req.query.get("rows", "36"))))
    except ValueError:
        init_cols, init_rows = 110, 36
    ws = web.WebSocketResponse(heartbeat=25, max_msg_size=65536)
    await ws.prepare(req)

    # Enable mouse/touch scroll, hide bottom status chrome, and fill 100% of browser viewport
    for opt in (
        ("set-option", "-g", "mouse", "on"),
        ("set-option", "-g", "status", "off"),
        ("set-option", "-t", name, "status", "off"),
        ("set-option", "-g", "history-limit", "10000"),
        ("set-option", "-g", "window-size", "latest"),
        ("set-window-option", "-g", "aggressive-resize", "on"),
        ("set-window-option", "-t", name + ":", "window-size", "latest"),
        ("set-window-option", "-t", name + ":", "aggressive-resize", "on"),
        ("resize-window", "-A", "-t", name + ":"),
    ):
        subprocess.run(
            ["tmux", "-L", TMUX_SOCKET, *opt],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    master, slave = os.openpty()
    fcntl.ioctl(master, termios.TIOCSWINSZ, struct.pack("HHHH", init_rows, init_cols, 0, 0))
    cmd = ["tmux", "-L", TMUX_SOCKET, "new-session", "-A", "-s", name, "-c", str(PROJECT), *TOOLS[name]]
    def _attach_ctty():
        # Make slave the controlling TTY so kernel TIOCSWINSZ delivers SIGWINCH to tmux on every live resize
        os.setsid()
        fcntl.ioctl(slave, termios.TIOCSCTTY, 0)

    proc = subprocess.Popen(
        cmd,
        stdin=slave,
        stdout=slave,
        stderr=slave,
        preexec_fn=_attach_ctty,
        env={**os.environ, "TERM": "xterm-256color"},
    )
    os.close(slave)
    loop = asyncio.get_running_loop()

    async def output():
        while True:
            ready = loop.create_future()
            loop.add_reader(master, lambda: None if ready.done() else ready.set_result(None))
            try:
                await ready
                data = os.read(master, 32768)
            except OSError:
                break
            finally:
                loop.remove_reader(master)
            if not data or ws.closed:
                break
            try:
                await ws.send_bytes(data)
            except (ConnectionResetError, RuntimeError):
                break
        if not ws.closed:
            await ws.close()

    pump = asyncio.create_task(output())
    try:
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                break
            packet = json.loads(msg.data)
            if "size" in packet:
                cols, rows = [max(20, min(500, int(n))) for n in packet["size"]]
                fcntl.ioctl(master, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
                if proc.poll() is None:
                    try:
                        proc.send_signal(signal.SIGWINCH)
                    except OSError:
                        pass
            elif isinstance(packet.get("input"), str):
                await asyncio.to_thread(os.write, master, packet["input"].encode())
    finally:
        pump.cancel()
        await asyncio.gather(pump, return_exceptions=True)
        os.close(master)
        if proc.poll() is None:
            proc.send_signal(signal.SIGHUP)
        await asyncio.to_thread(proc.wait)
        try:
            chk = subprocess.run(
                ["tmux", "-L", TMUX_SOCKET, "list-clients", "-t", name],
                capture_output=True,
                text=True,
            )
            if chk.returncode == 0 and not chk.stdout.strip():
                subprocess.run(
                    ["tmux", "-L", TMUX_SOCKET, "resize-window", "-t", name + ":", "-x", "110", "-y", "36"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
        except Exception:
            pass
    return ws


@web.middleware
async def host_guard_middleware(req, handler):
    if not request_host(req):
        raise web.HTTPForbidden(text="Forbidden host")
    resp = await handler(req)
    if req.path.startswith(("/fonts/", "/katex/fonts/")) and isinstance(resp, web.StreamResponse):
        resp.headers.setdefault("Cache-Control", "public, max-age=31536000, immutable")
        return resp
    if (
        isinstance(resp, web.Response)
        and not isinstance(resp, web.FileResponse)
        and not isinstance(resp, web.WebSocketResponse)
        and "gzip" in req.headers.get("Accept-Encoding", "").lower()
        and "Content-Encoding" not in resp.headers
        and resp.body is not None
        and len(resp.body) > 1024
        and any((resp.content_type or "").startswith(ct) for ct in _COMPRESSIBLE_CT)
    ):
        resp.enable_compression(web.ContentCoding.gzip)
    return resp


app = web.Application(client_max_size=120 * 1024 * 1024, middlewares=[host_guard_middleware])
for path in FILES:
    app.router.add_get(path, asset)
for _font_url, _font_pkg in (
    ("/katex/fonts", "node_modules/katex/dist/fonts"),
    ("/fonts/inter", "node_modules/@fontsource-variable/inter/files"),
    ("/fonts/jetbrains-mono", "node_modules/@fontsource-variable/jetbrains-mono/files"),
    ("/fonts/source-serif-4", "node_modules/@fontsource-variable/source-serif-4/files"),
):
    _font_dir = ROOT / _font_pkg
    if _font_dir.is_dir():
        app.router.add_static(_font_url, str(_font_dir))
app.router.add_get("/api/overview", overview)
calendar_api.register(app)
hub_api.register(app)
app.router.add_get("/api/papers", papers_list_api)
app.router.add_get("/api/papers/{paper_id}", paper_detail_api)
app.router.add_get("/api/papers/{paper_id}/asset", paper_asset_api)
app.router.add_get("/api/papers/{paper_id}/docx-media/{cache_key}/{filename}", paper_docx_media_api)
app.router.add_get("/api/papers/{paper_id}/backups", paper_backups_api)
app.router.add_post("/api/papers/{paper_id}/restore", paper_restore_api)
app.router.add_post("/api/papers/{paper_id}/review-check", paper_review_check_api)
app.router.add_post("/api/papers/{paper_id}/preview", paper_preview_api)
app.router.add_post("/api/papers/{paper_id}/save", paper_save_api)
app.router.add_post("/api/papers/{paper_id}/compile", paper_compile_api)
app.router.add_get("/api/sessions/{name}", sessions_api)
app.router.add_post("/api/sessions/{name}", sessions_api)
app.router.add_post("/api/upload", upload_api)
app.router.add_get("/api/groups", groups_list_api)
app.router.add_post("/api/groups", groups_list_api)
app.router.add_get("/api/groups/{gid}", group_detail_api)
app.router.add_post("/api/groups/{gid}", group_detail_api)
app.router.add_patch("/api/groups/{gid}", group_detail_api)
app.router.add_delete("/api/groups/{gid}", group_detail_api)
app.router.add_post("/api/groups/{gid}/send", group_send_api)
app.router.add_post("/api/groups/{gid}/stop", group_stop_api)
app.router.add_post("/api/groups/{gid}/dispatch", group_dispatch_api)
app.router.add_get("/ws/group/{gid}", group_ws)
app.router.add_get("/ws/gpu", gpu_ws)
app.router.add_get("/api/notify", notify_api)
app.router.add_post("/api/notify", notify_api)
app.router.add_post("/api/presence", presence_api)
app.router.add_get("/api/push/vapid", push_vapid_api)
app.router.add_post("/api/push/subscribe", push_subscribe_api)
app.router.add_post("/api/push/unsubscribe", push_unsubscribe_api)
app.router.add_get("/chat/{name}", chat)
app.router.add_post("/chat/{name}", chat)
app.router.add_get("/ws/chat/{name}", chat_ws)
app.router.add_get("/terminal/{name}", terminal)


async def _start_bg(application):
    application["notify_watcher"] = asyncio.create_task(watcher_loop())


async def _stop_bg(application):
    task = application.get("notify_watcher")
    if task:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


app.on_startup.append(_start_bg)
app.on_cleanup.append(_stop_bg)

if __name__ == "__main__":
    print(f"Ming AgentDesk listening on http://{HOST}:{PORT} (workspace: {PROJECT})")
    web.run_app(app, host=HOST, port=PORT, shutdown_timeout=2)
