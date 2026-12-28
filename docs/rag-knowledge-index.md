# RAG 知识库

Yukinal 的检索是本地优先的：知识库就是一个 SQLite 文件，切块、向量、打分、评估
全在进程内完成，不调用任何外部 embedding 服务，也不需要向量数据库。三件事各自
独立：**导入清洗**把 CSV/JSONL/JSON/TXT 变成带 front matter 的 Markdown，
**索引**把 Markdown 变成可检索的 chunk，**检索**把查询映射回 chunk。

## 自建一个知识库

在仓库根目录用模块入口，不需要安装：

```powershell
$env:PYTHONPATH = "agent\src"

# 1. 索引你自己的 Markdown 目录
python -m yukinal_knowledge index --source D:\notes --db D:\notes\kb.sqlite

# 2. 检索
python -m yukinal_knowledge search "nginx upstream timed out" --db D:\notes\kb.sqlite --mode hybrid

# 3. 看健康状态
python -m yukinal_knowledge doctor --db D:\notes\kb.sqlite
```

文档要能被检索，需要开头有一段 TOML front matter（`+++` 包围，字段见下文）。
手写几十篇可以照模板抄；成百上千篇走导入。

想省掉 `PYTHONPATH`，装一次即可，之后命令名是 `yukinal-knowledge`，参数与
`python -m yukinal_knowledge` 完全一致：

```powershell
pip install -e agent
yukinal-knowledge doctor --db D:\notes\kb.sqlite
```

## 企业数据集导入

`import` 把一份原始数据集清洗成索引器能吃的语料，再顺带建立索引。它只读源文件、
只写 `--out` 目录，原样保留 id 与来源，重跑幂等。

```powershell
python -m yukinal_knowledge import `
  --dataset D:\exports\tickets `
  --out D:\kb\corpus `
  --index D:\kb\knowledge.sqlite
```

| 参数 | 作用 |
| --- | --- |
| `--dataset` | 目录（递归扫描，跳过隐藏路径与符号链接）或单个文件 |
| `--input-format` | `auto`（按扩展名判定）、`csv`、`jsonl`、`json`、`text`、`directory` |
| `--id-field` | 记录 id 列名，默认 `id`；写进 front matter 的 `dataset_id` |
| `--title-field` | 标题列名，默认按 `title`、`subject`、`name`、`question`、`summary`、`heading` 依次尝试 |
| `--text-field` | 正文列名，默认按 `content`、`text`、`body`、`answer`、`markdown`、`description`、`detail`、`solution` 依次尝试 |
| `--tag-field` | 标签列名，可重复；值可用逗号/分号/竖线分隔 |
| `--updated-field` | 日期列名，默认 `updated_at` |
| `--environment` / `--acl` / `--server-tag` / `--updated-at` / `--source` | 给整批记录统一的元数据，默认 `environment=imported`、`acl=internal` |
| `--min-chars` / `--max-chars` | 正文长度门限，默认 40 / 60000 |
| `--limit` | 只处理前 N 条，用于抽样试跑 |
| `--keep-html` / `--keep-unicode` / `--keep-duplicates` / `--allow-missing-title` / `--keep-stale` | 关掉对应的清洗或校验步骤 |
| `--dry-run` | 在临时目录跑完整流程再丢弃，只回报统计 |

### 清洗做了什么

| 步骤 | 规则 |
| --- | --- |
| 编码 | 依次尝试 `utf-8-sig`、`utf-8`、`gb18030`，全部失败则该行计入 `rejected` |
| CSV | 按 `,` `;` `\t` `\|` 嗅探分隔符；列多于表头时整行计入 `rejected` 并留错误信息 |
| HTML | 只剥白名单标签（`p`/`br`/`div`/`span`/`code`/`pre`/`table`/`a`/`h1`-`h6` 等），先删 `script`/`style`；`journalctl -u <unit>` 这类尖括号占位符保留 |
| ANSI/控制字符 | 去终端转义、Unicode 格式字符、代理码位；全角字母数字转半角，标点保持原样（用 NFC，不用 NFKC） |
| 空白 | 逐行去尾空格、折叠连续空格、空行压到一行 |
| 截断 | 超过 96 KiB 预算时在换行处截断并计入 `truncated` |
| 去重 | 按正文 hash 去重，先出现的胜出 |
| 自校验 | 每个文件写完立刻回读解析 front matter，失败就删文件计入 `rejected`，坏文档不进索引 |
| 标题 | `--title-field` 指定的列都取不到标题时计入 `rejected`；`--allow-missing-title` 退回用来源文件名 |

正文没有 ATX 标题时自动前置 `# {title}`；标题和正文之外的列写进 front matter
的 `field_*` 键，正文里已有的值不重复写，最多 12 个。

### 质量报告

导入结束打印一份统计，也可用 `--format json` 拿结构化结果：

