# 变更记录

只记录对用户有意义的版本变化。更早的中间版本见 Git 历史与 `docs/releases/`。

## 未发布

- 评测与可观测：新增 `yukinal_evals` 离线/在线评测套件（红队安全对抗、60 题 RAG 检索基准、20 场景 AIOps 状态机回归）、`tools.discover` 动态工具路由与 OTLP JSON Trace 导出。
- 知识库增强：新增 `yukinal-knowledge import`（CSV / JSONL / JSON / TXT 清洗、HTML 剥离、UTF-8 / GB18030 回退、去重、`--dry-run` 与增量清单）、`python -m yukinal_knowledge` 模块入口，以及可插拔的 `OpenAICompatibleEmbedder` 与 `APIReranker`（`examples/rag/datasets/` 附带脏数据样例）。
- 桌面与 Agent 体验：支持流式推理链展示与可拖拽分栏分隔线。
- 全面审计修复：
  - C++/原生端：恢复 `native/CMakeLists.txt` 的 `YUKINAL_BUILD_SSH_SERVICE` 选项；拒绝未绑定审批票据的非低风险 MCP 执行；原生宿主执行边界补齐 `observe_untrusted_result` 污染标记；修复 `parse_iso8601_utc_seconds` 小数秒时区偏移与 `std::stoi` 异常；`server_exec_denylist` 异常改为失败关闭并支持 `set -e` 包装剥离与逐行匹配；`ExecutionLease` 改用原子 `steady_clock`；POSIX 审计文件改用 `O_NOFOLLOW`/`0600` 并修复 SFTP 审计来源归因；拒绝 SHA-1 宿主证书签名及在配置可信签名者时的无签名 KRL；修复 `desktop_terminal.cpp` / `sftp_transfer_backend.cpp` 管道泄漏、FD 泄漏、`fork()` 后非异步安全调用、有界 `SIGTERM`/`SIGKILL` 回收、临时配置 `0600` 权限与 Windows 环境块大小写不敏感排序；OAuth 随机数改用 CSPRNG；加强 `is_agent_blocked_path` 规范化与常见凭据文件拦截；修复 Windows `socks=` 代理识别与副窗口 `ShowWindow`。
  - Python Agent / RAG / 控制平面：修复 `trace_dir` 路径穿越与 `hostInput` 落盘；修复 `provider.models` 跨源发送已保存 API Key；修复 `tool_domain()` 读取 `serverId`；修复自定义 Embedder 无法重开/重置 `KnowledgeStore` 与 `cli eval` 忽略 Embedder 参数；`providers.py` 增加 SSRF/重定向/响应体上限/`NaN`/维度校验；`TraceCollector` 改为线程/协程安全（`ContextVar` + `Lock`）；`audit.redact_audit` 补齐 API Key 模式；控制平面 Ed25519 鉴权改为先验签再占 nonce 并统一失败文案，补充审批/任务结果秘密字段校验与节点 `unknown -> running` 禁令。
  - 桌面端与打包/文档：通过 `import.meta.env.DEV` 动态导入消除生产包中的 `preview-fixtures.ts` 泄漏并关闭生产 sourcemap；收紧 `FilePreviewResponseSchema` 图片 `dataUrl` 校验；新增 `ErrorBoundary` 与 `vite:preloadError` 兜底；统一 `1180px` 紧凑断点与 `theme-store.ts`；修复终端硬编码深色主题与 `terminal-colour.ts` SGR 解析缺陷；修复 `1/2` 回合索引轨重叠用户气泡、主机名孤字折行、趋势图网格与圆点变形、文件表对齐与逐任务冲突重命名状态、看板卡片 16:9 留白与浅色对比度、设置/服务器标签溢出与分栏键盘无障碍；移除 5 个不可达遗留文件；打包启动脚本清除继承的 `YUKINAL_SSH_*` 等环境变量；修复 NSIS 卸载目录误删风险与 Linux/macOS 安装脚本清单校验；更新 `NOTICE`、CI 工作流与过时文档。

## 2.1.5 — 2026-11-29

桌面端界面重构，后端 SSH/SFTP 与审批边界未变更。[发行说明](./releases/2.1.5.md)

- 固定三栏工作区：左侧导航与唯一服务器列表，中央六视图标签栏（概览 / 终端 / 文件 / 日志 / 服务 / 活动）并保持终端挂载，右侧 AI Agent 面板固定停靠。
- 主机概览重构：CPU / 内存 / 磁盘 KPI 卡片配进度条与迷你趋势图，5×2 系统属性瓦片、磁盘挂载与容器卡片。
- 石墨色调与品牌恢复：`#1d1d1d`–`#2b2b2b` 底色、`#91cba4` 品牌薄荷、`brand-mark.png` + `Orbitron` 标识，深色磨砂为默认，浅色主题持久化到 `yukinal.theme`。
- 排版：`Noto Sans SC` + ClearType、字重 450、`tabular-nums`，终端字体栈与完整 ANSI 调色板不变。
- 状态栏版本直接绑定 `@yukinal/shared` 的 `APP_VERSION`。

## 2.1.0 — 2026-11-27

真实 Provider 与真实 SSH 目标上的端到端回归，核心是决策摘要与计划结算闭环。

- 免审批固定读走新增的 `read_probe` SSH 操作，命令文本来自编译进 C++ 与 Python 的同一份 `toolkit_catalog.json`，模型无法提供 shell 文本；`server.exec` 的审批规则不变。
- 新增 `autonomous_task_plan_context`：证据、决策、验证步骤续跑时也拿到 `{planId, planStepId, evidenceIds}`，行动绑定仍只给 action 步骤。
- 补齐 `investigation.evidence` / `.finding` / `.brief` / `.artifact` 四个记录工具。
- 执行时间线写入 `investigation_steps`；`waiting_user` 可流转到 `completed` / `failed`。
- 审批事件携带当前计划步骤，任务绑定的 `server.exec` 审批能铸票并被批准。

## 2.0.3 — 2026-10-28

- 修复四类缺陷：阶段把只读命令报成变更、拒绝后审计缺终态行、健康检查被迫走 destructive 审批、批准等待时间混入工具耗时。
- 桌面端重启后挂起的审批不再丢失：同窗口重发交回同一个待批准调用，不同窗口重新开始。
- 拒绝后模型拿到失败结果；Windows 任务栏图标嵌入宿主可执行文件。

## 2.0.0 — 2026-10-20

重写后的首个正式发行：C++ WebView 桌面宿主、独立结构化 SSH 服务、Python Agent 与 React 界面，提供 Windows NSIS、macOS DMG 与 Debian 安装包。安装包未签名，macOS 未公证。
