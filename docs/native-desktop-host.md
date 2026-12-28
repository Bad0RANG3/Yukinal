# 原生桌面宿主

桌面端由三部分组成：C++ 宿主 `native/desktop_host`（进程、SQLite、系统凭据库、窗口、
IPC 路由、传输与值守调度）、C++ SSH/SFTP/PTY 服务 `native/src`（只监听回环、一次性令牌）、
Python Agent sidecar `agent/src/yukinal_agent`（模型会话与工具编排）。React UI 只通过
`apps/desktop/src/lib/ipc.ts` 与宿主通信，命令名、参数和事件载荷来自 `packages/shared`。

```text
React UI (WebView)
  │ 进程内 WebView binding，命令 / 事件
  ▼
C++ desktop host ── SQLite yukinal.db / 系统凭据库 / 文件与目录对话框
  ├── C++ SSH 服务（127.0.0.1，随机 bearer token）
  └── Python Agent sidecar（NDJSON / JSON-RPC）
```

## 窗口与 WebView

Windows 外层窗口、系统按钮与 Snap 命中归 DWM 和 Win32：标题区占顶部 40 个逻辑像素并随
DPI 缩放，WebView 越过该区域时宿主把原生按钮条和还原态顶部缩放边排除在 WebView 区域
外。Windows 构建固定 WebView2 SDK `1.0.2903.40`，运行时查询 `ICoreWebView2Settings9`
开启 `IsNonClientRegionSupportEnabled`；CSS `app-region: drag` 提供原生拖动、系统菜单和
双击最大化，交互后代显式标 `no-drag`。不支持该能力的运行时保留独立标题栏回退。

`WindowFrame` 观察工作区 store 与服务器查询，通过 `windowShell.updateContext` 把选中的
页面、服务器名、连接状态与 Agent 忙碌状态传给宿主，系统窗口标题反映同一份上下文。
`windowShell.updateSurface` 是另一条展示通道：`ResizeObserver` 让原生内框贴合真实面板
几何，收紧后的 schema 只接受有界 CSS 几何与不透明颜色。原生按钮沿用既有表面；
`windowShell.titlebarOverlay` 在 surface 更新成功后把 WebView 移入标题区。这两条通道都
不携带凭据、提示词或审批授权，也不构成第二套业务控件。

标题命中测试在默认处理返回客户端命中时回退到 DWM 当前按钮边界，换算使用外层窗口屏幕
原点（含最大化时不可见边框），并保留原生非客户端按钮码，按钮行为仍归 Windows。

生产环境从随机端口提供打包后的 `apps/desktop/dist`，只绑 `127.0.0.1`，静态服务仅接受
同源 `GET`/`HEAD`，不暴露后端路由。开发地址只接受 `127.0.0.1` 的 HTTP，并接受精确的
`?fixture=1` 查询参数以启用模拟数据；其他路径、查询和非回环主机被拒绝。宿主使用的
WebView 库是 [webview/webview](https://github.com/webview/webview)（MIT），其 C++ API 支持
双向原生回调。

## IPC

`ipc_router.cpp` 按命令名分发，逐条校验 RPC 帧与迁移后命令的输入；事件按名称订阅，走同一
桥接。未注册的命令返回稳定的 `NOT_IMPLEMENTED`，不会回退到已删除的 Tauri 宿主。参数
校验失败、目标未解析、审批票据不匹配分别返回各自的错误码，UI 按错误码展示，不解析文本。

## 本地数据

宿主打开与旧桌面共用的 `yukinal.db`，`YUKINAL_DATA_DIR` 覆盖平台 app-data 目录。schema
迁移按版本顺序执行、每个版本一个事务，遇到更高版本的数据库直接拒绝；对非空数据库迁移
前先写一份带校验和的备份，升级失败时用该副本恢复并清掉失败连接的 WAL/SHM 文件。

服务器增删改、OS 凭据库读写、迁移执行、网络代理设置、主机指纹信任都在 C++ 侧完成：
`network_proxy_save` 把只写的 `user:password` 留在系统凭据库，不进 SQLite 也不出现在任何
响应里；`server_host_key_status`/`server_host_key_forget` 读写与连接路径相同的
`known_hosts` v1 文件，指纹变化报 mismatch 而不是静默替换。

## Sidecar 与 Agent 命令

`sidecar.cpp` 负责拉起并监管 Agent 进程、匹配 NDJSON/JSON-RPC 帧、把 `agent.stream`
通知转给 WebView，并应答 `host.credentials.set|get|reclaim`、`host.mcp.catalog`、
`host.tool.cancel`。`agent_spawn|status|kill|logs`、六个 `provider_*` 命令、
`agent_run_start`、`agent_run_stop`、`agent_approval_respond` 也经它路由；运行类命令原样
转发，持久准入、取消与一次性审批仍由 Python 侧持有。

审批链在宿主侧闭合：`desktop_approval.cpp` 核对 run、call、目标与完整输入指纹，铸造后
不可复用；`desktop_target.cpp` 重新解析服务器并确认环境与登记一致；`desktop_ssh.cpp`
与 `desktop_terminal.cpp` 分别在 Agent 工具和人工终端两条路径上建立一次性会话，AI 来源的
PTY 写入被拒绝。

## 文件与传输

本机路径选择在 C++ 完成：`local_path_pick` 打开平台文件或目录选择器，把选中路径存进短时
句柄表；`local_file_preview` 只接受不透明句柄号，重新确认真实路径仍是普通文件（不是符号
链接），再按文本、图片或二进制返回有界的 `FilePreviewResponse`。绝对路径不跨越 IPC。
`emit_local_drop` 走原生拖放入口。

传输历史由宿主持有：`file_transfer_list`/`file_transfer_get` 读有界的 `file_transfers`
台账。宿主不保留常驻传输管理器，读到仍标记为 `queued`/`running`/`waitingConflict` 的行时
按 `interrupted` 校准并写回，终态行原样返回。实际字节流经 `transfer_manager.cpp` 与
`sftp_transfer_backend.cpp`，进度、冲突、取消作为事件回推。

## 值守

`watch_scheduler.cpp` 按计划触发文件只读采集与值守检查，事件只带运行绑定、阶段、工具名与
用量，不带正文、参数或审批内容。阶段由实际执行推导（见
[运维 Agent 处理流程](./ops-agent-procedure.md)）。

## 构建与运行

```bash
cmake -S native -B native/build
cmake --build native/build --config Release --parallel
```

宿主支持 `--dev-url http://127.0.0.1:1420`、`--ui-dir <含 index.html 的目录>` 与
`--data-dir <绝对路径>`。Windows 上用 `scripts/start-desktop-preview.bat` 以模拟数据重启
本仓库的桌面预览：关闭同名宿主进程及其子进程、更新既有原生构建、后台重启本仓库的 Vite、
以 `target/desktop-preview-profile` 独立配置打开窗口；被其他项目占用的端口会跳过，
`-CheckOnly` 只打印启动计划。

完整门禁见[交付与发布](./release.md)。
