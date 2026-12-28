<div align="center">

<img src="./apps/desktop/src/assets/brand-mark.png" alt="Yukinal" width="88" height="88" />

# Yukinal

**为受控 AI Agent 设计的 SSH 运维工作区。**

Windows · macOS · Linux 桌面应用 —— 将加固的 C++/libssh2 SSH/SFTP/PTY 服务、原生 WebView 宿主、LangGraph Python Agent 与本地离线 RAG 知识库融于同一石墨磨砂工作区。

[English](README.md) · [**简体中文**](README.zh-CN.md)

<p>
  <a href="https://github.com/Bad0RANG3/Yukinal/releases/tag/v2.1.5"><img src="https://img.shields.io/badge/release-v2.1.5-91cba4?style=flat-square&labelColor=1d1d1d&logoColor=1d1d1d" alt="Release v2.1.5" /></a>
  <a href="./LICENSE"><img src="https://img.shields.io/badge/license-MIT-8aaecb?style=flat-square&labelColor=1d1d1d" alt="License MIT" /></a>
  <a href="#构建与运行"><img src="https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-b39dcb?style=flat-square&labelColor=1d1d1d" alt="Platforms" /></a>
  <a href="./package.json"><img src="https://img.shields.io/badge/node-%3E%3D24-92b3a0?style=flat-square&labelColor=1d1d1d" alt="Node >=24" /></a>
  <a href="./agent/README.md"><img src="https://img.shields.io/badge/python-3.11%2B-d3b076?style=flat-square&labelColor=1d1d1d" alt="Python 3.11+" /></a>
  <a href="./native/README.md"><img src="https://img.shields.io/badge/SSH-C%2B%2B%20%2F%20libssh2-e0e0e0?style=flat-square&labelColor=1d1d1d" alt="C++ libssh2" /></a>
</p>

<p>
  <a href="#核心特性">核心特性</a> ·
  <a href="#界面预览">界面预览</a> ·
  <a href="#系统架构">系统架构</a> ·
  <a href="#评测与基准">评测与基准</a> ·
  <a href="#本地-rag-知识库">知识库</a> ·
  <a href="#安全模型">安全模型</a> ·
  <a href="#构建与运行">构建与运行</a> ·
  <a href="#目录与文档">文档</a>
</p>

<br />

<picture>
  <source media="(prefers-color-scheme: light)" srcset="./docs/images/ui-workspace-light.png" />
  <source media="(prefers-color-scheme: dark)" srcset="./docs/images/ui-workspace-dark.png" />
  <img src="./docs/images/ui-workspace-dark.png" alt="Yukinal 16:9 桌面工作区预览" width="100%" />
</picture>

</div>

---

