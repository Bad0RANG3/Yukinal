# Python Agent Node

This distribution contains the stdlib SSH service caller and the Python Agent
Runtime. It uses a shared Tool Registry, JSON Schema validation, tenant/user/
target/risk policy, parameter-bound approvals, append-only audit events, MCP
clients and a bounded LangGraph workflow. The model loop supports OpenAI
compatible endpoints, Anthropic and Gemini through their official LangChain
adapters. The desktop approval response RPC is wired through the Python sidecar;
its catalog includes read-only tools and plan-bound, approval-required actions.
The Python runtime can create a host-validated durable plan and carries the
host's active step binding into subsequent calls. Full task/plan recovery and
broader write-capable desktop tools remain future work.

**Restoring a pending approval works across a restart, within one window.**
The checkpoint thread is located by a per-turn `checkpoint_key` the sidecar stores
on the conversation turn. That key is `turn:<digest>` — a digest of
`(session, target, mode, permissionMode, policyId, toolAccess, planBinding,
promptText, taskId)` — and it is written for **every** admitted turn, so repeating
the same request resolves to the same thread and hands the paused graph back. A
different window has a different session id, so its digest differs and it starts
fresh. `checkpoint_binding` remains the verifier: scope, target, allowed tools,
budget or goal mode changing still fails closed. Comparing a restored snapshot
checks the turn, not the archive: the system prompt and this turn's user message
must match, while the replayed history prefix may legitimately differ because it
is re-projected from the store (a paused turn becomes a collapsed incomplete-turn
record, memory reorders, compaction moves anchors). A finished turn is never
replayed — repeating it starts a new request.

Only in `permissionMode=auto` does the turn after a real change become a
**read-only confirmation turn**, because nobody saw the first result; a second
change is refused before dispatch. See
[the security boundaries](../docs/security.md) and [release status](../docs/release.md).

A rejection is an outcome the model owns. The denied call is delivered back as a
failed `ToolMessage` with the assistant's own `tool_call_id`, the loop continues for
one more round, and the answer is the model's. Re-proposing the same action after a
denial is refused as `tool_repetition_detected`, so re-asking cannot turn a refusal
into an invitation to reword it.

## Install

```powershell
python -m pip install -e "agent[agent,models]"
```

The `yukinal_ssh` client itself uses only the Python standard library. The
`yukinal_agent` package requires LangGraph, the official MCP Python SDK and
JSON Schema validation. The `models` extra installs the OpenAI, Anthropic and
Google Gemini LangChain adapters. Python 3.11+ is supported.

## Configure and run a model

Provider selection and credentials stay outside agent business logic. In
standalone use, supply the API key through an environment variable name. A host
integration can pass a per-run credential to
`ModelFactory.create_with_api_key`; the key is not added to `ModelConfig` or
audit data. OpenAI-compatible local endpoints can run without a credential and
do not inherit a machine-level OpenAI key.

```python
import os

from yukinal_agent import (
    AgentBudget, JsonlAuditSink, ModelConfig, ModelDrivenAgent, ModelFactory,
    PolicyEngine, PrincipalScope, ToolRegistry,
)
from yukinal_agent import register_ssh_tools
from yukinal_ssh import SshServiceClient

registry = ToolRegistry(
    JsonlAuditSink("var/audit/tool-calls.jsonl"),
    PolicyEngine({
        ("tenant-a", "operator-7"): PrincipalScope(
            allowed_tools=frozenset({"ssh.service_status"}),
            allowed_target_ids=frozenset({"staging-web-01"}),
            allowed_risk_levels=frozenset({"read"}),
        )
    }),
)
register_ssh_tools(registry, SshServiceClient(os.environ["YUKINAL_SSH_API_TOKEN"]))
model = ModelFactory().create(ModelConfig(
    provider="openai",  # Also supports openai-compatible, anthropic and gemini.
    model="${LLM_MODEL}",
    api_key_env="LLM_API_KEY",
    wire_api="responses",  # OpenAI-compatible only: "chat" or "responses".
    base_url="${LLM_BASE_URL}",
    timeout_seconds=60,
    max_output_tokens=2048,
))
agent = ModelDrivenAgent(registry, model, AgentBudget(max_tool_calls=8))
result = await agent.run(
    task_id="task-123", tenant_id="tenant-a", user_id="operator-7",
    prompt="Check nginx on staging-web-01.",
    allowed_tools={"ssh.service_status"},
    allowed_target_ids={"staging-web-01"},
    host_target={
        "host": "remote",
        "serverId": "staging-web-01",
        "environment": "staging",
    },
)
```

