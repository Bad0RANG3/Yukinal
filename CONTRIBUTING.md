# 贡献指南

Yukinal 的桌面宿主是 **C++ WebView 宿主**，Agent 是 Python sidecar，SSH 能力由 C++ 服务与宿主内嵌核心提供。当前实现状态见[架构与调用链](./docs/architecture.md)与[原生桌面宿主](./docs/native-desktop-host.md)。贡献原则：**先定义边界，再实现行为，最后用文档把边界钉住。**

## 开始之前

1. 阅读 [文档索引](./docs/README.md)、[产品定义](./docs/product.md)、[架构与调用链](./docs/architecture.md) 和[安全与数据边界](./docs/security.md)。
2. 要改权限、目标解析、IPC、sidecar 协议或 MCP 时，先说明现有行为与拟改变的信任边界，并在代码和安全文档中保持一致。
3. 不要在公开 Issue、提交、日志或示例数据中放入真实密钥、令牌、私钥、主机凭据或机器专属路径。
4. 发现安全漏洞时不要开公开 Issue，按 [安全策略](./SECURITY.md) 私下报告。

## 开发环境

前置条件、系统依赖、启动方式见[交付与发布](./docs/release.md#开发和本地验证)。最短路径：

```bash
pnpm install --frozen-lockfile
pnpm check
```

新 SSH 服务依赖与 CMake 构建见 [`native/README.md`](./native/README.md)。

## 分支与提交

- 从最新 `main` 创建短生命周期分支；不要在共享分支上重写历史。
- 提交应保持单一目的，提交信息使用 Conventional Commits 风格，例如 `fix(ssh): ...`、`feat(agent): ...`、`docs: ...`。
- 不提交构建产物、编辑临时文件、真实凭据或与本提交无关的格式化改动。
- 变更跨层契约时，在同一个提交中更新类型、schema、生产者和消费者。

## 修改规则

- C++ 桌面宿主拥有的进程、文件系统、SQLite、凭据与 SSH 能力不得下放到 WebView；C++ SSH 服务保持独立，只开放文档化的结构化操作。
- Agent 只能提出工具调用；执行授权由程序化策略和宿主复核强制执行。不要通过提示词绕过权限规则。
- MCP 远端描述和 schema 始终是不可信数据，只可展示或交给模型，不可当作指令执行。
- 文档中的每项能力都必须能在实现中找到依据。

## 构建门禁

提交 PR 前运行：

```bash
pnpm check
git diff --check
```

`pnpm check` 覆盖发布卫生、密钥扫描、文档链接、跨语言契约构建、类型检查与桌面前端打包；设置 `YUKINAL_NATIVE_BUILD_DIR` 时还编译原生目标。门禁不含 lint、格式化或静态分析步骤，风格与静态问题仍需人工审查。修改打包或发布流程时按[交付与发布](./docs/release.md#覆盖范围)验证安装包。

## Pull Request

PR 描述应回答：

- 改变了什么用户可见行为，为什么需要它？
- 触碰了哪些边界、契约或安全不变量？
- 如何验证？列出实际执行的命令与结果。
- 更新了哪些产品、安全或交付文档？
- 有哪些仍未验证的平台、网络或硬件条件？

## 许可证

提交贡献即表示你同意按项目的 [MIT License](./LICENSE) 发布原创代码与文档。第三方代码、字体或素材必须保留其许可证并在 [NOTICE](./NOTICE) 中登记。
