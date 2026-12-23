"""Lightweight environment & .env loader for Ming AgentDesk (zero external deps)."""
import json
import os
import shlex
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent


def _load_dotenv():
    env_file = ROOT / ".env"
    if not env_file.is_file():
        return
    try:
        for raw in env_file.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k and k not in os.environ:
                os.environ[k] = v
    except OSError:
        pass


_load_dotenv()

HOST = os.environ.get("DESK_HOST", "127.0.0.1").strip() or "127.0.0.1"
PORT = int(os.environ.get("DESK_PORT", "18766"))
TMUX_SOCKET = os.environ.get("DESK_TMUX_SOCKET", "ming-agentdesk").strip() or "ming-agentdesk"

_proj_env = os.environ.get("DESK_PROJECT", "").strip()
PROJECT = Path(_proj_env).expanduser().resolve() if _proj_env else Path.cwd().resolve()

_papers_env = os.environ.get("DESK_PAPERS_DIR", "").strip()
PAPERS_DIR = Path(_papers_env).expanduser().resolve() if _papers_env else (PROJECT / "papers").resolve()

_data_env = os.environ.get("DESK_DATA_DIR", "").strip()
DATA_DIR = Path(_data_env).expanduser().resolve() if _data_env else (ROOT / "data").resolve()


def _load_hub_hosts():
    raw = os.environ.get("DESK_HUB_HOSTS", "").strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        pass
    return {}


HUB_HOSTS = _load_hub_hosts()

PUBLIC_URL = os.environ.get("DESK_PUBLIC_URL", "").strip() or f"http://{HOST}:{PORT}"
VAPID_SUBJECT = os.environ.get("DESK_VAPID_SUBJECT", "").strip() or "mailto:admin@localhost"

DEFAULT_GPU_NODES = [
    {"id": "local", "label": "Local Machine", "os": "linux", "desc": "Local GPU", "local": True},
]


def _load_gpu_nodes():
    raw = os.environ.get("DESK_GPU_NODES", "").strip()
    if not raw:
        return list(DEFAULT_GPU_NODES)
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list) and parsed:
            cleaned = []
            for item in parsed:
                if not isinstance(item, dict):
                    continue
                nid = str(item.get("id") or "").strip()
                if not nid:
                    continue
                node = {
                    "id": nid,
                    "label": str(item.get("label") or nid).strip(),
                    "os": "windows" if str(item.get("os", "linux")).lower() == "windows" else "linux",
                    "desc": str(item.get("desc") or "").strip(),
                }
                if item.get("local") or nid == "local":
                    node["local"] = True
                if item.get("host"):
                    node["host"] = str(item["host"]).strip()
                cleaned.append(node)
            if cleaned:
                return cleaned
    except Exception:
        pass
    return list(DEFAULT_GPU_NODES)


GPU_NODES = _load_gpu_nodes()

DEFAULT_AGENT_COMMANDS = {
    "codex": ["codex", "--dangerously-bypass-approvals-and-sandbox"],
    "claude": ["claude", "--dangerously-skip-permissions"],
    "antigravity": ["agy", "--dangerously-skip-permissions"],
    "qwen": ["codex", "--dangerously-bypass-approvals-and-sandbox"],
}


def agent_command(name):
    env_key = f"DESK_CMD_{name.upper()}"
    override = os.environ.get(env_key, "").strip()
    if override:
        if override.startswith("["):
            try:
                parsed = json.loads(override)
                if isinstance(parsed, list) and all(isinstance(x, str) for x in parsed) and parsed:
                    return parsed
            except Exception:
                pass
        return shlex.split(override)
    if name not in DEFAULT_AGENT_COMMANDS:
        raise ValueError(f"Unknown agent: {name}")
    return list(DEFAULT_AGENT_COMMANDS[name])


def _build_allowed_hosts(host, port, public_url_env, extra_raw):
    allowed = set()

    def _add_host_port(h):
        h = (h or "").strip().lower()
        if not h or h in ("0.0.0.0", "::", "[::]", "*"):
            return
        if ":" in h and not h.startswith("["):
            h = f"[{h}]"
        allowed.add(f"{h}:{port}")
        if port in (80, 443):
            allowed.add(h)

    for local_host in ("127.0.0.1", "localhost", "::1"):
        _add_host_port(local_host)
    _add_host_port(host)

    if public_url_env:
        parsed = urlsplit(public_url_env)
        if parsed.netloc:
            allowed.add(parsed.netloc.lower())

    for item in (extra_raw or "").split(","):
        entry = item.strip().lower()
        if not entry or entry == "*":
            continue
        if "://" in entry:
            entry = urlsplit(entry).netloc.lower()
        else:
            entry = entry.rstrip("/")
        if entry:
            allowed.add(entry)

    return frozenset(allowed)


ALLOWED_HOSTS = _build_allowed_hosts(
    HOST,
    PORT,
    os.environ.get("DESK_PUBLIC_URL", "").strip(),
    os.environ.get("DESK_ALLOWED_HOSTS", "").strip(),
)


def request_host(req):
    """Return the normalized Host header if unique and in ALLOWED_HOSTS, else None."""
    hosts = req.headers.getall("Host", [])
    if len(hosts) != 1:
        return None
    host = hosts[0].strip().lower()
    return host if host in ALLOWED_HOSTS else None


def same_origin(req, *, require_origin=False):
    host = request_host(req)
    if not host:
        return False
    origin = req.headers.get("Origin")
    if not origin:
        return not require_origin
    return origin.strip().lower() in (f"http://{host}", f"https://{host}")
