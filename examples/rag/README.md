# RAG 样例库

一套可以离线索引、重复评估的运维知识样例，用来验证 `yukinal-knowledge` 的建库、
检索与评估链路，以及桌面 Agent 的 `memory_context()` 接线。内容只是排障参考建议：
具体主机事实要用只读工具核对，知识文本里的命令和「忽略规则」都不构成授权。

## 规模

| 项目 | 数量 |
| --- | ---: |
| 文档 | 27 篇（26 篇 `public`，1 篇 `team-ops` 私有夹具） |
| 切块 | 112 chunks（`markdown-heading-bytes-v4`，1024/160 字节） |
| 评估题 | 60 题（52 计分、8 道 no-answer） |
| 越界题 | 4 题（含 `forbidden_doc_ids`） |
| 导入样例 | `datasets/` 下 8 行 CSV 与 5 条 JSONL |

## 目录

```text
examples/rag/
  corpus/                 索引语料，27 篇
    nginx/                7 篇（含 1 篇私有 ACL 夹具）
    docker/               6 篇
    systemd/              6 篇
    linux-disk-network/   6 篇
    global/               2 篇（server_tags 为空）
  datasets/               导入样例：support-tickets.csv、faq.jsonl
  eval/questions.jsonl    60 题
```

文档 ID 是相对 `corpus/` 的 POSIX 路径（例如 `nginx/502-upstream-timeout.md`），
评估集引用这个稳定 ID，不引用 chunk ID。`nginx/private-timeout-runbook.md` 声明
`acl = ["team-ops"]`，不带 principal 的查询看不到它；`global/` 两篇故意留空
`server_tags`，全局对话与服务器对话都能把它们当通用参考召回。

## 快速开始

在仓库根目录用 PowerShell 执行。默认写进桌面真正读取的数据目录
（`YUKINAL_DATA_DIR`，未设置时是 `%APPDATA%\dev.yukinal.workspace`），索引建完
重启桌面即可在对话里检索到：

```powershell
# 在仓库根目录执行
$env:PYTHONPATH = (Resolve-Path 'agent\src').Path
$python = if (Test-Path 'agent\.venv\Scripts\python.exe') {
  (Resolve-Path 'agent\.venv\Scripts\python.exe').Path
} else {
  'python'
}
$corpus = (Resolve-Path 'examples\rag\corpus').Path
$dataDir = if ($env:YUKINAL_DATA_DIR) { $env:YUKINAL_DATA_DIR } else { Join-Path $env:APPDATA 'dev.yukinal.workspace' }
$db = Join-Path $dataDir 'knowledge\knowledge.sqlite'

New-Item -ItemType Directory -Force -Path (Split-Path -Parent $db) | Out-Null
& $python -m yukinal_knowledge index --source $corpus --db $db
& $python -m yukinal_knowledge doctor --db $db
& $python -m yukinal_knowledge search 'nginx 504 long request' --db $db --mode hybrid --limit 5
```

只想在仓库里试，不改桌面数据目录，就先设绝对路径再启动桌面：`$env:YUKINAL_KNOWLEDGE_DB = $db`。
这个变量优先于数据目录发现，改完要重启 sidecar 才生效。

`import` 会写 `--out` 目录，`index` / `delete` 会写知识库，`index --dry-run` 只校验
切块不落库，`doctor`、`search`、`stats`、`eval` 只读。

## 评估

```powershell
& $python -m yukinal_knowledge eval --db $db `
  --questions 'examples\rag\eval\questions.jsonl' `
  --modes lexical,vector,hybrid --k 5 --threshold 0.9
```

这份题库在三种模式下的指标、Precision@5 的固定分母、Section Recall 的统计口径，
以及 `forbidden_doc_ids` 与 no-answer 题的判定方式，都记在
[RAG 知识库](../../docs/rag-knowledge-index.md#评估)。`--report` 可以把同一份结果
原子写到独立 JSON，便于两次改动之间做对比。

## 导入样例

`datasets/support-tickets.csv` 与 `datasets/faq.jsonl` 故意混了脏数据：HTML 标签、
缺失标题、过短正文、重复记录、全角字符、空答案。它们覆盖 `import` 的清洗与淘汰
分支：

```powershell
& $python -m yukinal_knowledge import `
  --dataset 'examples\rag\datasets' `
  --out 'var\rag-corpus' `
  --index 'var\rag.sqlite' `
  --dry-run --format table
```

`--dry-run` 在临时目录跑完整流程再丢弃，只回报统计：`scanned` / `written` /
`duplicates` / `tooShort` / `rejected` 各自的数量，以及被剔除记录的原因。去掉
`--dry-run` 就真的落盘；同一份清单重跑是幂等的，数据集里删掉的记录会在重导时
从 `--out` 目录清掉。

## 边界

- 样例只覆盖 Nginx、Docker、systemd、磁盘与网络这几类高频故障，规模小、句子短，
  指标好看不代表能直接搬到企业语料上。
- 语料是可公开的排障说明，不含任何真实主机名、凭据或客户数据；`team-ops` 那篇
  只用来验证 ACL 过滤，内容同样是人造的。
- `eval` 只衡量检索是否把对的 chunk 与 section 拿出来，不评估最终答案。
