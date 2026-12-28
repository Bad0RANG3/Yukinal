# 交付与发布

## 当前发行：2.1.5

`v2.1.5` 是桌面端石墨磨砂界面与固定三栏工作区重构的正式版。`main` 保存源码，稳定标签触发三平台构建、安装器验证与正式 Release 发布；只有工作流全部成功后，GitHub Release 才包含本版安装包。

- [本版发行说明](./releases/2.1.5.md)、[变更记录](./changelog.md)
- [发行工作流](https://github.com/Bad0RANG3/Yukinal/actions/workflows/release-candidate.yml)
- [本版 GitHub Release](https://github.com/Bad0RANG3/Yukinal/releases/tag/v2.1.5)

固定三栏布局：左侧为「运维 / 设置」主导航与唯一服务器列表；中央主工作区通过统一六视图标签栏（概览、终端、文件、日志、服务、活动）切换视图并保持已打开终端挂载；右侧为固定停靠的 AI Agent 面板。提供深色（默认中性石墨磨砂）与浅色磨砂主题。详见[工作区交互说明](./workspace-tabs-spec.md)。

## 版本与载荷

应用版本源是 `packages/shared/src/version.ts` 的 `APP_VERSION`。根清单、各 JavaScript workspace、原生宿主报告版本与 README 一起对齐。Python Agent 版本源为 `agent/pyproject.toml`，独立保持 `0.1.0`。

安装包包含 React 生产 UI、C++ WebView 宿主、PyInstaller 冻结 Python Agent 与 C++ SSH 服务，终端用户无需安装 Node.js 或 Python。平台 WebView 与动态库要求由安装环境决定。

`scripts/package.mjs` 暂存到 `target/release/bundle/yukinal-<version>-<platform>-<arch>/`，写出 `release-manifest.json` 和 `SHA256SUMS.txt`，记录源码修订、脏工作区、文件哈希/大小及可执行输入来源与构建时间。缺失宿主/UI/Agent/SSH 服务、缺少 UI 的 `index.html` 或输入陈旧时默认拒绝。`--allow-stale-inputs` 只供诊断，豁免会写入清单，不用于正式发行。

## 开发和本地验证

依赖与启动步骤见 [README](../README.zh-CN.md#构建与运行)。构建门禁入口：

```bash
pnpm install --frozen-lockfile
pnpm check
pnpm --filter @yukinal/desktop dev -- --host 127.0.0.1
```

`pnpm check` 依次执行发布卫生、秘密扫描、文档链接、跨语言契约构建、workspace 类型检查与桌面前端打包；设置 `YUKINAL_NATIVE_BUILD_DIR`（指向已配置的 CMake 构建目录）时还会编译原生目标。门禁不含 lint、格式化或静态分析步骤。

UI 可分别运行 `pnpm --filter @yukinal/desktop typecheck` 与 `build`。开发预览 `?fixture=1&diagnostics=tokens` 可复查用量弹层，`diagnostics=1` 同时包含上下文压力样例。

## 正式发布流程

1. 提交功能与文档，同步应用版本来源，在 `docs/releases/<version>.md` 写发行说明。
2. 推送 `main` 并核对对应源码检查；创建、推送新的稳定标签 `v<version>`，不移动已公开标签。
3. [release-candidate workflow](../.github/workflows/release-candidate.yml) 在 Windows、Ubuntu 24.04、macOS 15 Intel 运行构建门禁、Python Agent 测试与载荷 `--verify` 校验，冻结 Agent，构建 NSIS/DEB/DMG 并上传候选工件（目前 CI 不执行自动安装/启动/卸载端到端检查）。
4. 三平台均成功后，publish job 校验标签和清单版本，读取对应版本发行说明，上传三个安装包、平台清单、载荷校验和及总 `SHA256SUMS.txt`，创建正式 GitHub Release 并设为 latest。
5. 核对本版源码、资产和校验和。失败时保留记录并修复原因，不以旧版或候选包宣称本版已交付。

手动 `workflow_dispatch` 只生成候选工件；带连字符的预览/RC 标签也不执行稳定 publish。候选工件保留 30 天，正式安装包以 Release 资产为准。

本地完成原生宿主、SSH 服务与 UI 构建后，可运行 `pnpm build:python-agent`、`pnpm package`、`pnpm package -- --verify` 暂存并复核载荷。通过 `--host-exe`、`--ssh-service-exe`、`--ui-dir` 指定输入，完整参数见 `node scripts/package.mjs --help`。本地产物不等于正式发行完成。

## 覆盖范围

| 范围 | 结论 |
| --- | --- |
| 实机闭环 | 2.1.0 在真实 Provider 与一台真实 Linux 服务器上跑到计划与任务双 `completed`；仅覆盖单目标 |
| 三平台安装包 | 以 `v2.1.5` 对应成功 workflow 的构建与载荷 `--verify` 校验为准 |
| 浏览器交互 | 模拟数据下验证深色/浅色主题、固定三栏布局与六视图切换，控制台无错误 |
| 签名 / 公证 | 安装包未签名，macOS 应用未公证 |
| 未覆盖 | 真实多目标并行、长时间压力、安装版 GUI、跨平台升级组合 |

## 后续工作

多目标并行与长时间压力、安装版 GUI、签名、公证和平台升级覆盖。凭据、私钥和完整模型上下文不写入发布文档。
