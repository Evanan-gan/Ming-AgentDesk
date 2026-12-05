"""Lightweight environment & .env loader for Ming AgentDesk (zero external deps)."""
import json
import os
import shlex
from pathlib import Path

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


def same_origin(req):
    origin = req.headers.get("Origin")
    if not origin:
        return True
    return origin in (f"http://{req.host}", f"https://{req.host}")
