<div align="center">

<img src="./icon.svg" alt="Ming AgentDesk Seal" width="76" height="76" />

# Ming AgentDesk

**An Open-Source End-to-End Research Collaboration Workspace**

*Multi-Agent Cabinet Meetings → Solo Agent Execution → Academic Paper Studio → Personal Assistant Hub → Research Calendar & Deadlines*

[![Agent Guide](https://img.shields.io/badge/AI_Agents-AGENT__GUIDE.md-007aff?style=flat)](./AGENT_GUIDE.md) · **English** | [中文文档](./README_CN.md)

<br/>

![Ming AgentDesk End-to-End Research Workflow Tour](./assets/demo-tour.gif)

*16-second end-to-end tour: Multi-Agent Cabinet Meeting → Solo Execution → Paper Studio → Assistant Hub → Research Calendar → GPU Monitor.*

</div>

---

> **🤖 One-Prompt Deployment for Your AI Agent**: Hand this repository to your Claude Code, Codex CLI, or Antigravity and say: *"Deploy Ming AgentDesk on this machine following [AGENT_GUIDE.md](./AGENT_GUIDE.md)."*

---

## Screenshots

### Grand Secretariat Cabinet Meeting (Light Mode)
*Parallel / Relay multi-agent discussion with shared solo context and one-click **Dispatch ↗** into solo execution.*

![Ming AgentDesk Cabinet Meeting](./assets/demo-cabinet.png)

### Solo Agent Execution, Thinking Timer & Live Steps (Dark Mode)
*Auto-collapsed tool/thinking blocks, minimal inline thinking timer, real-time step progress, and translucent quota status.*

![Ming AgentDesk Solo Dark Mode](./assets/demo-solo-dark.png)

### On-Demand Multi-Node GPU Monitor
*Real-time utilization, VRAM, temperature, power, and per-user jobs — polls only while open, zero background overhead when closed.*

![Ming AgentDesk GPU Monitor](./assets/demo-gpu-monitor.png)

### Academic Paper Studio (`/papers`)
*LaTeX & `.docx` manuscript reader with KaTeX math, figure/table preview, split-screen source editor, one-click `latexmk` PDF compilation, version backups/Diff, and multi-round **Four-Review** score tracking with batch Agent dispatch.*

![Ming AgentDesk Paper Studio](./assets/demo-papers.jpg)

### Research Calendar & Task Manager (`/calendar`)
*Unified weekly/monthly/agenda calendar with color-coded research categories, starred tasks, morning/weekly digest reminders, and natural-language `#schedule` / `#todo` agent capture.*

![Ming AgentDesk Calendar](./assets/demo-calendar.jpg)

### Personal Assistant Hub (`/hub`)
*Central command center aggregating remote read-only experiment scans, GPU node status, automated completion/stall inbox alerts, submission deadlines, and research ledger search.*

![Ming AgentDesk Assistant Hub](./assets/demo-hub.jpg)

---

## Why "Ming"? (The Ming Dynasty Inspiration)

In the **Ming Dynasty (1368–1644)**, imperial governance was organized around a remarkably effective separation of **deliberation** and **execution**:

- **The Grand Secretariat (*Neige* · `内阁`, badge `阁`)** was the inner cabinet where top advisors convened to debate policy, challenge assumptions, synthesize a unified plan, and draft imperial directives.
- **The Six Ministries (*Liubu* · `六部`)** — *Personnel (`吏`)*, *Revenue (`户`)*, *Rites (`礼`)*, *War (`兵`)*, *Justice (`刑`)*, and *Works (`工`)* — were specialized executive departments responsible for carrying out concrete work independently.

**Ming AgentDesk** brings this exact mental model to AI coding agents:

| Badge | Ministry (Ming Dynasty) | Default Agent Slot | Role Metaphor |
| :---: | --- | --- | --- |
| **阁** | **Grand Secretariat (`内阁会议`)** | Multi-Agent Meeting Room | Brainstorm, critique, and converge on a plan together |
| **兵** | **Ministry of War (`兵部`)** | **Codex** | Frontline coding, deep debugging, tactical execution |
| **吏** | **Ministry of Personnel (`吏部`)** | **Claude Code** | Reasoning, coordination, audits, and workflow oversight |
| **工** | **Ministry of Works (`工部`)** | **Antigravity** | Architecture, UI/UX engineering, and system building |
| **户** | **Ministry of Revenue (`户部`)** | **Local Qwen / Local LLM** | Local compute, zero-marginal-cost batch runs |

*(Want all Six Ministries? The codebase is intentionally minimal so you — or your agent — can easily add **礼 Rites** for docs/writing and **刑 Justice** for testing/security review.)*

---

## Key Highlights

- **Multi-Agent Collaboration**: Switch seamlessly between Codex, Claude Code, Antigravity, and a local LLM inside one unified web workspace.
- **Cabinet Meetings → Solo Execution Loop**:
  - Spin up a multi-agent **Cabinet Meeting** without interrupting any running solo agent session.
  - Dynamically add or remove agents mid-meeting, and attach existing solo chat histories as shared background context.
  - Pick who answers on every turn (1 agent, a subset, or everyone) in **Parallel ⚡** (independent perspectives fast) or **Relay ↻** (sequential round-table where later agents read and critique earlier replies).
  - Once a plan is agreed upon, click **Dispatch (`派发执行 ↗`)** to send the task straight into any agent's live solo session.
- **Clean Progress, Zero Clutter**: Verbose thinking and tool outputs auto-collapse into single-line summaries; a minimal inline thinking indicator with a live elapsed timer keeps you informed even before plan steps appear; live task steps render in a real-time progress bar with zero screen flicker; a subtle translucent footer tracks model, context usage, and quota reset times.
- **Chat + Native Terminal Dual View**: Move effortlessly between a clean Markdown chat UI and a full-bleed `tmux` terminal (`xterm.js`) with mouse wheel & mobile touch scrolling; interactive CLI menus (like `/model`) open directly in the terminal so they never get stuck.
- **On-Demand Live GPU Monitor (`GPUs Top`)**: Click the topbar microchip icon to watch real-time GPU utilization, VRAM, temperature, power draw, and per-user running processes across your local machine or multiple Linux/Windows SSH GPU servers. Strictly lifecycle-bound to the modal — **zero background polling when closed**.
- **Academic Paper Studio (`/papers`)**: Auto-discovers LaTeX and `.docx` manuscripts under `DESK_PAPERS_DIR`; renders full academic web views with offline KaTeX math, auto-converted PDF figures, IEEE booktabs tables, double-click paragraph & figure layout editing, split-screen live preview, `latexmk` PDF compilation, full-text number consistency search (`Ctrl+K`), auto-backup Diff & rollback, and a **Four-Review** score tracker with multi-select checklist dispatch straight to one or more Agents.
- **Research Calendar & Tasks (`/calendar`)**: Built-in Week / Month / Agenda calendar with research categories, task checklists, push reminders, and CLI/chat integration so Agents can schedule meetings, deadlines, and todos directly.
- **Personal Assistant Hub (`/hub`)**: Lightweight overview dashboard combining read-only remote experiment cluster scanning (`DESK_HUB_HOSTS`), automated completion/failure/stall alerts in the Assistant Inbox, manuscript submission tracking, literature feed, and searchable experiment ledger.
- **Presence-Aware Native Web Push**: Built-in pure-Python RFC 8291 (`aes128gcm`) + RFC 8292 (`VAPID ES256`) push notifications for **Desktop Chrome/Edge/Firefox** and **iOS 16.4+ Safari Home Screen PWA** — zero third-party push accounts or KYC required. Automatically suppresses notifications while you are actively viewing the page, and alerts you when away/locked for long tasks, Cabinet Meeting completions, or permission prompts (with optional Bark, WeCom, PushPlus, and Server酱 channels).
- **Work From Anywhere**: Mobile PWA-ready layout, one-click **English / 中文 (`EN` / `中`)** bilingual UI switch (auto-detects browser locale), voice-friendly symbol & command shortcut bar, universal file upload (picker, clipboard paste, drag & drop up to 100 MB), and auto-categorized, noise-filtered session history.
- **Apple-Grade Visuals, Self-Hosted Fonts & Fast Transport**: Frosted-glass topbar and floating composer capsule, **100% self-hosted variable fonts** (`Inter`, `JetBrains Mono`, `Source Serif 4` — zero external CDN latency), automatic **Gzip compression** (~70–80% smaller JSON/JS/CSS payloads over mobile/remote links), immutable caching for versioned assets & fonts, and hardened TUI guards (filtering Claude Code auto-compaction summaries, handling Antigravity split-pane sidebars & focus, and dismissing Codex inline autocomplete popups on submit).

---

## Architecture & Philosophy

Ming AgentDesk is intentionally **minimal, hackable, and dependency-light** — pure Python (`aiohttp` + `cryptography`), vanilla HTML/CSS/JS, `tmux`, and `xterm.js`. No database, no frontend build step, and **zero stored API keys**.

It is designed first and foremost as a **working blueprint**: clone it and let *your own coding agent* adapt the commands, ministries, styling, and remote access to fit your exact setup.

```text
Browser / Mobile PWA (index.html + chat.js + desk.css + sw.js)
        │
        ├── WebSocket /ws/chat/{agent}  ──▶  chat.py        ──▶  Native JSONL transcripts + tmux status
        ├── WebSocket /terminal/{agent} ──▶  server.py      ──▶  PTY ⇄ tmux (-L ming-agentdesk)
        ├── WebSocket /ws/group/{gid}   ──▶  groups.py      ──▶  Headless parallel / relay Cabinet runs
        ├── WebSocket /ws/gpu           ──▶  gpu_monitor.py ──▶  On-demand local / SSH nvidia-smi probes
        ├── /api/push/* & /api/presence ──▶  notify.py      ──▶  Presence-aware RFC 8291/8292 Web Push
        └── POST /api/groups/{gid}/dispatch ────────────────▶  One-click handoff to solo tmux session
```

### Zero Token / Credential Leakage
Ming AgentDesk **never stores API keys or tokens**. It simply orchestrates the CLI tools already authenticated on your own workstation (`codex`, `claude`, `agy`, local Ollama wrappers). By default, the server binds **only to `127.0.0.1`** with passwordless local access.

---

## Quick Start (Local Mode)

### Prerequisites
- Linux or macOS with `tmux`, `python3` (>= 3.10), and `node` / `npm`
- At least one CLI agent installed and logged in locally (`codex`, `claude`, `agy`, or a local model CLI)

### 1. Clone & Install

```bash
git clone https://github.com/Evanan-gan/Ming-AgentDesk.git
cd Ming-AgentDesk

# Backend (aiohttp + cryptography for native Web Push)
pip install -r requirements.txt

# Frontend libraries (xterm.js, marked, dompurify)
npm install
```

### 2. Configure `.env`

```bash
cp .env.example .env
# Edit DESK_PROJECT and any custom agent CLI commands in .env
```

| Variable | Default | Description |
| --- | --- | --- |
| `DESK_HOST` | `127.0.0.1` | Bind address (loopback-only by default for safety) |
| `DESK_PORT` | `18766` | HTTP / WebSocket port |
| `DESK_PROJECT` | Current working directory | Default workspace directory for all agents |
| `DESK_TMUX_SOCKET` | `ming-agentdesk` | Isolated `tmux` socket name |
| `DESK_CMD_CODEX` | `codex --dangerously-bypass-approvals-and-sandbox` | Override Codex launch command |
| `DESK_CMD_CLAUDE` | `claude --dangerously-skip-permissions` | Override Claude Code launch command |
| `DESK_CMD_ANTIGRAVITY` | `agy --dangerously-skip-permissions` | Override Antigravity launch command |
| `DESK_CMD_QWEN` | `codex --dangerously-bypass-approvals-and-sandbox` | Override local model launch command |
| `DESK_GPU_NODES` | Local machine GPU | Optional JSON array of local & SSH (`~/.ssh/config`) Linux/Windows GPU nodes for the on-demand GPU monitor |
| `DESK_PUBLIC_URL` | `http://<host>:<port>` | Optional public HTTPS URL used in push notification click-through links |
| `DESK_VAPID_SUBJECT` | `mailto:admin@localhost` | Optional VAPID contact URI (`mailto:` or `https://`) for RFC 8292 Web Push |

### 3. Run

```bash
python3 server.py
```

Open `http://127.0.0.1:18766` in your browser.

---

## Let Your Own Agent Set It Up (Included Skill)

This repository ships with a dedicated setup skill at [`skills/ming-agentdesk-setup/SKILL.md`](./skills/ming-agentdesk-setup/SKILL.md).

Hand this repo to your Claude Code, Codex, or Antigravity and tell it:

> "Read `skills/ming-agentdesk-setup/SKILL.md`, detect which agent CLIs are installed on this machine, configure `.env`, install dependencies, and customize Ming AgentDesk for my workflow."

---

## Optional Remote Access Ideas

By default, Ming AgentDesk listens **only on `127.0.0.1`** and enforces a strict `Host` allowlist + WebSocket `Origin` check (preventing DNS rebinding attacks). If you want laptop or mobile access:

1. **SSH Local Port Forwarding (Recommended — zero public exposure, ideal for shared/lab servers)**:
   - Laptop: `ssh -N -L 18766:127.0.0.1:18766 your-workstation`, then open `http://127.0.0.1:18766`.
   - Mobile (iOS/Android): configure a Local Port Forwarding rule (`127.0.0.1:18766 -> 127.0.0.1:18766`) in your SSH client (e.g. Termius / Secure ShellFish / WebSSH) with SSH key authentication, then open `http://127.0.0.1:18766` in Safari/Chrome.
2. **Tailscale Serve (Personal single-user tailnet)**: Expose `127.0.0.1:18766` privately over your own tailnet with automatic HTTPS (set `DESK_PUBLIC_URL` or `DESK_ALLOWED_HOSTS` in `.env`).
3. **Reverse Proxy + Zero Trust Auth (Personal servers only)**: Front the local port with Cloudflare Access / OAuth2 Proxy and set `DESK_PUBLIC_URL` in `.env`. Avoid public outbound tunnels on shared or multi-user lab servers.

> **Security Warning**: Never bind `DESK_HOST=0.0.0.0` directly to the public internet without authentication — this workspace has full access to your local terminal and agent CLIs.

---

## Repository Layout

```text
Ming-AgentDesk/
├── server.py         # aiohttp server, static files, Web Push & full-bleed tmux terminal WS
├── config.py         # Zero-dependency .env loader, GPU node & per-agent command overrides
├── chat.py           # Live snapshot parser, step extraction, file uploads, tmux delivery
├── sessions.py       # Native JSONL transcript indexer, categorization & noise filtering
├── groups.py         # Grand Secretariat (Cabinet Meeting) parallel/relay runner & dispatch
├── gpu_monitor.py    # On-demand multi-node Linux/Windows GPU monitor (/ws/gpu, zero idle load)
├── notify.py         # Presence-aware notification engine (foreground suppression + multi-channel)
├── webpush.py        # Pure-cryptography RFC 8291 (aes128gcm) + RFC 8292 (VAPID) Web Push sender
├── sw.js             # Service Worker for Desktop Chrome & iOS 16.4+ Safari PWA notifications
├── index.html        # Single-page workspace UI
├── i18n.js           # Zero-dependency English / Chinese bilingual UI switcher
├── chat.js           # Incremental flicker-free renderer, GPU modal, Web Push & meeting UI
├── desk.css          # Light/dark themes & responsive mobile PWA styles
├── icon.svg          # Ming imperial seal SVG emblem
├── assets/           # Demo UI screenshots (synthetic, privacy-free)
├── CITATION.cff      # Machine-readable citation metadata (GitHub "Cite this repository")
├── .env.example      # Configuration template
├── README_CN.md      # Chinese documentation
└── skills/
    └── ming-agentdesk-setup/
        └── SKILL.md  # Agent skill for automated setup & customization
```

---

## Key Design Decisions

- **Separation of Deliberation and Execution**: Cabinet Meetings run headless isolated turns so multi-agent brainstorming never interrupts or pollutes an active solo coding session; once agreed, tasks dispatch cleanly into the target agent's live `tmux` pane.
- **Zero Stored Credentials, Loopback-First**: Rather than duplicating API keys or proxying model calls, Ming AgentDesk orchestrates the CLIs already authenticated on your machine and binds strictly to `127.0.0.1` by default.
- **Zero-Third-Party Presence-Aware Web Push**: Implements RFC 8291 (`aes128gcm`) and RFC 8292 (`VAPID ES256`) directly in ~200 lines of Python (`webpush.py`), combined with active-tab focus tracking so alerts stay silent while you work and fire automatically when you lock your phone or step away.
- **Lifecycle-Bound GPU Monitoring**: Multi-node `nvidia-smi` polling exists strictly for the lifetime of an open `/ws/gpu` modal — zero background SSH probes or idle CPU usage when closed.

---

## Citation & Attribution

Ming AgentDesk is released under the **MIT License**. You are free to use, fork, and adapt it for your own workflow. If you build on Ming AgentDesk, feature its architecture in a write-up, or use it in a research workflow, attribution back to this repository (or a Star) is warmly appreciated.

You can use GitHub's **"Cite this repository"** button (powered by [`CITATION.cff`](./CITATION.cff)) or the BibTeX entry below:

```bibtex
@software{ming_agentdesk_2026,
  author  = {Evanan-gan},
  title   = {Ming AgentDesk: A Lightweight Multi-Agent Collaboration \& Cabinet Meeting Workspace},
  year    = {2026},
  version = {0.1.0},
  url     = {https://github.com/Evanan-gan/Ming-AgentDesk}
}
```

---

## License

[MIT](./LICENSE)
