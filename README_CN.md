<div align="center">

<img src="./icon.svg" alt="Ming AgentDesk Seal" width="76" height="76" />

# Ming AgentDesk

**开源科研全链路协作工作台**

*多 Agent 开会讨论 → 单 Agent 执行 → 论文库审改 → 助理中心盯实验查新论文 → 日程管截稿*

[![Agent 自动部署指南](https://img.shields.io/badge/AI_Agents-AGENT__GUIDE.md-007aff?style=flat)](./AGENT_GUIDE.md) · [English](./README.md) | **中文文档**

<br/>

![Ming AgentDesk 科研全链路演示](./assets/demo-tour.gif)

*16 秒全链路演示：内阁多 Agent 议事 → 单 Agent 执行 → 论文库审改 → 私人助理中心 → 科研日程管理 → 按需多机 GPU 监控。*

</div>

---

> **🤖 一句话让你的 Agent 自动部署**：直接把本仓库丢给你的 Claude Code / Codex / Antigravity，说一句 *「按 [AGENT_GUIDE.md](./AGENT_GUIDE.md) 帮我在这台机器部署 Ming AgentDesk」* 即可自动完成安装、`.env` 配置与自检。

---

## 界面预览

### 内阁会议 · 多 Agent 并发/接力议事与一键派发（浅色模式）
![Ming AgentDesk 内阁会议界面](./assets/demo-cabinet.png)

### 六部单聊 · 极简思考计时、步骤进度条与自动折叠（深色模式）
![Ming AgentDesk 单聊深色模式](./assets/demo-solo-dark.png)

### 按需多机 GPU 实时监控（打开才采集，关闭即停）
![Ming AgentDesk GPU 监控弹窗](./assets/demo-gpu-monitor.png)

### 学术论文库与审稿工作台（`/papers`）
*自动发现 LaTeX 与 `.docx` 论文、本地 KaTeX 公式与图表渲染、双击段落与图注排版编辑、分屏源码实时预览、一键 `latexmk` 编译 PDF、历史备份 Diff 回滚，以及多轮 **Four-Review** 审稿打分趋势与逐条勾选派发 Agent 修改。*

![Ming AgentDesk 论文库](./assets/demo-papers.jpg)

### 科研日程与待办管理（`/calendar`）
*周 / 月 / 议程三视图切换、科研/写作/会议/实验/截稿分类筛选、星标待办清单与定时提醒推送，并支持对话口令让 Agent 自动记日程和待办。*

![Ming AgentDesk 日程管理](./assets/demo-calendar.jpg)

### 私人科研助理中心（`/hub`）
*一站式总览多台实验机只读扫描进度、显卡算力、实验完成/异常/卡住自动提醒收件箱、投稿截止倒计时与实验台账全文检索。*

![Ming AgentDesk 私人助理中心](./assets/demo-hub.jpg)

---

## 命名灵感：大明王朝「内阁 + 六部」

明代中枢治理的核心是「**议事决策**」与「**分部执行**」分离：
- **内阁（`阁` · 内阁会议）**：阁臣共议大计、充分辩论、形成票拟方案；
- **六部（`吏 户 礼 兵 刑 工`）**：各部职责分明，接到任务后独立推进落地。

**Ming AgentDesk** 将这一思路直接映射到多智能体协作：
- **阁 · 内阁会议**：多 Agent 群聊会议室，并发/接力讨论，定案后一键派发；
- **兵 · 兵部（Codex）**：攻坚编码、重构与重火力执行；
- **吏 · 吏部（Claude Code）**：统筹推理、审计与流程把控；
- **工 · 工部（Antigravity）**：架构设计、界面工程与全栈构建；
- **户 · 户部（本地 Qwen / 本地模型）**：本地算力与低成本批量任务。
*(代码结构极简，可轻松扩展出 **礼部** 文档写作、**刑部** 测试安全等更多槽位。)*

---

## 核心特色

- **多 Agent 协作**：Codex、Claude Code、Antigravity 与本地模型统一收进一个界面，随时切换配合。
- **内阁会议闭环**：随时拉群开会、增删参会成员、引入单聊历史作为背景；每轮可点名 1 人或多人，自由切换 **并发 ⚡** 与 **接力 ↻**，定完方案一键 **「派发执行 ↗」** 到单聊落地。
- **进度一目了然**：繁杂思考与工具调用默认折叠；思考阶段提供极简内联状态指示与实时计时，出现任务计划后自动展开步骤进度条（增量渲染不闪屏）；底部半透明轻量状态栏一眼看清模型、上下文与额度重置时间。
- **对话 + 终端双视图**：既能轻松对话，也能全屏切入自适应 `tmux` 终端（支持鼠标滚轮与手机触控翻页，`/model` 等交互菜单自动切终端防卡死）。
- **按需 GPU 实时监控**：点击顶栏芯片图标即可查看本机或多台 Linux/Windows SSH 服务器的显卡算力、显存、温度、功耗与占用进程；**仅在弹窗打开时按需采集，关闭即彻底停机，平时零开销**。
- **学术论文库（`/papers`）**：自动扫描 `DESK_PAPERS_DIR` 下的 LaTeX / `.docx` 稿件，支持离线 KaTeX 公式、PDF 插图自动转高清预览、双击段落精准定位修改、图片宽度与图注可视化排版、分屏实时预览、一键 `latexmk` 编译 PDF、`Ctrl+K` 全文数字一致性快查、历史备份 Diff 回滚，以及 **Four-Review** 多轮打分趋势与逐条勾选审稿意见批量派发给任意 Agent 执行。
- **科研日程与待办（`/calendar`）**：内置周/月/议程视图、科研分类色标、星标待办清单与推送提醒，并与聊天框打通，方便随时记录会议、实验节点与截稿日程。
- **私人助理中心（`/hub`）**：面向科研工作的个人总控台，聚合远端节点只读实验状态扫描（`DESK_HUB_HOSTS`）、任务完成/失败/卡住收件箱告警、论文投稿进度与实验台账检索。
- **离席原生消息推送**：内置纯 Python RFC 8291/8292 标准 Web Push，**零第三方平台、零实名认证**，同时支持电脑 Chrome 与 iPhone（添加到主屏幕 PWA）系统锁屏弹窗。自带前台在线感知——**你在网页上时不打扰**，切后台或锁屏后，长任务完成、内阁议事结束或需要你拍板确认时自动推送（亦可选附加 Bark / 企业微信 / PushPlus / Server酱）。
- **随时随地办公**：适配手机 PWA、一键**中 / 英文界面切换（`EN` / `中`）**、快捷符号栏配合语音输入、全格式文件上传（选图/粘贴/拖拽）、历史记录自动分类去噪。
- **Apple 风格视觉、自托管字体与流畅度优化**：毛玻璃顶栏与悬浮输入框、**全站本地自托管可变字体**（`Inter`、`JetBrains Mono`、`Source Serif 4`，零外网 CDN 依赖秒开）、全站自动 **Gzip 压缩**（远程/手机端流量直降 70%–80%）与版本化静态资源长缓存；并内置多端容错防护（自动过滤 Claude Code 空闲压缩摘要、兼容 Antigravity 左侧分栏与焦点保护、Codex 补全弹窗防吞回车、发送后精准清空草稿与休眠断连保护）。

---

## 安全与快速启动（仅本机免密版）

本项目**不存储任何 API Key 或账号 Token**，仅调度你本机已登录的 CLI 工具；默认只监听 `127.0.0.1:18766` 本机回环免密访问。

```bash
git clone https://github.com/Evanan-gan/Ming-AgentDesk.git
cd Ming-AgentDesk
pip install -r requirements.txt
npm install
cp .env.example .env
python3 server.py
```

浏览器打开 `http://127.0.0.1:18766` 即可使用（内置严格 `Host` 白名单与 WebSocket `Origin` 校验，防 DNS Rebinding 攻击）。

> **安全远程访问建议（推荐 SSH 本地端口转发）**：
> - 尤其是实验室/多人共享服务器，**不建议挂公网隧道**，请保持服务仅监听 `127.0.0.1:18766`，通过 SSH 私钥本地端口转发访问：
>   - 电脑端：`ssh -N -L 18766:127.0.0.1:18766 your-server`，浏览器打开 `http://127.0.0.1:18766`；
>   - 手机端：在 Termius / Secure ShellFish / WebSSH 中配一条 Local Port Forwarding（`127.0.0.1:18766 -> 127.0.0.1:18766`），Safari 打开 `http://127.0.0.1:18766` 并添加到主屏幕即可。
> - 个人独享机器如需远程 HTTPS / iPhone PWA 推送，可配合 Tailscale Serve 或反向代理，并在 `.env` 中设置 `DESK_PUBLIC_URL` / `DESK_ALLOWED_HOSTS`。
>
> 也可以直接把本仓库交给你的 Agent，让它按 [skills/ming-agentdesk-setup/SKILL.md](./skills/ming-agentdesk-setup/SKILL.md) 帮你自动配环境、定制角色或在 `.env` 里配置 `DESK_GPU_NODES` 显卡节点。

> **iPhone 推送提示**：iOS 16.4+ Safari 支持标准 Web Push，需通过 HTTPS 访问后先点底栏「分享 → 添加到主屏幕」，再从主屏幕图标打开工作台，点右上角铃铛「开启本机通知」即可接收锁屏弹窗。

---

## 工程设计取舍

- **「议事」与「执行」物理隔离**：内阁会议采用无头只读子进程并发或接力讨论，绝不打断正在跑的单聊任务；方案收敛后再一键派发至目标 Agent 的 `tmux` 单聊落地。
- **零 API Key 存储 + 本机回环优先**：不托管任何模型密钥，完全复用本机已登录的官方 CLI，默认只监听 `127.0.0.1` 确保安全边界清晰。
- **零第三方、带前台静默感知的原生推送**：用 ~200 行纯 Python 实现标准 RFC 8291/8292 Web Push，结合网页前台焦点心跳，实现“人在页面不打扰、锁屏离席即刻推”。
- **严格按需的 GPU 监控**：多机 `nvidia-smi` 采集与 `/ws/gpu` 弹窗生命周期强绑定，关窗即刻终止进程，平时零轮询、零 SSH 占用。

---

## 引用与署名

本项目基于 **MIT License** 开源，欢迎自由使用、Fork 与定制。如果你在科研工作流、技术博客或二次开发中使用了 Ming AgentDesk 或借鉴了其中的设计思路，欢迎保留项目出处链接或点亮 Star 支持。

可直接点击 GitHub 仓库右侧的 **「Cite this repository」** 按钮（由 [`CITATION.cff`](./CITATION.cff) 驱动），或使用以下 BibTeX 引用：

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
