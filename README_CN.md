<div align="center">

<img src="./icon.svg" alt="Ming AgentDesk Seal" width="76" height="76" />

# Ming AgentDesk

**大明王朝风格的多 Agent 协作与「内阁会议」轻量化工作台**

*内阁议事定方案，六部单聊各自干。*

[English](./README.md) | **中文文档**

</div>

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
- **进度一目了然**：繁杂思考与工具调用默认折叠，执行中实时展示步骤进度条（增量渲染不闪屏），底部半透明轻量状态栏一眼看清模型、上下文与额度重置时间。
- **对话 + 终端双视图**：既能轻松对话，也能全屏切入自适应 `tmux` 终端（支持鼠标滚轮与手机触控翻页，`/model` 等交互菜单自动切终端防卡死）。
- **按需 GPU 实时监控**：点击顶栏芯片图标即可查看本机或多台 Linux/Windows SSH 服务器的显卡算力、显存、温度、功耗与占用进程；**仅在弹窗打开时按需采集，关闭即彻底停机，平时零开销**。
- **离席原生消息推送**：内置纯 Python RFC 8291/8292 标准 Web Push，**零第三方平台、零实名认证**，同时支持电脑 Chrome 与 iPhone（添加到主屏幕 PWA）系统锁屏弹窗。自带前台在线感知——**你在网页上时不打扰**，切后台或锁屏后，长任务完成、内阁议事结束或需要你拍板确认时自动推送（亦可选附加 Bark / 企业微信 / PushPlus / Server酱）。
- **随时随地办公**：适配手机 PWA、一键**中 / 英文界面切换（`EN` / `中`）**、快捷符号栏配合语音输入、全格式文件上传（选图/粘贴/拖拽）、历史记录自动分类去噪。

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

浏览器打开 `http://127.0.0.1:18766` 即可使用。也可以直接把本仓库交给你的 Agent，让它按 [skills/ming-agentdesk-setup/SKILL.md](./skills/ming-agentdesk-setup/SKILL.md) 帮你自动配环境、定制角色、在 `.env` 里配置多台 `DESK_GPU_NODES` 显卡节点，或接入 Tailscale / SSH / Cloudflare Tunnel 实现远程访问与 iPhone PWA 推送。

> **iPhone 推送提示**：iOS 16.4+ Safari 支持标准 Web Push，需通过 HTTPS 访问后先点底栏「分享 → 添加到主屏幕」，再从主屏幕图标打开工作台，点右上角铃铛「开启本机通知」即可接收锁屏弹窗。

---

## License

[MIT](./LICENSE)