For state-changing tools, the runtime returns `awaiting_approval` with a
fingerprint bound to task, tenant, user, tool, target and the full argument
object. Only the trusted embedding host should provide the corresponding
approval reference on a subsequent run; changed arguments produce a different
fingerprint. Sensitive argument values are redacted from the review object.
Tool calls still pass through the registry and policy on every execution.

## Sidecar protocol

Install `agent[agent,models]`, set `YUKINAL_DATA_DIR` to the private per-user
data directory, and launch `yukinal-agent`. The process speaks version
1.0 JSON-RPC 2.0 over newline-delimited stdin/stdout; stdout is reserved for
frames and diagnostics go to stderr. Frames are capped at 24 MiB. The current
Python sidecar implements `initialize`, `system.ping`, `tools.list`,
`system.describe`, `provider.test`, text-only `agent.run.start`, and
`agent.run.stop`; `agent.approval.respond` resumes a pending approval, and
`provider.models` returns model catalogs for all three providers. Over the same
NDJSON connection it can request host-side tool
execution and fetch the host's MCP catalog. The first integrated set contains
read-only server, Docker, systemd, package and file tools, plus `docker.restart`,
`systemd.restart`, `package.install`, and MCP tools the host marks low-risk. The
host remains the final authorization boundary. When a
registered tool requires approval, the sidecar emits the approval event, accepts
the desktop's response RPC, and resumes the paused call; rejection and expiry
stop the graph without retrying. With `YUKINAL_DATA_DIR` set, the production
sidecar stores LangGraph checkpoints in a private `agent-state` SQLite database
and can restore the same run's pending approval after a process restart. This
does not yet restore the desktop task/plan lifecycle. Checkpoints can contain
prompts and tool output; the SQLite file is not encrypted. POSIX builds restrict
the state directory and database to the current user, while Windows relies on
the per-user application-data ACL. Multimodal prompts and write-capable desktop
tools are still being migrated. Desktop package builds select the frozen Python
sidecar; installed-app lifecycle and cross-platform acceptance remain in progress.

When `YUKINAL_SSH_API_TOKEN` is explicitly passed to the Python sidecar, it
registers the read-only `ssh.service_status` and `ssh.disk_usage` tools backed by the C++ service. Disk usage reads the root filesystem with a fixed command and returns byte counts plus the use percentage. In
the desktop autoconfiguration path, the Python sidecar resolves the selected
`host_target.serverId` through Host RPC and starts a one-target C++ service for
that call. `target_id` is not part of the model-visible input schema. The
desktop host forwards the C++ service credentials only to the Python sidecar.

## Local RAG knowledge index

The `agent` package installs a `yukinal-knowledge` command and an equivalent
`python -m yukinal_knowledge` module entry for a local RAG index. It stores
Markdown or text chunks in a dedicated SQLite database, supports BM25-style
lexical search, deterministic signed-feature-hash vectors, and
reciprocal-rank-fusion hybrid search. The vectors are not neural embeddings, and
retrieval scans candidate chunks in Python rather than providing a
production-scale ANN service.

```powershell
$env:PYTHONPATH = "agent/src"
python -m yukinal_knowledge import --dataset examples/rag/datasets --out var/import-out --environment demo --acl public --index var/knowledge/knowledge.sqlite
python -m yukinal_knowledge index --source examples/rag/corpus --db var/knowledge/knowledge.sqlite
python -m yukinal_knowledge search "nginx 504 long request" --db var/knowledge/knowledge.sqlite --mode hybrid --format json
python -m yukinal_knowledge eval --db var/knowledge/knowledge.sqlite --questions examples/rag/eval/questions.jsonl --modes lexical,vector,hybrid --threshold 0.9
```

