<div align="center">

<img src="./apps/desktop/src/assets/brand-mark.png" alt="Yukinal" width="88" height="88" />

# Yukinal

**面向 AI 原生的 SSH 服务器运维工作区。**

在同一个桌面工作区里将受控 AI Agent 与加固的 C++ SSH/SFTP 服务结合在一起。

[English](README.md) · [**中文**](README.zh-CN.md)

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](./LICENSE)
[![Version](https://img.shields.io/badge/release-2.1.5-10b981.svg)](https://github.com/Bad0RANG3/Yukinal/releases/tag/v2.1.5)
[![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-6f42c1.svg)](#构建与运行)
[![Node](https://img.shields.io/badge/node-%3E%3D24-339933.svg)](./package.json)
[![Python](https://img.shields.io/badge/python-3.11%2B-3776ab.svg)](./agent/README.md)

<br />

<picture>
  <source media="(prefers-color-scheme: light)" srcset="./docs/images/ui-workspace-light.png" />
  <source media="(prefers-color-scheme: dark)" srcset="./docs/images/ui-workspace-dark.png" />
  <img src="./docs/images/ui-workspace-dark.png" alt="Yukinal 桌面工作区界面" width="100%" />
</picture>

</div>

---

> **最新正式版：`2.1.5`** — 全新中性石墨磨砂 / 浅色磨砂双主题界面、固定三栏工作区与结构化主机概览卡片。
> 前往 [GitHub Releases](https://github.com/Bad0RANG3/Yukinal/releases/tag/v2.1.5) 下载安装包（Windows `.exe` / macOS `.dmg` / Debian `.deb`）· 查看 [2.1.5 发行说明](./docs/releases/2.1.5.md) 与 [交付与发布](./docs/release.md)。*（当前安装包未签名，macOS 应用未公证。）*

## 核心亮点

- **固定三栏工作区** — 左侧导航与唯一服务器列表，中央统一六视图（**概览 · 终端 · 文件 · 日志 · 服务 · 活动**）并保持终端会话不中断，右侧 AI Agent 面板固定停靠、切换视图不跳动。
- **目标驱动的 AI 运维** — 描述目标即可由 Agent 自动采集只读证据、生成决策摘要、在变更前暂停等待人工审批，批准后执行并验证远端状态。
- **加固的 C++ / libssh2 传输核心** — 仅监听 `127.0.0.1` 的结构化 SSH/SFTP/PTY 服务，强制主机密钥校验（`known_hosts`、SHA-256 指纹固定或 Host CA + KRL）并支持 HTTP CONNECT 与 SOCKS5/SOCKS5H 代理。
- **代码强制执行的安全边界** — 模型只负责制定计划与选择工具；**目标白名单、精确动作审批票据、超时限流与日志脱敏全部由程序代码强约束，不依赖提示词。**

## 界面预览

| 深色石墨磨砂（默认） | 浅色磨砂 |
| :---: | :---: |
| ![Yukinal 深色石墨磨砂界面](./docs/images/ui-workspace-dark.png) | ![Yukinal 浅色磨砂界面](./docs/images/ui-workspace-light.png) |

- **左侧栏**：聚合「运维 / 设置」入口与主机列表，支持 `Ctrl K` 快速检索主机、IP 或环境。
- **中央工作区**：以 KPI 进度条、迷你趋势图、系统属性瓦片、挂载点与 Docker 卡片清晰呈现主机状态；在终端、文件、日志、服务、活动间自由切换且保留已打开的 PTY 会话。
- **右侧 AI 面板**：常驻停靠不随视图移动，支持 OpenAI 兼容、Anthropic、Gemini 模型与 MCP 工具接入。

## 架构概览

```text
┌──────────────────────────────────────────────────────────────────┐
│  React 桌面界面（TypeScript + Vite）                              │
│  运行在原生 C++ WebView 宿主内                                    │
└───────────────▲──────────────────────────────────────────────────┘
                │ 宿主 IPC（JSON）
┌───────────────┴──────────────────────────────────────────────────┐
│  C++ 桌面宿主（native/desktop_host）                              │
│  窗口 · IPC 路由 · SQLite · 系统凭据库 · 审批票据                 │
└───────┬───────────────────────────────────────────────┬──────────┘
        │ NDJSON JSON-RPC 2.0（stdio 边车）              │ 回环 / 原生调用
┌───────▼──────────────────────────────┐        ┌───────▼──────────┐
│  Python Agent（agent/）              │        │  C++ SSH 服务    │
│  LangGraph · Tool Registry · 策略    │───────▶│  （native/src）  │
│  MCP 客户端 · ModelFactory · 审计    │  HTTP  │  仅监听 127.0.0.1 │
└──────────────────────────────────────┘        └────────┬─────────┘
                                                         │ SSH / SFTP / PTY
                                                  ┌──────▼──────┐
                                                  │  目标主机    │
                                                  └─────────────┘
```

可选的多租户**控制平面**（[`services/control-plane/`](./services/control-plane)，FastAPI + PostgreSQL）提供节点注册表与任务代理，不改变单机桌面运行路径。

## 功能状态

| 模块 | 状态 | 说明 |
| --- | --- | --- |
| **C++ SSH / SFTP / PTY 核心** | ✅ 已就绪 | 结构化操作、主机指纹固定与 CA/KRL、CONNECT/SOCKS5 代理、有界 SFTP |
| **C++ 原生桌面宿主** | ✅ 已就绪 | WebView 外壳、SQLite 持久化、系统凭据库、边车监督与实时事件 |
| **Python Agent 与计划闭环** | ✅ 实机验证 | 已在真实目标完成「证据 → 方案 → 审批 → 执行 → 验证」完整闭环 |
| **持久审批与断点恢复** | ✅ 已就绪 | 逐次调用参数指纹绑定与过期控制，支持重启恢复挂起审批与检查点 |
| **模型、MCP 与记忆库** | ✅ 已就绪 | OpenAI 兼容 / Anthropic / Gemini、stdio & HTTP MCP、作用域记忆与本地 RAG |
| **三平台安装包** | ✅ CI 自动构建 | Windows NSIS、macOS Intel DMG、Debian `.deb` 及安装/卸载冒烟 |
| **签名公证与多目标压测** | ⏳ 待补齐 | 安装包未签名；真实多目标长时压测与安装版 GUI 人工验收仍待完成 |

完整验证证据与边界说明见 [交付与发布](./docs/release.md) 与 [目标架构与施工交接](./docs/architecture-and-build-plan.md)。

## 安全模型

- **默认拒绝** — 未配置的主机、工具、路径与操作一律拒绝。
- **目标白名单** — 模型只能引用已配置的 `target_id`，无法传入任意主机名或 SSH 参数。
- **强制主机密钥校验** — 首次连接需显式核对 `SHA256:` 指纹；密钥变更直接拒绝（fail-closed）。
- **精确动作审批** — 审批票据绑定目标、工具、完整参数与有效期；参数一旦变化必须重新批准。
- **有界执行与脱敏** — 超时、输出字节、并发与调用预算均有硬上限；凭据永不写入日志或明文 JSON。
- **不可信输出隔离** — 远端命令输出、日志与 MCP 返回仅作为数据处理，无法自动授予变更权限。

完整规则见 [安全与数据边界](./docs/security.md) 与 [SSH 加固](./docs/ssh-hardening-2026-11.md)。

## 构建与运行

### 直接下载安装包

前往 [GitHub Releases](https://github.com/Bad0RANG3/Yukinal/releases/tag/v2.1.5) 下载 Windows、macOS（Intel）或 Debian/Ubuntu Linux 安装包，终端用户无需预装 Node.js 或 Python。

### 从源码构建运行

**前置条件：** Node.js ≥ 24、pnpm 11.8.0（`corepack enable`）、Python 3.11+、CMake 3.24+ 与 C++20 编译器（Windows 需 Visual Studio 2022 C++ 工具与 Strawberry Perl）。

```bash
# 1. 安装工作区依赖
pnpm install --frozen-lockfile

# 2. 创建并安装 Python Agent 环境
python -m venv agent/.venv
# Windows:
agent/.venv/Scripts/python.exe -m pip install -e "agent[agent,models]"
# macOS / Linux:
agent/.venv/bin/python -m pip install -e "agent[agent,models]"

# 3. 启动完整桌面应用（自动构建 C++ 宿主与 SSH 服务并拉起 Vite）
pnpm dev

# 或仅在浏览器中预览 UI（使用模拟数据，无需编译 C++）
pnpm desktop:dev
```

运行完整本地检查门禁：

```bash
pnpm check
```

<details>
<summary><strong>展开：手动原生构建、打包、独立 SSH 服务模式与常见连接错误</strong></summary>

#### 手动编译原生目标与 CTest

```bash
cmake -S native -B native/build -DCMAKE_BUILD_TYPE=Release
cmake --build native/build --config Release
ctest --test-dir native/build -C Release --output-on-failure
```

#### 暂存并校验发行载荷

```bash
pnpm build:ssh-service
pnpm build:python-agent
pnpm package
pnpm package -- --verify
```

#### 独立 HTTP SSH 服务模式（不带桌面宿主）

参考 [`configs/ssh-service.example.json`](./configs/ssh-service.example.json) 配置白名单目标，设置 32–256 位随机 URL-safe 的 `YUKINAL_SSH_API_TOKEN` 后启动：

```powershell
$env:YUKINAL_SSH_API_TOKEN = "<随机 URL-safe token>"
native/build/Release/yukinal-ssh-service.exe --config path/to/ssh-service.json
```

#### 常见连接错误

| 错误码 | 含义 | 处理建议 |
| --- | --- | --- |
| `host_key_unverified` | 服务器密钥与已保存的指纹或 `known_hosts` 不符 | 在桌面信任向导中核对服务器 `SHA256:` 指纹 |
| `authentication_failed` | 身份、私钥文件或口令无效 | 检查所选 SSH 认证方式与凭据引用 |
| `proxy_auth_required` | 代理拒绝了 Basic 凭据 | 将 `user:password` 写入对应环境变量，勿写入 JSON |
| `proxy_connect_failed` | 代理拒绝建立 CONNECT 隧道 | 检查代理地址、端口及是否放行目标 SSH 端口 |
| `timeout` / `resolver_busy` | DNS 解析慢或网络不可达 | 检查目标可达性后重试 |

</details>

## 目录与文档

| 模块 / 文档 | 路径 |
| --- | --- |
| 桌面端界面（React + Vite） | [`apps/desktop/`](./apps/desktop) |
| C++ SSH 服务与原生桌面宿主 | [`native/`](./native) · [说明](./native/README.md) |
| Python Agent 运行时 | [`agent/`](./agent) · [说明](./agent/README.md) |
| 共享契约与 SDK | [`packages/shared/`](./packages/shared)、[`packages/agent-sdk/`](./packages/agent-sdk)、[`packages/provider-sdk/`](./packages/provider-sdk) |
| 可选多租户控制平面 | [`services/control-plane/`](./services/control-plane) · [说明](./services/control-plane/README.md) |
| 完整文档索引 | [`docs/README.md`](./docs/README.md) · [产品定义](./docs/product.md) · [安全边界](./docs/security.md) · [交付发布](./docs/release.md) · [变更记录](./docs/changelog.md) |

## 参与贡献与许可证

欢迎提交 PR —— 请先查阅 [贡献指南](./CONTRIBUTING.md)；安全问题请通过 [安全策略](./SECURITY.md) 私下报告。

本项目基于 [MIT License](./LICENSE) 开源，第三方依赖与素材声明见 [NOTICE](./NOTICE)。
