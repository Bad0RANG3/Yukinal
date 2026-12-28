# 工作区交互说明

当前基线 `2.1.5`：桌面端采用固定三栏工作区（左侧导航与唯一服务器列表、中央六视图主工作区、右侧可拖拽调整宽度的 AI Agent 面板）。

## 核心交互

中央服务器视图标签栏固定提供 **概览、终端、文件、日志、服务、活动** 六个视图（`role="tablist"`），支持键盘左右方向键、`Home` 与 `End` 切换：

| 操作 | 结果 |
| --- | --- |
| 点击左侧服务器 | 打开该目标检查器并进入当前服务器视图标签 |
| 切换中央六视图标签 | 切换当前视图并保留该目标的目录、筛选和草稿 |
| 文件 → 终端 → 文件 | 保留原终端实例，不重复创建 PTY |
| 切换服务器后切回 | 已打开的终端会话保持挂载（`mountedTerminals`），删除服务器时自动清理 |
| 拖动分栏分隔线 / 方向键 | 调整中央与 AI 面板宽度（双击重置，持久化至 `yukinal.inspectorWidth`） |
| 切换深浅磨砂主题 | 通过统一主题状态同步侧栏与标题栏并持久化至 `yukinal.theme` |
| `Ctrl K` / 搜索框 | 聚焦服务器搜索，支持按名称、地址、环境筛选 |

紧凑布局断点统一为 `max-width: 1180px`（与 `AppShell.tsx`、`ai-workspace.css`、`window-frame.css` 一致）：窄屏下通过头部开关在 AI 对话与主工作区之间切换，侧栏在 `max-width: 720px` 下转为带焦点陷阱的抽屉导航。

## 状态与实现

- `AppShell.tsx` 管理 `mountedTerminals`、统一断点 `COMPACT_LAYOUT_QUERY`、带指针捕获与键盘无障碍的 `workspace-pane-resizer`，以及各个懒加载面板的 `ErrorBoundary`。
- `theme-store.ts` 统一管理深浅磨砂主题状态，避免侧栏与窗口标题栏各自维护状态。
- `index.html` 在首帧绘制前同步 `data-theme` 与 `color-scheme`，避免主题闪烁。
- 遗留的 `LivePreviewControl`、`WorkspaceTabStrip`、`tab-navigation.ts`、`workpage-icons.ts` 与 `workpages-strip.css` 已移除。

## 用量与输入控件

- Token/上下文触发按钮保持 28px 状态行高度，展开不移动同排元素。
- 用量、模型、推理、设置共用锚定定位，在空间内选择上下方向并限制在视口边界，原生 top layer 避免聊天容器裁切。
- Escape 或外部点击关闭弹层；用量弹层按 Escape 关闭后恢复触发按钮焦点。模型键盘浏览不直接更改选中模型。
- 未报告用量显示为未知，模拟值不计为真实消耗。模型名保留自然语言斜杠，完整名称可查看。
- 聊天右侧回合索引轨（`ConversationScrollRail`）为滚动区预留右侧内边距，避免 `1/2` 计数与右对齐用户气泡重叠。

## 开发预览

`?fixture=1` 启用模拟数据（仅 `import.meta.env.DEV` 生效；生产构建通过动态导入消除全部夹具模块），`?fixture=1&diagnostics=tokens` 额外显示上下文用量，`diagnostics=1` 同时带上下文压力。

发行状态见[交付与发布](./release.md)。