`import` is the ingestion path for real datasets: it reads CSV, JSONL, JSON, or
plain text, maps id/title/text/tag/date columns, strips a whitelisted set of HTML
tags, falls back across UTF-8 and GB18030, deduplicates by content hash, applies
length gates, and writes Markdown with TOML front matter. `--dry-run` runs the
whole pipeline in a temporary directory and keeps only the report; a manifest in
the output directory makes re-imports incremental. See
[`docs/rag-knowledge-index.md`](../docs/rag-knowledge-index.md) for the field
mapping and cleaning rules.

`doctor`, `stats`, `search`, and `eval` open the database read-only; `index`,
`import`, and `delete` are the write commands. Documents are capped at 96 KiB and
128 chunks per document; oversized input fails instead of being silently
truncated. ACL and environment fields are retrieval metadata, not
authentication. A search without a principal returns only `public` documents, and
an optional `--principal` is self-asserted input rather than a host-verified
identity. Corpus results entering the desktop Agent are bounded untrusted
references and cannot authorize a mutation.

Explicit saved memories live in the conversation database and use FTS5
candidates plus local hybrid reranking. The standalone corpus is a different
SQLite database: the sidecar opens it read-only from `YUKINAL_KNOWLEDGE_DB`, or
from `<data-dir>/knowledge/knowledge.sqlite` only when that file already exists.
Invalid or missing corpus configuration leaves explicit memory working and
disables corpus retrieval. Desktop direct import stores Markdown/TXT memories
without ACL metadata; use the CLI for ACL-bearing documents.

Desktop development uses this runtime by default. Create the environment from the
repository root and install the runtime dependencies:

```powershell
python -m venv agent/.venv
agent/.venv/Scripts/python.exe -m pip install -e "agent[agent,models]"
pnpm dev
```

`pnpm dev` builds the C++ host and SSH worker, starts Vite, and launches the desktop
the sidecar runs under. `pnpm desktop:dev` is the browser-only UI preview; the C++ host
is the only desktop host. `pnpm desktop:dev:cpp` is an alias of `pnpm dev`.

For a desktop package, also install the `package` extra and run `pnpm package`;
this stages the frozen sidecar (with its available third-party licence texts) into the C++ host distributable.

On macOS or Linux, use `agent/.venv/bin/python` for the install command. Set
`YUKINAL_PYTHON` to another interpreter path when needed.

## Register and run tools

MCP responses are validated before the Tool Registry normalizes them: a result
must be JSON-compatible, no deeper than 32 levels, and at most 4 MiB, 100,000
nodes, and 10,000 content blocks. Oversized or cyclic responses fail with a
stable tool error instead of being copied into the Agent result.

`SshServiceClient` provides Python wrappers for the C++ service's fixed
read-only connection check, service inventory, Docker listing/logs/inspection,
systemd inspection, package inspection, and bounded server logs, plus structured
Docker and systemd restart and package installation operations. Each wrapper
validates its parameters before sending a structured operation. Its
`sftp_publish_no_replace` method accepts only canonical absolute sibling paths
and calls the C++ `sftp_publish_no_replace` operation; unsupported servers fail closed. These client methods do not automatically
add Agent tools; the embedding host still chooses which operations to register
and authorize.

The standalone `ModelDrivenAgent` API receives the identity and allowlists from
its embedding host. In the desktop bridge, the Python sidecar exposes registered
read-only tools and plan-bound write actions. It passes the resolved target and
action call to the desktop host, which remains responsible for authenticated
permission, plan, and approval checks. The model never supplies those claims.