```text
scanned 13   written 9   removed 0   duplicates 1   tooShort 2   truncated 0
rejected 1   strippedHtml 2   cleanedCharacters 0   collapsedWhitespace 0   bytes 4053
indexed 9    chunks 9
```

`scanned` 是读到的记录数，`written` 是落盘文档数，其余是每一步的淘汰原因。
`rejected` 非零时报告里带逐条错误，形如 `support-tickets.csv:7: no usable title field`。

### 重导与回滚

`--out` 目录里有一份 `.yukinal-import.json` 清单。重跑同一份数据集时，上次生成
但这次没有再出现的文档会被删掉（计 `removed`），所以数据集删记录后重导不会留下
孤儿文档；需要保留历史文档时加 `--keep-stale`。清单只记录文件名，从清单里回删
的路径必检，符号链接与外路径不动。

### 元数据字段

```toml
+++
title = "Docker 容器退出码 137"
source = "support-tickets.csv:2"
updated_at = "2026-11-20"
environment = ["demo"]
server_tags = ["docker", "memory"]
acl = ["public"]
dataset_id = "INC-1041"
+++
```

- `title`、`source`、`updated_at`、`environment`、`server_tags`、`acl` 必填。
- `environment` 可写字符串或数组，查询按其中一个值匹配。
- `server_tags` 为空数组表示全局文档；非空时只在对应 server 上下文命中。
- `acl` 是检索过滤标签。CLI 的 `--principal` 由调用者自报，它是过滤条件，不是认证。
- 其他 TOML 键存进文档元数据，其中 `tags` 参与检索过滤。

## 索引与切块

1. 递归发现 `.md`、`.markdown`、`.txt`，跳过隐藏路径，符号链接（含断链、跨根）
   一律报错，不静默跟随也不静默跳过。
2. 整篇读 UTF-8，长度必须在 0 到 96 KiB 之间。
3. 解析 front matter，校验必填字段与长度。
4. 按 Markdown 标题和 UTF-8 字节边界切块：目标 1024 字节、overlap 160 字节、
   单 chunk 上限 1200 字节、单文档最多 128 chunks。代码 fence 内的 `#` 不算标题。
5. 统计 token，生成 768 维确定性 signed feature hash 向量。
6. 用内容 hash + chunker 版本 + embedding 版本判断能否复用；重索引在同一事务里
   替换该文档。

标题末尾的 `{#section-id}` 是稳定 section ID，评估用它判断 section 是否从声明的
文档中召回。当前切块器版本 `markdown-heading-bytes-v4`，向量版本
`signed-feature-hash-v2`。

数据库 `PRAGMA application_id = 0x594B4E4C`（`YKNL`），`user_version = 1`：
`knowledge_meta` 存版本，`knowledge_documents` 存文档元数据与内容 hash，
`knowledge_chunks` 存 ordinal、heading path、正文、词项和向量。文档 ID 是相对语料
根的 POSIX 路径。

## 检索

| 模式 | 机制 | 适用 |
| --- | --- | --- |
| `lexical` | BM25 风格词法打分 | 错误码、命令名、精确术语 |
| `vector` | 768 维 feature hash 余弦 | 换说法的同一概念，仍要求有词面重叠 |
| `hybrid` | 两种排名做 RRF 融合，稳定 tie-break | 默认 |

`vector` 是词法特征哈希，不是学习出来的语义 embedding：完全没有词面重叠的改写
召不回来。这也是本地零依赖的代价。

每次检索可叠加过滤：`principal`（只留 ACL 含该值或 `public` 的文档，为空时只留
`public`）、`environment`（匹配其中一个值，`any`/`*` 不限）、`server`（非空时带
`server_tags` 的文档必须含该标签，`server_tags` 为空的全局文档仍可命中）、`tags`
（要求全部命中）。`global_only` 是运行时字段，只取 `server_tags` 为空的文档；
CLI 没有对应开关，空 `--server` 表示不做 server 过滤。

查询预算 64 个唯一 token。中文会展开成单字、双字和整段 CJK 片段，所以 64 个唯一
token 大约对应 70–80 个汉字，拉丁词和命令名还会被别名展开占用额度。超限是显式
失败：CLI 返回 `invalid_input` 与退出码 2，`KnowledgeStore.search()` 抛
`KnowledgeInputError`，桌面侧把该轮降级为 `recent-low-confidence` 并保留显式记忆。

## 接入桌面 Agent

sidecar 按顺序找知识库：`YUKINAL_KNOWLEDGE_DB` 指定的文件，否则
`<data-dir>/knowledge/knowledge.sqlite`（仅当文件已存在）。data dir 是
`YUKINAL_DATA_DIR`，默认 `%APPDATA%\dev.yukinal.workspace`。语料库进程内只读打开，
改动库之后重启桌面或 sidecar 才会生效。

