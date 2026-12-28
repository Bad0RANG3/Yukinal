# Yukinal 文档

当前发行版本为 `2.1.5`：桌面端固定三栏工作区（左侧导航与服务器列表、中央六视图与终端保活、右侧固定 AI Agent 面板），中性石墨磨砂配色与深浅双主题，后端 SSH/SFTP 与审批边界未放宽。详细说明见[2.1.5 发行说明](./releases/2.1.5.md)与[交付与发布](./release.md)。

## 从哪里开始

| 目的 | 阅读 |
| --- | --- |
| 了解和启动项目 | [中文 README](../README.zh-CN.md)、[English README](../README.md) |
| 本版变化与安装包状态 | [2.1.5 发行说明](./releases/2.1.5.md)、[交付与发布](./release.md) |
| 四工具、浮栏、状态和键盘行为 | [工作区交互说明](./workspace-tabs-spec.md) |
| 布局与控件 | [界面表达与皮肤约定](./ui-design-system.md) |
| 用户路径与功能范围 | [产品定义](./product.md) |
| Agent 权限与方法 | [安全与数据边界](./security.md)、[运维 Agent 处理流程](./ops-agent-procedure.md) |
| RAG 知识库：导入、清洗、检索、评估 | [RAG 知识索引](./rag-knowledge-index.md)、[示例语料](../examples/rag/README.md) |
| Agent 评测、红队对抗与基准数据 | [评测报告](./benchmarks.md)、[Docker 故障靶场](../examples/eval-lab/README.md) |

## 实现与历史

| 主题 | 阅读 |
| --- | --- |
| 分层、调用链与信任边界 | [架构与调用链](./architecture.md) |
| C++ 宿主与构建 | [原生桌面宿主](./native-desktop-host.md) |
| SSH 加固 | [SSH 安全与终端边界](./ssh-hardening.md) |
| 变更历史 | [变更记录](./changelog.md) |

## 文档规则

- 文档只陈述当前实现；旧设计在 Git 历史中保留，不在此归档。
- 新版本同步应用版本、README、变更记录和 `releases/<version>.md`。
- 凭据、审批、远端副作用变更同步[安全与数据边界](./security.md)，秘密不入文档。

贡献方式见[贡献指南](../CONTRIBUTING.md)。