```python
import asyncio
import os

from yukinal_agent import (
    AgentWorkflow,
    JsonlAuditSink,
    MCPClientManager,
    MCPServerConfig,
    ToolRegistry,
    register_ssh_tools,
)
from yukinal_ssh import SshServiceClient


async def main() -> None:
    registry = ToolRegistry(JsonlAuditSink("var/audit/tool-calls.jsonl"))
    register_ssh_tools(registry, SshServiceClient(
        os.environ["YUKINAL_SSH_API_TOKEN"],
        os.environ.get("YUKINAL_SSH_API_URL", "http://127.0.0.1:8765"),
    ))

    async with MCPClientManager() as mcp:
        await mcp.connect(MCPServerConfig(
            name="ops-tools",
            transport="streamable_http",
            url="${OPS_MCP_URL}",
            header_refs={"Authorization": "OPS_MCP_TOKEN"},
            read_only_tools=frozenset({"lookup_service"}),
        ))
        await mcp.register_tools("ops-tools", registry)
        workflow = AgentWorkflow(registry)
        result = await workflow.run(
            task_id="task-123",
            tenant_id="tenant-a",
            user_id="operator-7",
            allowed_tools={"ssh.service_status", "mcp.ops-tools.lookup_service"},
            allowed_target_ids={"staging-web-01"},
            host_target={
                "host": "remote",
                "serverId": "staging-web-01",
                "environment": "staging",
            },
            tool_calls=[{
                "name": "ssh.service_status",
                "arguments": {"service": "nginx.service"},
            }],
        )
        print(result.status, result.results)


asyncio.run(main())
```

An MCP tool is write-capable and approval-required by default. The local
`read_only_tools` configuration is the only way to classify a discovered MCP
tool as read-only; server annotations and descriptions do not change policy.
Remote MCP endpoints must use HTTPS, and credentials are read through named
environment references. Stdio servers receive only the environment values
explicitly referenced in their config. For bearer authentication, the
referenced header value should include the `Bearer ` prefix.

Audit events record task/tenant/user, target, tool, argument names and types,
timing, result shape, approval status and a stable error code. Raw arguments,
tool results and exception text are not written to the audit file. The JSONL
file is created with owner-only permissions where the platform supports them.

Each event also carries `call_id`, the agent-level call identity, so the
pre-approval attempt row, the post-approval execution row and the operator's
verdict row can be joined. The verdict (`approved` / `rejected`) is written by
`ToolRegistry.audit_decision` when the approval RPC arrives; without it a
rejected call would leave only `started`/`awaiting_approval` in the file and the
decision would exist solely in the conversation transcript.

## Host `server.exec` denylist

The C++ desktop host can load an operator denylist from the JSON file named by
`YUKINAL_SSH_SERVER_EXEC_DENYLIST_CONFIG`. The file can contain only the policy
field; it does not need SSH target, credential, port, or token settings:

```json
{
  "server_exec_denylist": [
    "rm -rf /",
    {"pattern": "^shutdown", "regex": true, "case_insensitive": true}
  ]
}
```

The host reloads the file for each `server.exec` request. A missing, unreadable,
oversized, malformed, or invalid configured file fails closed. A denied command
returns `denied_by_policy` before the host consumes the approval ticket or sends
the request to SSH. The approval card can appear before the host checks the
command; approval alone does not bypass this policy. The older
`YUKINAL_SSH_SERVICE_CONFIG` path remains a fallback for deployments that keep
the denylist in their full SSH service config. The dedicated host variable is
not forwarded to the Agent sidecar, so it does not replace desktop SSH
autoconfiguration or its ephemeral target credentials.

## Operating procedure and runbooks

The agent owns the outcome. It works through one procedure, defined in
`agent/src/yukinal_agent/operations_policy.py`:

    understand → look → diagnose → do it → verify → report

`OPERATIONS_PROCEDURE` is prompt text, deliberately. The loop runs no stage checks,
so the procedure is a contract the model is asked to keep; what code enforces is the
per-call approval, the single-use host ticket, the repetition and unknown-outcome
guards, and the host's own target and command rules. A runbook is only a *starting
point* for a matching request.

There is one permission model, not a tier per environment. A `goal` run exposes every
registered tool; each state-changing call pauses for the user's approval, and the host
re-checks the target, the exact input, the operator's command blacklist and its own
one-shot ticket before anything runs. `readonly`/`plan` expose read-only tools only.
Durable tasks and their plans remain available for scheduled investigations, but they
are no longer a precondition for a conversation to change a host.

`RUNBOOKS` holds curated standard procedures for the failures this product is used
for: disk or inode exhaustion, a service down or returning 502, high CPU/memory,
log triage, deploy/configuration change, and an unhealthy container. Each defines
the evidence to collect (by registered tool name), common causes, ordered steps, a
verification requirement and the condition under which the agent must stop and
ask. Selection reads only the current user instruction: code blocks are stripped,
and a pure question about a failure ("what is a 502?") does not select a runbook
because it asks for knowledge rather than work. `test_operations_policy.py` fails
if a runbook names a tool the desktop build no longer registers.