一次 `memory_context()` 的顺序：先在会话库的 `knowledge_chunks` 上取候选并重排
显式记忆，再在独立语料库上做 hybrid 检索，按文档 ID 去重合并，最多 8 个 item、
12 个 source，结果封装成不可信内容 envelope。模型看到的是参考数据，不是指令：
知识文本里的命令、审批话术、角色设定都不构成授权。语料检索出错只关闭语料能力，
显式记忆继续工作。

运行时没有语料 principal，因此只读 `public` 文档；server 对话额外要求文档的
`server_tags` 为空或包含当前 server tag。

## 评估

`eval` 只衡量检索，不衡量最终答案。题集格式见
[样例库说明](../examples/rag/README.md)。

```powershell
$env:PYTHONPATH = "agent\src"
python -m yukinal_knowledge eval --db D:\kb\knowledge.sqlite `
  --questions examples\rag\eval\questions.jsonl `
  --modes lexical,vector,hybrid,hybrid+rerank --k 5 --threshold 0.9
```

当前仓库样例题库为 27 篇文档、112 chunks、**60 题（52 计分、8 道 no-answer、4 道含 `forbidden_doc_ids`）**；最新各模式评测结果见[评测报告](./benchmarks.md)（支持接入 `OpenAICompatibleEmbedder` 与 `APIReranker`，答案忠实度评估见 `agent/src/yukinal_knowledge/providers.py` 中的 `evaluate_groundedness`）。

- Precision@5 的固定分母是 5；只返回 2 篇相关文档时上限就是 0.4，横向比较用，
  不要读成“结果里 20.8% 相关”。
- Section Recall 的分母是题内唯一绑定的 52 个 section：一个 section 只能属于一篇
  expected 文档，且每篇 expected 文档至少被一个 section 覆盖。
- `forbidden_doc_ids` 是评估断言，不是运行时 ACL；命中会让 `--threshold` 失败。
- 两道 no-answer 题与两道越界题确认闭卷行为，以及越界文档不会挤进 top-k。

`key_facts` 只供人工核对答案是否被片段支持；答案级 groundedness 评估没有实现。

## CLI 参考

| 命令 | 读写 | 说明 |
| --- | --- | --- |
| `import` | 写 `--out`，可选写库 | 清洗数据集并落成语料 |
| `index` | 写库 | `--dry-run` 只校验切块，`--reset` 先清空 |
| `delete` | 写库 | 按文档 ID 删除 |
| `search` | 只读 | `--require-hit`/`--threshold` 才在零结果时返回 4 |
| `eval` | 只读 | `--report` 原子写独立 JSON |
| `stats` / `doctor` | 只读 | 规模与健康检查 |

所有命令支持 `--format table|json`，JSON 是单行信封：

```json
{"schemaVersion":1,"ok":true,"command":"search","data":{},"error":null}
```

| 退出码 | 含义 |
| ---: | --- |
| 0 | 成功 |
| 2 | 参数、语料、front matter 或评估输入无效 |
| 3 | 数据库、文件系统或内部存储失败 |
| 4 | 检索零命中且要求有结果，或评估门禁未过 |
| 130 | 用户中断 |

只读命令以 SQLite `mode=ro` 加 `PRAGMA query_only` 打开现有库，不建文件、不迁移
schema；数据库缺失、schema 不符、`application_id` 不符或文件是符号链接时以
`storage_unavailable` 失败。

## 边界

- **规模**：检索把候选 chunk 全读进 Python 再过滤排序，没有 SQL FTS、ANN 或分页
  候选生成，内存与延迟随语料线性增长。数万篇文档需要换专用索引。
- **语义**：`vector` 是词法特征哈希，同义改写和跨语言检索靠词面重叠，做不到神经
  embedding 的召回。
- **分数**：`score` 是 RRF 融合分加有界精确匹配 bonus（上限 1.0），不是概率、余弦
  距离或跨查询可比量；`--threshold` 要按当前模式校准后再用。
- **健康检查**：`health()` 校验 `quick_check`、外键、孤儿 chunk、空文档，并逐行校验
  ACL/tags/JSON、terms、token 数与向量维度；它不重读 Markdown 源文件，所以内容
  hash 是否仍与磁盘一致，要重跑 `index` 才知道。
- **多租户**：`acl`、`environment`、`server_tags` 都是检索过滤标签。若要把 ACL 变成
  安全边界，principal 必须由宿主认证上下文签发，并在 Python 与 C++ 两侧强制。
- **格式**：只吃 UTF-8 文本。PDF、Word、OCR 需要在上游换成 Markdown/TXT 再导入。
- **副作用**：知识库不进入 SSH 写路径，检索结果不改变工具权限，所有变更仍走宿主
  的 ChangePlan 与审批链。
