"""Presence-aware native Web Push + multi-channel notification engine for Ming AgentDesk.

Policy:
- Never pushes when the master switch is OFF.
- When `only_when_away` is ON, automatically suppresses push whenever any browser tab is
  actively focused in the foreground; pushes immediately once you leave / lock phone / background.
- Primary channel: native RFC 8291/8292 Web Push (Desktop Chrome + iOS 16.4+ Safari PWA).
- Optional secondary channels: Bark, PushPlus, Server酱, WeCom webhook.
"""
import asyncio
import json
import os
import re
import time

from aiohttp import ClientSession, ClientTimeout, web
from chat import AGENT_META, TOOLS, capture_snapshot
from config import PUBLIC_URL, ROOT, same_origin
from webpush import (
    get_vapid_public_key,
    load_subscriptions,
    push_to_all_devices,
    remove_subscription,
    upsert_subscription,
)

CONFIG_FILE = ROOT / ".notify_config.json"
VALID_CHANNELS = ("webpush", "bark", "pushplus", "serverchan", "wecom")

DEFAULT_CONFIG = {
    "enabled": False,
    "channel": "webpush",
    "target": "",
    "min_busy_sec": 20,
    "only_when_away": True,
    "cooldown_sec": 60,
    "desk_url": PUBLIC_URL,
}

_CLIENTS = {}
_LAST_USER_ACTION_TS = 0.0
_LAST_SENT_BY_KEY = {}
_AGENT_STATE = {}
_PRESENCE_TTL = 55.0
_ACTION_GRACE_SEC = 30.0


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    try:
        if CONFIG_FILE.is_file():
            raw = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for k in DEFAULT_CONFIG:
                    if k in raw:
                        cfg[k] = raw[k]
    except Exception:
        pass
    cfg["enabled"] = bool(cfg.get("enabled"))
    cfg["only_when_away"] = bool(cfg.get("only_when_away", True))
    if cfg.get("channel") not in VALID_CHANNELS:
        cfg["channel"] = "webpush"
    try:
        cfg["min_busy_sec"] = max(0, min(600, int(cfg.get("min_busy_sec", 20))))
    except Exception:
        cfg["min_busy_sec"] = 20
    try:
        cfg["cooldown_sec"] = max(5, min(600, int(cfg.get("cooldown_sec", 25))))
    except Exception:
        cfg["cooldown_sec"] = 25
    cfg["target"] = str(cfg.get("target") or "").strip()
    cfg["desk_url"] = str(cfg.get("desk_url") or PUBLIC_URL).strip() or PUBLIC_URL
    return cfg


def save_config(patch):
    cfg = load_config()
    for k in DEFAULT_CONFIG:
        if k in patch:
            cfg[k] = patch[k]
    if cfg.get("channel") not in VALID_CHANNELS:
        cfg["channel"] = "webpush"
    cfg["enabled"] = bool(cfg["enabled"])
    cfg["only_when_away"] = bool(cfg["only_when_away"])
    cfg["min_busy_sec"] = max(0, min(600, int(cfg.get("min_busy_sec", 20))))
    cfg["cooldown_sec"] = max(5, min(600, int(cfg.get("cooldown_sec", 25))))
    cfg["target"] = str(cfg.get("target") or "").strip()

    tmp = CONFIG_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(CONFIG_FILE)
    os.chmod(CONFIG_FILE, 0o600)
    return cfg


def note_user_activity():
    global _LAST_USER_ACTION_TS
    _LAST_USER_ACTION_TS = time.time()


def update_presence(client_id, visible):
    now = time.time()
    cid = str(client_id or "").strip()[:64]
    if not cid:
        return
    if visible:
        _CLIENTS[cid] = {"visible": True, "ts": now}
    else:
        _CLIENTS.pop(cid, None)
    stale = [k for k, v in _CLIENTS.items() if (now - v["ts"]) > _PRESENCE_TTL]
    for k in stale:
        _CLIENTS.pop(k, None)


def is_user_in_foreground():
    now = time.time()
    stale = [k for k, v in _CLIENTS.items() if (now - v["ts"]) > _PRESENCE_TTL]
    for k in stale:
        _CLIENTS.pop(k, None)
    if any(v.get("visible") for v in _CLIENTS.values()):
        return True
    if _LAST_USER_ACTION_TS and (now - _LAST_USER_ACTION_TS) < _ACTION_GRACE_SEC:
        return True
    return False