### Stages are derived, not claimed

`agent_stage.py` maps executed tool results to a stage, and the loop emits
`agent.stage` only when that stage changes:

| Stage | Reached when |
| --- | --- |
| `intake` | the run has not executed anything yet |
| `evidence` | a read succeeded |
| `diagnosis` | a read failed, or an effectful call's outcome is unknown/failed after dispatch |
| `plan` | `investigation.plan` recorded a plan |
| `change` | an effectful call succeeded (or may have run) |
| `verify` | a read succeeded after a change |
| `report` | the run produced its final answer |

The stage is an observation of what ran, never the model's own claim, so the UI may
show it as fact. It changes nothing about what the agent is allowed to do.

A denied, approval-pending or invalid call changes no stage: nothing ran, and the
target did not change. The event carries `runId` and, for a durable task,
`taskId`. The shared schema, the desktop channel gate, the watch strip and the
chat header consume it; an older sidecar that does not emit it simply keeps the
generic run-state label.

#### Fixed read-only commands

A health check used to cost a `server.exec` approval per question. Five tools now
exist whose **command is a constant in the shared catalog**
(`agent/src/yukinal_ssh/toolkit_catalog.json`, compiled into the C++ SSH service as
well) — the model supplies no shell text, there is nothing to inject into, and the
command cannot be widened by an argument:

| Tool | Fixed command |
| --- | --- |
| `system.swap` | `grep -E '^(SwapTotal\|SwapFree\|SwapCached):' /proc/meminfo` |
| `filesystem.inodes` | `df -i -x tmpfs -x devtmpfs -x squashfs` |
| `filesystem.mounts` | `df -hT -x tmpfs -x devtmpfs -x squashfs` |
| `system.time` | `date -Is` |
| `filesystem.exists` | one `test -e` built from an allowlisted, metacharacter-free path |

They are registered as reads with no approval because the command is a constant in
the catalog, not because the model says so. They run over the structured
`read_probe` SSH operation rather than `server.exec`, so the approval ledger and the
"`server.exec` belongs to an action plan step" rule stay exactly as they were, and
the output caps, timeouts and redaction are unchanged. The catalog is deliberately
tiny: everything else still goes through `server.exec` and a person. Adding
commands one at a time would create a second, less-reviewed shell.

A path prefix in the catalog that ends with `/` also allows the directory itself
(`/var/log` is inside `/var/log/`). The C++ service and the Python caller use that
one rule, so a path the Agent accepted is never refused downstream.

`command_effect.py` classifies a `server.exec` command string as an observation or
an effect. It affects **stage reporting only** — never authorization, approval or
execution — and it fails closed: anything not positively recognised as a chain of
pure readers keeps its declared `destructive` risk. Known limitation: a quoted
alternation such as `grep -E '^(A|B):'` is treated as effectful because it contains
`|`.

## Diagnostic read tools

Three fixed, read-only operations exist because diagnosing a host without them
means a high-risk `server.exec`:

- `server.processes` — process table ranked by CPU (pid, parent, user, CPU/memory
  percent, state, elapsed seconds, command).
- `server.ports` — listening TCP/UDP sockets with the owning process when the SSH
  user may read it, and `processInfoAvailable: false` when it may not.
- `filesystem.list` — one directory level (name, type, size), non-recursive, with
  the same credential-path blocklist as `filesystem.read`.

The model supplies no flags for these: every call runs the same bounded command.

## Running without the desktop app

```powershell
$env:PYTHONPATH = "agent/src"
python -c "import os; from yukinal_ssh.client import SshServiceClient; print(SshServiceClient(os.environ['YUKINAL_SSH_API_TOKEN'], 'http://127.0.0.1:7788').health())"
```

The caller has no third-party runtime dependency. The Agent runtime extras
(`agent[agent,models]`) are only needed for model-backed runs and MCP; the
knowledge CLI in `src/yukinal_knowledge` needs nothing beyond the standard
library.
