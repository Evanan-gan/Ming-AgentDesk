"""On-demand real-time multi-node GPU monitor (gpustat / nvtop style) for Ming AgentDesk.

Strictly lifecycle-bound to active WebSocket connections:
- Starts polling ONLY when a user opens the GPU modal (/ws/gpu).
- Immediately cancels polling and terminates any in-flight probes when the modal closes.
- Defaults to probing the local machine's GPUs; configure DESK_GPU_NODES in .env to monitor
  multiple Linux/Windows SSH GPU servers simultaneously.
"""
import asyncio
import getpass
import json
import os
import re
import time

from aiohttp import web, WSMsgType
from config import GPU_NODES, same_origin

CURRENT_USER = os.environ.get("USER") or getpass.getuser()

LINUX_CMD = (
    "nvidia-smi --query-gpu=index,name,temperature.gpu,utilization.gpu,memory.used,memory.total,power.draw,power.limit,uuid "
    "--format=csv,noheader,nounits; "
    "echo '===APPS==='; "
    "nvidia-smi --query-compute-apps=gpu_uuid,pid,used_memory --format=csv,noheader,nounits; "
    "echo '===PS==='; "
    "ps -eo pid=,user=,comm="
)

WINDOWS_CMD = (
    "nvidia-smi --query-gpu=index,name,temperature.gpu,utilization.gpu,memory.used,memory.total,power.draw,power.limit,uuid "
    "--format=csv,noheader,nounits && echo ===APPS=== && "
    "nvidia-smi --query-compute-apps=gpu_uuid,pid,process_name,used_memory --format=csv,noheader,nounits"
)


def _short_gpu_name(raw):
    s = str(raw or "").strip()
    s = re.sub(r"^NVIDIA\s+", "", s, flags=re.I)
    s = re.sub(r"\s+Blackwell Max-Q Workstation Edition", "", s, flags=re.I)
    s = re.sub(r"^GeForce\s+", "", s, flags=re.I)
    return s.strip() or "GPU"


def _to_float(val):
    try:
        return float(str(val).strip())
    except Exception:
        return None


def _to_int(val):
    f = _to_float(val)
    return int(round(f)) if f is not None else None


def _parse_linux_output(text):
    parts = text.split("===APPS===")
    gpu_block = parts[0]
    rest = parts[1] if len(parts) > 1 else ""
    rest_parts = rest.split("===PS===")
    app_block = rest_parts[0]
    ps_block = rest_parts[1] if len(rest_parts) > 1 else ""

    pid_info = {}
    for ln in ps_block.splitlines():
        cols = ln.strip().split(None, 2)
        if len(cols) >= 3:
            pid_info[cols[0]] = (cols[1], cols[2])

    gpus = []
    by_uuid = {}
    for ln in gpu_block.splitlines():
        cols = [c.strip() for c in ln.split(",")]
        if len(cols) < 9:
            continue
        idx = _to_int(cols[0])
        if idx is None:
            continue
        g = {
            "index": idx,
            "name": _short_gpu_name(cols[1]),
            "temp": _to_int(cols[2]),
            "util": _to_int(cols[3]),
            "mem_used": _to_int(cols[4]) or 0,
            "mem_total": _to_int(cols[5]) or 1,
            "power_draw": _to_float(cols[6]),
            "power_limit": _to_float(cols[7]),
            "procs": [],
        }
        gpus.append(g)
        by_uuid[cols[8]] = g

    for ln in app_block.splitlines():
        cols = [c.strip() for c in ln.split(",")]
        if len(cols) < 3:
            continue
        uuid_s, pid_s, mem_s = cols[0], cols[1], cols[2]
        target = by_uuid.get(uuid_s)
        if not target:
            continue
        user, comm = pid_info.get(pid_s, ("?", "proc"))
        target["procs"].append(
            {
                "pid": pid_s,
                "user": user,
                "cmd": comm[:24],
                "mem": _to_int(mem_s) or 0,
                "mine": user == CURRENT_USER,
            }
        )
    for g in gpus:
        g["procs"].sort(key=lambda x: (0 if x["mine"] else 1, -x["mem"]))
    return gpus