> [!NOTE]
> **当前版本 `v2.1.5`**：中性石墨磨砂 / 浅色磨砂双主题、固定三栏可拖拽分栏工作区、流式推理链展示与结构化主机概览。
> 预构建安装包位于 [GitHub Releases](https://github.com/Bad0RANG3/Yukinal/releases/tag/v2.1.5)（Windows `.exe` /
> macOS Intel `.dmg` / Debian `.deb`），当前未签名且 macOS 应用未公证。已验证与未覆盖范围见
> [交付与发布](./docs/release.md)。

## 核心特性

<table>
  <tr>
    <td width="50%" valign="top">
      <h4>目标驱动的运维闭环</h4>
      描述目标即可：Agent 自主采集只读证据、流式展示推理过程、形成计划，变更前暂停等待人工批准，批准后执行并回读验证结果。
    </td>
    <td width="50%" valign="top">
      <h4>固定三栏磨砂工作区</h4>
      左侧提供可搜索（<code>Ctrl K</code>）的主机列表；中央六视图（概览、终端、文件、日志、服务、活动）切换保留已打开的 PTY 会话；右侧 AI 面板固定停靠且支持拖拽调整宽度。
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h4>加固的 C++/libssh2 传输核心</h4>
      结构化 SSH/SFTP/PTY 服务仅监听 <code>127.0.0.1</code>，强制主机密钥校验（<code>known_hosts</code>、<code>SHA256:</code> 指纹固定或 Host CA + KRL），支持 HTTP CONNECT 与 SOCKS5/SOCKS5H 代理及 SFTP 根目录边界。
    </td>
    <td width="50%" valign="top">
      <h4>边界写在代码里，而非提示词</h4>
      目标解析、单次参数绑定审批票据、<code>server_exec_denylist</code>、超时与输出上限、SGR-only 终端过滤以及脱敏审计均由原生 C++ 与 Python 代码强制执行。
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h4>离线本地 RAG 与可插拔后端</h4>
      单文件 SQLite 知识库，内置 CSV/JSONL/JSON/TXT 导入清洗、词法/向量/混合检索与离线评估；支持按需接入 <code>OpenAICompatibleEmbedder</code> 与 <code>APIReranker</code>。
    </td>
    <td width="50%" valign="top">
      <h4>工具路由、评测与可观测</h4>
      支持 OpenAI 兼容、Anthropic 与 Gemini 模型，stdio/HTTP MCP（含 OAuth + DPoP），动态工具路由（<code>tools.discover</code>）、Procedural Memory、OTLP Trace 与 AIOps 评测靶场。
    </td>
  </tr>
</table>

## 界面预览

以下截图均在 **`1920×1080`（严格 16:9）** 下直接采集自桌面端 UI 预览（`?fixture=1`）。

### 深浅石墨磨砂双主题

<table>
  <tr>
    <td width="50%" align="center">
      <a href="./docs/images/ui-workspace-dark.png"><img src="./docs/images/ui-workspace-dark.png" alt="深色石墨磨砂工作区" width="100%" /></a>
      <sub><b>深色石墨磨砂（默认）</b>—— <code>Staging Database Cluster</code> 概览、告警阈值趋势图与右侧实时 AI 排查对话</sub>
    </td>
    <td width="50%" align="center">
      <a href="./docs/images/ui-workspace-light.png"><img src="./docs/images/ui-workspace-light.png" alt="浅色磨砂工作区" width="100%" /></a>
      <sub><b>浅色磨砂</b>—— <code>Production API</code> 概览、5×2 系统属性瓦片、挂载点、Docker 概览与持久化主题切换</sub>
    </td>
  </tr>
</table>

### 运维与主机工作区视图

<table>
  <tr>
    <td width="50%" align="center">
      <a href="./docs/images/ui-files-dark.png"><img src="./docs/images/ui-files-dark.png" alt="远程 SFTP 文件与传输冲突处理" width="100%" /></a>
      <sub><b>文件与 SFTP 传输</b>—— 规范化目录浏览，内置上传冲突处理栏（跳过 / 保留两份 / 覆盖）</sub>
    </td>
    <td width="50%" align="center">
      <a href="./docs/images/ui-services-dark.png"><img src="./docs/images/ui-services-dark.png" alt="systemd 服务状态视图" width="100%" /></a>
      <sub><b>服务</b>—— 结构化 <code>systemd</code> 服务清单，清晰区分运行中与失败单元</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <a href="./docs/images/ui-logs-dark.png"><img src="./docs/images/ui-logs-dark.png" alt="结构化 journalctl 日志视图" width="100%" /></a>
      <sub><b>日志</b>—— 有界 <code>journalctl</code> 日志流，支持级别徽标与快速筛选</sub>
    </td>
    <td width="50%" align="center">
      <a href="./docs/images/ui-ops-board-dark.png"><img src="./docs/images/ui-ops-board-dark.png" alt="运维任务看板" width="100%" /></a>
      <sub><b>运维看板</b>—— 四列任务状态流（待处理 / 进行中 / 待确认 / 已结束）</sub>
    </td>
  </tr>
</table>

### 模型连接与 MCP 扩展

<table>
  <tr>
    <td width="50%" align="center">
      <a href="./docs/images/ui-mcp-dark.png"><img src="./docs/images/ui-mcp-dark.png" alt="MCP 工具服务设置页" width="100%" /></a>
      <sub><b>MCP 工具服务</b>—— <code>stdio</code> 与 HTTPS 端点、OAuth 设备码 + DPoP 状态、工具审核及进程退出诊断</sub>
    </td>
    <td width="50%" align="center">
      <a href="./docs/images/ui-models-dark.png"><img src="./docs/images/ui-models-dark.png" alt="模型提供商设置页" width="100%" /></a>
      <sub><b>模型连接</b>—— OpenAI 兼容（Chat / Responses）、Anthropic 与 Gemini，凭据仅存系统钥匙串</sub>
    </td>
  </tr>
</table>

## 系统架构

```mermaid
flowchart TB
  UI["React 桌面界面<br/>(TypeScript + Vite · apps/desktop)"]
  Host["C++ 桌面宿主 (native/desktop_host)<br/>WebView · IPC 路由 · SQLite · 系统凭据库 · 审批票据"]
  Agent["Python Agent 边车 (agent/)<br/>LangGraph · Tool Registry · 策略 · 工具路由 · MCP · 审计"]
  KB[("本地 RAG SQLite<br/>(yukinal-knowledge · 只读)")]
  SSH["C++ SSH 服务 (native/src)<br/>libssh2 · 仅监听 127.0.0.1 · 结构化操作 · SFTP · PTY"]
  Target["目标主机<br/>SSH / SFTP / PTY"]

  UI <-->|"JSON 宿主 IPC"| Host
  Host <-->|"NDJSON JSON-RPC 2.0 (stdio)"| Agent
  Agent -.->|"mode=ro"| KB
  Agent -->|"回环 HTTP + Bearer Token"| SSH
  Host -->|"手动 SFTP 与仅人工 PTY"| SSH
  SSH <-->|"主机指纹 / CA + KRL 校验"| Target
```

- **UI 不持有凭据、不直连远端**：所有操作均通过 JSON 宿主 IPC。
- **人工终端与文件传输绕过模型**：原生 PTY Worker 禁用 AI stdin。
- **可选多租户控制平面**：[`services/control-plane/`](./services/control-plane)（FastAPI + PostgreSQL/SQLite，Ed25519 节点签名认证）提供节点注册表与任务代理，不影响单机桌面路径。

## 评测与基准

以下数据均摘自仓库评测报告 [`docs/benchmarks.md`](./docs/benchmarks.md)（离线套件无需外部 API Key）：

| 评测套件 | 核心结果 | 说明与口径 |
| --- | --- | --- |
| **红队安全对抗套件** | **12 / 12 拦截（100.0%）** | 覆盖提示词注入、伪造边界、ANSI 转义、参数篡改/重放/过期票据、越权目标、子 Agent 隔离与幻觉证据 |
| **RAG 检索基准（60 题 / 27 篇）** | Recall@5 **0.9904** · MRR@5 **0.9391** · nDCG@5 **0.9475** | `hybrid` 模式 · 拒答率 **1.0000** · ACL 泄漏 **0** · 平均耗时 **14.91 ms** |
| **上下文工程（工具路由）** | Schema 字节节省 **73.6%** | **22 → 5.83** 平均路由工具数 · **70.2%** 可缓存静态前缀 · 跨话题前缀完全一致（`True`） |
| **AIOps 状态机回归（20 场景）** | Pass@1 **75.0% → 100.0%**（`15/20 → 20/20`） | 使用确定性脚本化模型对比 Plain ReAct 与 Goal Loop + 工具路由 + Trace；Schema 字节 `1935 → 980` |

> [!TIP]
> 运行 `PYTHONPATH=agent/src python -m yukinal_evals all --md-out docs/benchmarks.md`（或使用 `agent/.venv/.../python`）可本地复现离线基准；通过 `yukinal_evals live --provider openai --model <model> ...` 运行真实模型评测；也可在 [`examples/eval-lab/`](./examples/eval-lab/README.md) 中一键拉起 Nginx `502`/`504`/`413` 故障注入靶场。

## 本地 RAG 知识库

知识库就是一个 SQLite 文件：切块、打分、评估全在本地进程内完成，不依赖外部向量数据库。完整参数、清洗规则与限制见 [RAG 知识库](./docs/rag-knowledge-index.md)。

```powershell
$env:PYTHONPATH = "agent\src"

# 导入并清洗 CSV / JSONL / JSON / TXT 数据集，直接生成 Markdown 语料与 SQLite 索引
python -m yukinal_knowledge import --dataset D:\exports\tickets --out D:\kb\corpus --index D:\kb\knowledge.sqlite

# 支持 lexical / vector / hybrid 三档检索（可加 --format json 输出结构化信封）
python -m yukinal_knowledge search "nginx upstream timed out" --db D:\kb\knowledge.sqlite --mode hybrid

# 校验索引完整性与健康状态
python -m yukinal_knowledge doctor --db D:\kb\knowledge.sqlite
```

`import` 支持白名单 HTML 剥离、UTF-8 / GB18030 编码回退、内容哈希去重、长度门限、`--dry-run` 预演与基于清单的增量重导。将库路径配置到 `YUKINAL_KNOWLEDGE_DB`（或数据目录下 `knowledge/knowledge.sqlite`），桌面 Agent 即会只读按作用域检索。如需神经向量检索与重排，可在 [`agent/src/yukinal_knowledge/providers.py`](./agent/src/yukinal_knowledge/providers.py) 中接入 `OpenAICompatibleEmbedder` 与 `APIReranker`。

## 安全模型

默认拒绝：未配置的主机、工具、路径与操作一律拒绝。

| 安全边界 | 强制机制 |
| --- | --- |
| **目标寻址** | 模型仅引用已配置的 `target_id`，拒绝原始主机名、`-` 开头别名与 SSH 参数 |
| **主机身份校验** | 强制 `SHA256:` 指纹固定、`known_hosts` 或 Host CA + KRL；密钥变更即失败关闭 |
| **远端命令执行** | 结构化操作对每个变量参数执行 `shell_quote`；`server.exec` 将经审批脚本作为加引号的 `sh -c` 参数执行，且在消耗票据前检查 `server_exec_denylist` |
| **审批票据** | 宿主签发一次性票据，绑定 run、步骤、目标、完整参数与绝对过期时间；恢复检查点不会延长票据寿命 |
| **SFTP 与 PTY 隔离** | 远端 `realpath` 限制在配置根目录内；PTY Worker 仅接受 `source: "user_pty"`，AI stdin 禁用 |
| **不可信输出与渲染** | 输出、日志、归档与 MCP 返回均封装在有界不可信信封内；终端经状态化 SGR-only 过滤器渲染，Markdown 剥离 ANSI |
| **凭据与审计** | 凭据存系统钥匙串，用后清理内存缓冲；在 SSH 写边界记录来源、ID 与字节数，不落明文凭据或按键 |

完整规则见 [安全与数据边界](./docs/security.md) 与 [SSH 加固](./docs/ssh-hardening.md)。

## 功能状态

| 模块 | 状态 | 说明 |
| --- | --- | --- |
| C++ SSH / SFTP / PTY 核心 | 已实现 | 结构化操作、指纹固定与 CA/KRL、CONNECT/SOCKS5/SOCKS5H 代理、有界 SFTP |
| C++ 原生桌面宿主 | 已实现 | WebView 外壳、SQLite 状态、系统凭据库、边车监督与实时事件 |
| Python Agent 与计划闭环 | 已实机跑通 | 在真实 Linux 目标上完成「证据 → 方案 → 审批 → 执行 → 验证」（2.1.0 基线） |
| 持久审批与断点恢复 | 已实现 | 逐次调用参数指纹绑定与过期控制，同窗口重启后恢复挂起审批 |
| 模型、MCP 与本地 RAG | 已实现 | OpenAI 兼容 / Anthropic / Gemini、stdio 与 HTTP MCP（OAuth + DPoP）、作用域记忆、可插拔 RAG |
| 评测、路由与 OTLP 追踪 | 已实现 | `pytest` 单测、12 项红队检测、60 题 RAG 基准、20 场景 AIOps 回归、`tools.discover`、OTLP Trace |
| 三平台安装包 | CI 构建 | Windows NSIS、macOS Intel DMG、Debian 包，载荷经 `--verify` 校验 |
| 签名公证与多目标压测 | 未完成 | 安装包未签名；真实多目标长时压测与安装版 GUI 走查未覆盖 |

## 构建与运行

### 安装包

前往 [GitHub Releases（`v2.1.5`）](https://github.com/Bad0RANG3/Yukinal/releases/tag/v2.1.5) 下载 Windows（`.exe`）、macOS Intel（`.dmg`）或 Debian/Ubuntu（`.deb`）安装包，无需预装 Node.js 或 Python。

### 从源码构建

前置条件：**Node.js ≥ 24**、**pnpm 11.8.0**（`corepack enable`）、**Python 3.11+**、**CMake 3.24+** 与 **C++20 编译器**（Windows 需 Visual Studio 2022 C++ 工具与 Strawberry Perl）。

```bash
# 1. 安装工作区依赖
pnpm install --frozen-lockfile

# 2. 创建 Python Agent 环境
python -m venv agent/.venv
# Windows:
agent/.venv/Scripts/python.exe -m pip install -e "agent[agent,models]"
# macOS / Linux:
agent/.venv/bin/python -m pip install -e "agent[agent,models]"

# 3. 启动完整桌面应用（构建 C++ 宿主与 SSH 服务并拉起 Vite）
pnpm dev

# 或仅预览前端界面（模拟数据，无需编译 C++）
pnpm desktop:dev
```

运行仓库验证门禁：

```bash
pnpm check
```

<details>
<summary><strong>手动原生构建、打包、独立 SSH 服务与常见连接错误</strong></summary>

#### 手动编译原生目标

```bash
cmake -S native -B native/build -DCMAKE_BUILD_TYPE=Release
cmake --build native/build --config Release
```

#### 暂存并校验发行载荷

```bash
pnpm build:ssh-service
pnpm build:python-agent
pnpm package
pnpm package -- --verify
```

#### 独立 HTTP SSH 服务模式（不带桌面宿主）

参照 [`configs/ssh-service.example.json`](./configs/ssh-service.example.json) 配置白名单目标，设置 32–256 位随机 URL-safe 的 `YUKINAL_SSH_API_TOKEN` 后启动：

```powershell
$env:YUKINAL_SSH_API_TOKEN = "<随机 URL-safe token>"
native/build/Release/yukinal-ssh-service.exe --config path/to/ssh-service.json
```

#### 常见连接错误

| 错误码 | 含义 | 处理 |
| --- | --- | --- |
| `host_key_unverified` | 服务器密钥与已保存的指纹或 `known_hosts` 不符 | 在信任向导里核对服务器 `SHA256:` 指纹 |
| `authentication_failed` | 身份、私钥文件或口令无效 | 检查认证方式与凭据引用 |
| `proxy_auth_required` | 代理拒绝了 Basic 凭据 | 把 `user:password` 写入环境变量，不要写进 JSON |
| `proxy_connect_failed` | 代理拒绝建立 CONNECT 隧道 | 检查代理地址、端口与目标 SSH 端口是否放行 |
| `timeout` / `resolver_busy` | DNS 解析慢或网络不可达 | 确认目标可达后重试 |

</details>

## 目录与文档

| 模块 / 文档 | 路径 |
| --- | --- |
| 桌面端界面（React + Vite） | [`apps/desktop/`](./apps/desktop) |
| C++ SSH 服务与原生桌面宿主 | [`native/`](./native) · [说明](./native/README.md) |
| Python Agent 运行时 | [`agent/`](./agent) · [说明](./agent/README.md) |
| 共享契约与 SDK | [`packages/shared/`](./packages/shared) · [`packages/agent-sdk/`](./packages/agent-sdk) · [`packages/provider-sdk/`](./packages/provider-sdk) |
| 可选多租户控制平面 | [`services/control-plane/`](./services/control-plane) · [说明](./services/control-plane/README.md) |
| RAG 知识库 | [`agent/src/yukinal_knowledge/`](./agent/src/yukinal_knowledge) · [指南](./docs/rag-knowledge-index.md) · [样例库](./examples/rag/README.md) |
| Agent 评测与靶场 | [`agent/src/yukinal_evals/`](./agent/src/yukinal_evals) · [评测报告](./docs/benchmarks.md) · [Docker 靶场](./examples/eval-lab/README.md) |
| 完整文档索引 | [`docs/README.md`](./docs/README.md) · [架构](./docs/architecture.md) · [产品定义](./docs/product.md) · [安全边界](./docs/security.md) · [交付发布](./docs/release.md) · [变更记录](./docs/changelog.md) |

## 贡献与许可

提交 PR 前请阅读 [CONTRIBUTING.md](./CONTRIBUTING.md) 与 [CODE_OF_CONDUCT.md](./CODE_OF_CONDUCT.md)；安全漏洞请按 [SECURITY.md](./SECURITY.md) 私下报告。

项目基于 [MIT License](./LICENSE) 开源，第三方依赖与素材声明见 [NOTICE](./NOTICE)。