def _mask_secret(val):
    s = str(val or "").strip()
    if not s:
        return ""
    if len(s) <= 8:
        return "****"
    return s[:4] + "****" + s[-4:]


def _clean_snippet(text, limit=260):
    s = str(text or "").strip()
    s = re.sub(r"```[\s\S]*?```", "[代码块]", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    if len(s) > limit:
        s = s[:limit].rstrip() + "…"
    return s


def _plain_snippet(text, limit=180):
    s = _clean_snippet(text, limit=limit)
    s = re.sub(r"[*_`#>]+", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


async def _deliver(channel, target, title, body, desk_url):
    md_lines = [body.strip()] if body else []
    if desk_url:
        md_lines.append(f"\n> [Open Ming AgentDesk]({desk_url})")
    md_body = "\n".join(md_lines).strip()

    async with ClientSession(timeout=ClientTimeout(total=10)) as sess:
        if channel == "pushplus":
            payload = {"token": target, "title": title[:80], "content": md_body or title, "template": "markdown"}
            async with sess.post("https://www.pushplus.plus/send", json=payload) as resp:
                raw = await resp.text()
                data = json.loads(raw) if resp.status == 200 else {}
                if resp.status != 200 or data.get("code") != 200:
                    return False, f"PushPlus 错误: {data.get('msg') or raw[:120]}"
                return True, "ok"

        if channel == "bark":
            url = target.rstrip("/")
            if not url.startswith(("http://", "https://")):
                url = "https://api.day.app/" + url
            payload = {
                "title": title[:80],
                "body": _plain_snippet(body or title, 220),
                "group": "Ming AgentDesk",
                "isArchive": 1,
            }
            if desk_url:
                payload["url"] = desk_url
            async with sess.post(url, json=payload) as resp:
                raw = await resp.text()
                data = json.loads(raw) if resp.status == 200 else {}
                if resp.status != 200 or data.get("code") != 200:
                    return False, f"Bark 错误: {data.get('message') or raw[:120]}"
                return True, "ok"

        if channel == "serverchan":
            key = target.strip()
            url = key if key.startswith(("http://", "https://")) else f"https://sctapi.ftqq.com/{key}.send"
            async with sess.post(url, data={"title": title[:80], "desp": md_body or title}) as resp:
                raw = await resp.text()
                data = json.loads(raw) if resp.status == 200 else {}
                if resp.status != 200 or data.get("code") != 0:
                    return False, f"Server酱 错误: {data.get('message') or raw[:120]}"
                return True, "ok"

        if channel == "wecom":
            content = f"### {title}\n{md_body}" if md_body else f"### {title}"
            while len(content.encode("utf-8")) > 3900:
                content = content[:-80] + "…"
            payload = {"msgtype": "markdown", "markdown": {"content": content}}
            async with sess.post(target, json=payload) as resp:
                raw = await resp.text()
                data = json.loads(raw) if resp.status == 200 else {}
                if resp.status != 200 or data.get("errcode") != 0:
                    return False, f"企业微信错误: {data.get('errmsg') or raw[:120]}"
                return True, "ok"

    return False, f"Unsupported channel: {channel}"


async def send_notification(title, body, *, key=None, force=False):
    cfg = load_config()
    subs = load_subscriptions()
    target = cfg["target"]
    channel = cfg["channel"]
    has_webpush = bool(subs)
    has_ext = bool(channel != "webpush" and target)

    if not has_webpush and not has_ext:
        return False, "尚未订阅本机浏览器通知，也未配置第三方通道"
    if not force:
        if not cfg["enabled"]:
            return False, "通知开关已关闭"
        if cfg["only_when_away"] and is_user_in_foreground():
            return False, "用户当前在网页前台，跳过推送"
        if key:
            now = time.time()
            last = _LAST_SENT_BY_KEY.get(key, 0.0)
            if (now - last) < cfg["cooldown_sec"]:
                return False, "冷却期内跳过重复推送"
            _LAST_SENT_BY_KEY[key] = now

    results = []
    any_ok = False

    if has_webpush:
        ok_n, tot_n, errs = await push_to_all_devices(
            title,
            _plain_snippet(body or title, 220),
            url=cfg.get("desk_url") or "/",
            tag=key or "ming-agentdesk",
        )
        if ok_n > 0:
            any_ok = True
            results.append(f"已推送到 {ok_n}/{tot_n} 台浏览器设备")
        elif errs:
            results.append("; ".join(errs[:2]))

    if has_ext:
        try:
            ok_ext, msg_ext = await _deliver(channel, target, title, body, cfg.get("desk_url"))
            if ok_ext:
                any_ok = True
                results.append(f"{channel} 发送成功")
            else:
                results.append(msg_ext)
        except Exception as exc:
            results.append(f"{channel} 异常: {exc}")

    return any_ok, "；".join(results) or ("ok" if any_ok else "发送失败")


async def notify_group_round_done(title, targets, mode, summaries):
    who = "、".join(AGENT_META.get(a, {}).get("label", a) for a in targets)
    mode_lbl = "接力" if mode == "sequential" else "并发"
    body_lines = [f"**议题**：{title}", f"**发言**：{who}（{mode_lbl}）"]
    for ag, txt in summaries[:4]:
        lbl = AGENT_META.get(ag, {}).get("label", ag)
        body_lines.append(f"- **{lbl}**：{_clean_snippet(txt, 90)}")
    await send_notification(
        f"内阁会议已有新回复 · {title[:24]}",
        "\n".join(body_lines),
        key=f"group:{title}",
    )


async def _poll_once(initialized):
    cfg = load_config()
    if not cfg["enabled"]:
        return
    if not load_subscriptions() and not (cfg["channel"] != "webpush" and cfg["target"]):
        return

    now = time.time()
    for name in TOOLS:
        try:
            snap = await capture_snapshot(name, limit=20)
        except Exception:
            continue
        if snap is None:
            continue

        meta = AGENT_META[name]
        badge = f"{meta['short']}部 · {meta['label']}"
        busy = bool(snap.get("busy"))
        alert = snap.get("alert") or {}
        alert_kind = alert.get("kind") or ""
        msgs = snap.get("messages") or []
        last_assist = next((m for m in reversed(msgs) if m.get("role") == "assistant"), None)
        assist_sig = (last_assist.get("text", "")[:160] if last_assist else "")
        has_options = bool(last_assist and last_assist.get("options"))
        st = _AGENT_STATE.get(name)

        if st is None:
            _AGENT_STATE[name] = {
                "busy": busy,
                "busy_since": now if busy else None,
                "last_busy_dur": 0.0,
                "idle_ticks": 0 if busy else 2,
                "last_assist_sig": assist_sig,
                "last_alert_kind": alert_kind,
            }
            continue

        was_busy = st["busy"]
        if busy and not was_busy:
            st["busy_since"] = now
            st["last_busy_dur"] = 0.0
            st["idle_ticks"] = 0
        elif busy:
            st["idle_ticks"] = 0
        else:
            if was_busy and st.get("busy_since"):
                st["last_busy_dur"] = now - st["busy_since"]
                st["busy_since"] = None
            st["idle_ticks"] = st.get("idle_ticks", 0) + 1
        st["busy"] = busy

        if not initialized:
            st["last_assist_sig"] = assist_sig
            st["last_alert_kind"] = alert_kind
            continue

        if alert_kind in ("prompt", "locked") and alert_kind != st["last_alert_kind"]:
            st["last_alert_kind"] = alert_kind
            await send_notification(
                f"需要你处理 · {badge}",
                f"**状态**：{alert.get('title') or '等待确认'}\n**说明**：{alert.get('detail') or ''}",
                key=f"alert:{name}:{alert_kind}",
            )
            continue
        if not alert_kind:
            st["last_alert_kind"] = ""

        # Require 2 consecutive idle polls (~8s) to avoid false notifications during brief mid-turn tool flickers
        if not busy and st["idle_ticks"] >= 2 and assist_sig and assist_sig != st["last_assist_sig"]:
            st["last_assist_sig"] = assist_sig
            busy_dur = float(st.get("last_busy_dur") or 0.0)
            st["last_busy_dur"] = 0.0
            sess_title = snap.get("session_title") or "当前会话"
            snippet = _clean_snippet(last_assist.get("text", ""), 260)
            if has_options:
                opts = " / ".join(last_assist.get("options")[:3])
                await send_notification(
                    f"等你拍板 · {badge}",
                    f"**会话**：{sess_title}\n**选项**：{opts}\n\n{snippet}",
                    key=f"agent:{name}",
                )
            elif busy_dur >= cfg["min_busy_sec"]:
                dur_str = f"{int(round(busy_dur))}s" if busy_dur < 120 else f"{busy_dur / 60:.1f} 分钟"
                await send_notification(
                    f"任务完成 · {badge}（耗时 {dur_str}）",
                    f"**会话**：{sess_title}\n\n{snippet}",
                    key=f"agent:{name}",
                )


async def watcher_loop():
    initialized = False
    while True:
        try:
            await _poll_once(initialized)
            initialized = True
        except asyncio.CancelledError:
            break
        except Exception:
            pass
        await asyncio.sleep(4.0)


# ---------------- HTTP API Handlers ----------------


def _public_cfg(cfg):
    subs = load_subscriptions()
    return {
        "enabled": cfg["enabled"],
        "channel": cfg["channel"],
        "has_target": bool(cfg["target"]),
        "target_masked": _mask_secret(cfg["target"]),
        "min_busy_sec": cfg["min_busy_sec"],
        "only_when_away": cfg["only_when_away"],
        "in_foreground": is_user_in_foreground(),
        "active_clients": len(_CLIENTS),
        "push_count": len(subs),
        "push_devices": [{"label": s.get("label") or "Browser", "updated_at": s.get("updated_at") or 0} for s in subs],
        "vapid_public_key": get_vapid_public_key(),
    }


async def push_vapid_api(req):
    return web.json_response({"public_key": get_vapid_public_key()}, headers={"Cache-Control": "no-store"})


async def push_subscribe_api(req):
    if not same_origin(req):
        raise web.HTTPForbidden()
    packet = await req.json()
    sub = packet.get("subscription") or {}
    label = str(packet.get("label") or "").strip()
    try:
        upsert_subscription(sub, label=label)
    except ValueError as exc:
        raise web.HTTPBadRequest(text=str(exc))
    cfg = save_config({"enabled": True})
    return web.json_response({"ok": True, **_public_cfg(cfg)}, headers={"Cache-Control": "no-store"})


async def push_unsubscribe_api(req):
    if not same_origin(req):
        raise web.HTTPForbidden()
    packet = await req.json()
    endpoint = str(packet.get("endpoint") or "").strip()
    remove_subscription(endpoint)
    return web.json_response({"ok": True, **_public_cfg(load_config())}, headers={"Cache-Control": "no-store"})


async def notify_api(req):
    if req.method == "GET":
        return web.json_response(_public_cfg(load_config()), headers={"Cache-Control": "no-store"})
    if not same_origin(req):
        raise web.HTTPForbidden()

    packet = await req.json()
    action = packet.get("action") or "save"

    if action == "test":
        patch = {}
        if packet.get("channel") in VALID_CHANNELS:
            patch["channel"] = packet["channel"]
        temp_target = str(packet.get("target") or "").strip()
        if temp_target:
            patch["target"] = temp_target
        if patch:
            save_config(patch)
        ok, msg = await send_notification(
            "Ming AgentDesk · 推送已连通",
            "测试通知发送成功！你在网页前台时不会打扰，切后台或锁屏后自动通知你。",
            force=True,
        )
        return web.json_response({"ok": ok, "message": msg}, status=200 if ok else 400)

    patch = {}
    if "enabled" in packet:
        patch["enabled"] = bool(packet["enabled"])
    if "channel" in packet and packet["channel"] in VALID_CHANNELS:
        patch["channel"] = packet["channel"]
    if "only_when_away" in packet:
        patch["only_when_away"] = bool(packet["only_when_away"])
    if "min_busy_sec" in packet:
        patch["min_busy_sec"] = packet["min_busy_sec"]
    if "target" in packet:
        val = str(packet["target"] or "").strip()
        if val:
            patch["target"] = val
    cfg = save_config(patch)
    return web.json_response({"ok": True, **_public_cfg(cfg)}, headers={"Cache-Control": "no-store"})


async def presence_api(req):
    if not same_origin(req):
        raise web.HTTPForbidden()
    try:
        raw = await req.text()
        packet = json.loads(raw) if raw else {}
    except Exception:
        packet = {}
    update_presence(packet.get("client_id"), bool(packet.get("visible")))
    return web.json_response({"ok": True, "in_foreground": is_user_in_foreground()})