def _parse_windows_output(text):
    parts = text.split("===APPS===")
    gpu_block = parts[0]
    app_block = parts[1] if len(parts) > 1 else ""

    gpus = []
    by_uuid = {}
    for ln in gpu_block.splitlines():
        cols = [c.strip() for c in ln.split(",")]
        if len(cols) < 9:
            continue
        idx = _to_int(cols[0])
        if idx is None:
            continue
        g = {
            "index": idx,
            "name": _short_gpu_name(cols[1]),
            "temp": _to_int(cols[2]),
            "util": _to_int(cols[3]),
            "mem_used": _to_int(cols[4]) or 0,
            "mem_total": _to_int(cols[5]) or 1,
            "power_draw": _to_float(cols[6]),
            "power_limit": _to_float(cols[7]),
            "procs": [],
        }
        gpus.append(g)
        by_uuid[cols[8]] = g

    skip_names = {
        "dwm.exe",
        "explorer.exe",
        "searchapp.exe",
        "shellexperiencehost.exe",
        "textinputhost.exe",
        "startmenuexperiencehost.exe",
        "msedgewebview2.exe",
        "systemsettings.exe",
        "phoneexperiencehost.exe",
        "chrome.exe",
    }
    for ln in app_block.splitlines():
        cols = [c.strip() for c in ln.split(",")]
        if len(cols) < 4:
            continue
        uuid_s, pid_s, pname, mem_s = cols[0], cols[1], cols[2], cols[3]
        target = by_uuid.get(uuid_s)
        if not target:
            continue
        base = pname.replace("\\", "/").split("/")[-1]
        if base.lower() in skip_names:
            continue
        target["procs"].append(
            {
                "pid": pid_s,
                "user": "win",
                "cmd": base[:24],
                "mem": _to_int(mem_s) or 0,
                "mine": base.lower() in ("ollama.exe", "python.exe"),
            }
        )
    return gpus


async def _probe_node(node, active_procs):
    is_local = node.get("local") or node.get("id") in ("local", "localhost")
    node_os = node.get("os", "linux")
    remote_cmd = LINUX_CMD if node_os == "linux" else WINDOWS_CMD

    if is_local:
        cmd = ["bash", "-lc", remote_cmd]
    else:
        cmd = [
            "ssh",
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=4",
            "-o",
            "StrictHostKeyChecking=accept-new",
            node.get("host") or node["id"],
            remote_cmd,
        ]
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        start_new_session=True,
    )
    active_procs.add(proc)
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=7.5)
    except asyncio.TimeoutError:
        try:
            os.killpg(proc.pid, 9)
        except Exception:
            proc.kill()
        return {**node, "online": False, "error": "连接超时", "gpus": []}
    except asyncio.CancelledError:
        try:
            os.killpg(proc.pid, 15)
        except Exception:
            proc.terminate()
        raise
    finally:
        active_procs.discard(proc)

    raw = stdout.decode("utf-8", errors="replace")
    gpus = _parse_linux_output(raw) if node_os == "linux" else _parse_windows_output(raw)
    if not gpus:
        err = stderr.decode("utf-8", errors="replace").strip().splitlines()
        msg = next(
            (
                l
                for l in reversed(err)
                if l.strip()
                and "WARNING" not in l
                and "store now" not in l
                and "post-quantum" not in l
                and "openssh.com" not in l
                and "server may need" not in l
            ),
            "离线或未检测到 NVIDIA GPU",
        )
        return {**node, "online": False, "error": msg[:80], "gpus": []}
    return {**node, "online": True, "error": None, "gpus": gpus}


async def collect_gpu_snapshot(active_procs):
    nodes = await asyncio.gather(*(_probe_node(n, active_procs) for n in GPU_NODES))
    total_gpus = sum(len(n["gpus"]) for n in nodes)
    free_gpus = sum(
        1
        for n in nodes
        for g in n["gpus"]
        if (g.get("util") or 0) < 15 and (g["mem_used"] / max(1, g["mem_total"])) < 0.25
    )
    mine_procs = sum(1 for n in nodes for g in n["gpus"] for p in g["procs"] if p.get("mine"))
    return {
        "ts": int(time.time()),
        "total_gpus": total_gpus,
        "free_gpus": free_gpus,
        "mine_procs": mine_procs,
        "nodes": nodes,
    }


async def gpu_ws(req):
    """On-demand GPU monitor WebSocket; stops immediately when client disconnects."""
    if not same_origin(req, require_origin=True):
        raise web.HTTPForbidden()
    ws = web.WebSocketResponse(heartbeat=20, max_msg_size=16384)
    await ws.prepare(req)

    active_procs = set()
    wake_ev = asyncio.Event()

    async def poller():
        while not ws.closed:
            snap = await collect_gpu_snapshot(active_procs)
            if ws.closed:
                break
            await ws.send_json({"type": "gpu", "data": snap})
            wake_ev.clear()
            try:
                await asyncio.wait_for(wake_ev.wait(), timeout=3.0)
            except asyncio.TimeoutError:
                pass

    task = asyncio.create_task(poller())
    try:
        async for msg in ws:
            if msg.type == WSMsgType.TEXT:
                try:
                    pkt = json.loads(msg.data)
                    if pkt.get("type") == "refresh":
                        wake_ev.set()
                    elif pkt.get("type") == "ping":
                        await ws.send_json({"type": "pong"})
                except Exception:
                    pass
            elif msg.type in (WSMsgType.ERROR, WSMsgType.CLOSE):
                break
    finally:
        task.cancel()
        for proc in list(active_procs):
            try:
                os.killpg(proc.pid, 15)
            except Exception:
                try:
                    proc.terminate()
                except Exception:
                    pass
        await asyncio.gather(task, return_exceptions=True)
        active_procs.clear()
    return ws
