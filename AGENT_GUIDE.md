# AGENT_GUIDE.md — Automated Deployment Guide for AI Coding Agents

> **For Human Users**: Paste this single prompt into your Claude Code, Codex CLI, Antigravity, or Cursor session:
> ```text
> Clone https://github.com/Evanan-gan/Ming-AgentDesk and deploy it on this machine following AGENT_GUIDE.md.
> ```

---

## 1. Mission & Non-Negotiable Security Rules

You are deploying **Ming AgentDesk**, an open-source end-to-end research collaboration workspace (`/` Multi-Agent Chat & Cabinet Meetings, `/papers` Academic Paper Studio, `/calendar` Research Calendar & Tasks, `/hub` Personal Assistant Hub).

**Hard constraints (NEVER violate):**
1. **Loopback-only by default**: Keep `DESK_HOST=127.0.0.1` unless the user explicitly asks for LAN/reverse-proxy access. Never bind `0.0.0.0` on a shared lab server.
2. **Zero API keys stored**: Never ask for or store OpenAI/Anthropic/Gemini API keys in `.env`. Ming AgentDesk orchestrates the CLI tools already authenticated in the user's shell (`codex`, `claude`, `agy`, local Ollama/vLLM wrappers).
3. **Host allowlist**: Only add custom hostnames to `DESK_ALLOWED_HOSTS` / `DESK_PUBLIC_URL` when the user explicitly configures a reverse proxy or Tailscale Serve.
4. **No sudo required**: Use user-level `pip`/`venv`, `npm`, and `systemd --user` (or `nohup`/`tmux` fallback on macOS).

---

## 2. Preflight Environment Check

Run a single shell check to inspect available runtimes and CLI agents:

```bash
python3 --version && node --version && npm --version && tmux -V
for cmd in codex claude agy nvidia-smi latexmk pdftoppm; do
  printf "%-12s: %s\n" "$cmd" "$(command -v $cmd || echo 'missing')"
done
```

- **Required**: Python ≥ 3.10, Node.js ≥ 18 (`npm`), `tmux`.
- **Optional (gracefully degraded if absent)**:
  - `latexmk` + `pdftoppm`: enables one-click PDF compilation and PDF figure preview in `/papers`.
  - `nvidia-smi`: enables local GPU telemetry in the `GPUs Top` modal.

---

## 3. Install Dependencies

```bash
git clone https://github.com/Evanan-gan/Ming-AgentDesk.git
cd Ming-AgentDesk
pip install -r requirements.txt
npm install --no-audit --no-fund
cp -n .env.example .env
```

---

## 4. Configure `.env` (Interactive or Auto-Detected)

Populate `.env` with the user's actual directories and available agents:

| Variable | Purpose | Example |
|---|---|---|
| `DESK_HOST` | Bind address (keep `127.0.0.1`) | `127.0.0.1` |
| `DESK_PORT` | HTTP/WebSocket port | `18766` |
| `DESK_PROJECT` | Default research workspace for agents | `/home/user/Workspace/MyResearch` |
| `DESK_PAPERS_DIR` | Root directory for LaTeX / `.docx` manuscripts (`/papers`) | `/home/user/Papers` |
| `DESK_DATA_DIR` | Persistent state dir for calendar, tasks, and hub caches | `./data` |
| `DESK_TMUX_SOCKET` | Isolated tmux socket name | `ming-agentdesk` |
| `DESK_CMD_CODEX` / `CLAUDE` / `ANTIGRAVITY` / `QWEN` | Override CLI launch command per agent | `codex --dangerously-bypass-approvals-and-sandbox` |
| `DESK_GPU_NODES` | JSON list of local/SSH GPU nodes for `GPUs Top` | See `.env.example` |
| `DESK_HUB_HOSTS` | JSON map of read-only SSH experiment hosts for `/hub` | `{"gpu-1": [["gpu-1"], "nice -n 19 ionice -c3 python3 -"]}` |
| `DESK_PUBLIC_URL` | Optional HTTPS URL (Tailscale Serve / reverse proxy) | `https://desk.tailnet.ts.net` |

---

## 5. Run as a Persistent User Service (Linux `systemd --user`)

Create `~/.config/systemd/user/ming-agentdesk.service`:

```ini
[Unit]
Description=Ming AgentDesk — End-to-End Research Collaboration Workspace
After=network.target

[Service]
Type=simple
WorkingDirectory=%h/Ming-AgentDesk
ExecStart=/usr/bin/env python3 %h/Ming-AgentDesk/server.py
Restart=on-failure
RestartSec=3
KillMode=process

[Install]
WantedBy=default.target
```

> **Tip**: `KillMode=process` ensures restarting the web server never kills running `tmux` agent sessions.

Enable and start:

```bash
systemctl --user daemon-reload
systemctl --user enable --now ming-agentdesk.service
```

---

## 6. Verification Checklist (Must Pass All)

Verify the server is running and all 4 workspace modules + self-hosted fonts return HTTP 200:

```bash
for path in / /papers /calendar /hub /fonts.css /api/overview /api/papers /api/calendar; do
  printf "%-18s -> %s\n" "$path" "$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:18766$path)"
done
```

Expected: every route returns `200`.

---

## 7. Remote Access Handoff to User

Give the user the exact one-line SSH port-forwarding command (safe for shared lab servers):
- **Desktop**: `ssh -N -L 18766:127.0.0.1:18766 <server-alias>` → open `http://127.0.0.1:18766`
- **Private Tailscale (single-user / rootless)**: `tailscale serve --bg http://127.0.0.1:18766` and add the `*.ts.net` hostname to `DESK_PUBLIC_URL` in `.env`, then restart `ming-agentdesk.service`.
