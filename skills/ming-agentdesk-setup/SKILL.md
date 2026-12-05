---
name: ming-agentdesk-setup
description: Install, configure, customize, and run Ming AgentDesk (multi-agent collaboration & cabinet meeting web workspace) on a user's workstation.
---

# Ming AgentDesk Setup & Customization Skill

Use this skill when the user wants to deploy or customize **Ming AgentDesk** on their own machine.

## 1. Environment Discovery (Read-Only First)

Check what is already installed on the host:
1. Check `python3 --version` (>= 3.10), `tmux -V`, `node -v`, and `npm -v`.
2. Check which agent CLIs are available in `$PATH`:
   - `codex` (OpenAI Codex CLI)
   - `claude` (Claude Code CLI)
   - `agy` (Antigravity CLI)
   - Any local LLM CLI / Ollama wrapper (for the 4th slot, `qwen`)
3. Ask the user for:
   - Their preferred default workspace path (`DESK_PROJECT`)
   - Which agents they want enabled and any custom launch flags (e.g., local Ollama model command)
   - Whether they want local-only access (`127.0.0.1:18766`, default) or a remote-access setup (Tailscale / SSH tunnel / Cloudflare Access)

## 2. Install & Configure

1. In the `Ming-AgentDesk` repository directory:
   - Install Python dependencies: `pip install -r requirements.txt` (prefer the user's venv/conda if they use one).
   - Install frontend vendor libraries: `npm install`.
2. Copy `.env.example` to `.env` and fill in:
   - `DESK_HOST=127.0.0.1`
   - `DESK_PORT=18766` (or user-chosen free port)
   - `DESK_PROJECT=/absolute/path/to/user/workspace`
   - Optional `DESK_CMD_CODEX`, `DESK_CMD_CLAUDE`, `DESK_CMD_ANTIGRAVITY`, `DESK_CMD_QWEN`
3. Start and verify:
   - Run `python3 server.py` (or create a user-level `systemd` service / macOS `launchd` plist if the user wants it persistent in the background).
   - Verify `http://127.0.0.1:<DESK_PORT>` responds with HTTP 200.

## 3. Optional Customizations

If the user asks to personalize the workspace:
- **Brand name / Logo**: Edit `index.html`, `manifest.webmanifest`, and replace `icon.svg`.
- **Agent roles & avatars**: Edit `AGENT_META` in `chat.py` and `AGENTS` in `chat.js` (default uses Ming Six Ministries single-character badges: `兵` / `吏` / `工` / `户`, plus `阁` for Cabinet Meetings).
- **Remote access**: NEVER bind `0.0.0.0` directly to the public internet without strong authentication. Recommend Tailscale Serve, SSH local port forwarding, or Cloudflare Tunnel + Access JWT middleware.
- **Privacy**: Keep `.env`, `.active_sessions.json`, `.session_catalog.json`, `.quota_*.json`, `groups/`, and `uploads/` git-ignored at all times.
