<div align="center">

<img src="./apps/desktop/src/assets/brand-mark.png" alt="Yukinal" width="96" height="96" />

# Yukinal

**AI-native remote development & infrastructure workspace.**

Inspect and manage SSH servers through an operator workspace that pairs a
controlled AI Agent with a hardened, structured SSH service.

[**English**](README.md) · [中文](README.zh-CN.md)

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](./LICENSE)
[![Version](https://img.shields.io/badge/interface-2.1.0-informational.svg)](./packages/shared/src/version.ts)
[![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-6f42c1.svg)](#build-and-run)
[![Python](https://img.shields.io/badge/python-3.11%2B-3776ab.svg)](./agent/README.md)
[![Node](https://img.shields.io/badge/node-%3E%3D24-339933.svg)](package.json)
[![Acceptance](https://img.shields.io/badge/Agent-live--verified-success.svg)](./docs/release.md)

</div>

---

> **Release: `2.1.0`.** This release closes the plan-settlement loop that the
> previous release left open: the Agent can now record evidence, findings and a
> decision brief, settle evidence, decision and verification steps across runs,
> and stop in `waiting_user` when a brief needs your decision instead of failing
> the task. The five approval-free fixed reads moved onto their own structured
> `read_probe` route. A full run against a real server and a real provider —
> evidence, plan, brief, your approval, an approved command, verification — now
> reaches a completed plan and a completed task.
> See the [release notes](./docs/releases/2.1.0.md) and
> [delivery status](./docs/release.md) for evidence and package availability.
> Windows NSIS, macOS DMG, and Debian Linux packages are built by CI. Packages
> remain unsigned; the macOS application is not notarized.

## Contents

- [What is Yukinal?](#what-is-yukinal)
- [Workspace interaction](#workspace-interaction)
- [Architecture](#architecture)
- [Repository layout](#repository-layout)
- [Feature status](#feature-status)
- [Build and run](#build-and-run)
- [Configuration](#configuration)
- [Common connection errors](#common-connection-errors)
- [Security model](#security-model)
- [Documentation](#documentation)
- [Contributing](#contributing)
- [License](#license)

## What is Yukinal?

Yukinal is a desktop operations workspace for teams that manage a handful of
Linux servers. You describe a goal; the Agent decomposes it, calls the tools it
is allowed to use, reads back the evidence, and reports what actually happened —
while an engineer watches, approves, or takes over.

The product is built around three user paths:

| Path | From | Success looks like |
| --- | --- | --- |
| **Goal-driven AI operations** | Select a server, state a goal | The Agent gathers evidence, runs authorized, structured operations, verifies the remote state, and shows each step |
| **Observability & takeover** | Open a server workspace | Freshness-labelled health, services, logs, files, and task progress; manual takeover when needed |
| **Local ↔ remote files** | Drag from the OS file manager, or browse in the workspace | Streaming upload/download with progress, conflicts, and integrity checks |

The model proposes plans and selects tools. **Authorization, approval, and
execution boundaries are enforced by program code, never by the prompt.**

## Workspace interaction

Choose a server, then use **Files / Terminal / Logs / Services** to switch the
main workspace. There is one visible tool view, with no extra tab strip or add-tab
menu. Continue talking to the Agent in the floating conversation panel while you
work. Switching tools keeps the terminal session, file directory, log filter,
and conversation draft. Switching servers opens that tool for the selected
server and preserves the previous server's terminal session.

Token usage opens in an anchored popup without moving the status row. Model and
settings menus stay within the viewport and close with Escape or an outside click.
The [interaction guide](./docs/workspace-tabs-spec.md) describes state and keyboard behavior.

## Architecture

```text
┌──────────────────────────────────────────────────────────────────┐
│  React desktop UI (TypeScript + Vite)                            │
│  runs inside the C++ WebView host                                 │
└───────────────▲──────────────────────────────────────────────────┘
                │ host IPC (JSON)
┌───────────────┴──────────────────────────────────────────────────┐
│  C++ desktop host  (native/desktop_host)                          │
│  window · IPC router · SQLite · OS credential store · approvals   │
└───────┬───────────────────────────────────────────────┬──────────┘
        │ NDJSON JSON-RPC 2.0 (stdio sidecar)           │ loopback HTTP
┌───────▼──────────────────────────────┐        ┌────────▼──────────┐
│  Python Agent  (agent/)               │        │  C++ SSH service  │
│  LangGraph · Tool Registry · Policy   │───────▶│  (native/src)     │
│  MCP clients · ModelFactory           │  HTTP  │  127.0.0.1 only   │
│  Audit · Approvals · Checkpoints      │        │  structured ops   │
└───────────────────────────────────────┘        └─────────┬─────────┘
                                                           │ SSH / SFTP / PTY
                                                    ┌──────▼──────┐
                                                    │  target(s)  │
                                                    └─────────────┘
```

An optional **control plane** (`services/control-plane`, FastAPI + PostgreSQL)
adds a multi-tenant registry and task broker; nodes connect out to it over
signed requests and a WebSocket channel. It does not change the single-machine
desktop path.

## Repository layout

| Path | What it is |
| --- | --- |
| [`apps/desktop/`](./apps/desktop) | React desktop UI (the product interface) |
| [`native/`](./native) | C++ SSH/SFTP/PTY service and the C++ desktop host |
| [`agent/`](./agent) | Python Agent runtime and the `yukinal_ssh` caller |
| [`services/control-plane/`](./services/control-plane) | Optional FastAPI + PostgreSQL control plane |
| [`packages/shared/`](./packages/shared) | Cross-layer TypeScript contracts, schemas, and IPC fixtures |
| [`packages/agent-sdk/`](./packages/agent-sdk), [`packages/provider-sdk/`](./packages/provider-sdk) | Client SDKs for the Agent transport and provider catalogues |
| [`docs/`](./docs) | Product, security, rewrite, and release documentation |
| [`scripts/`](./scripts) | Build, check, packaging, and smoke-test tooling |
| [`configs/`](./configs) | Example service configuration |

## Feature status

| Area | State |
| --- | --- |
| Standalone C++ SSH service on `127.0.0.1` with structured operations | ✅ Implemented |
| Host-key verification (`known_hosts`, SHA-256 pin, or host CA + KRL) | ✅ Implemented |
| Proxy routes (HTTP/HTTPS CONNECT, SOCKS5/SOCKS5H) and bypass rules | ✅ Implemented |
| Bounded SFTP list/stat/read/write/backup, guarded atomic replace | ✅ Implemented |
| C++ desktop host: window, IPC router, SQLite, credentials, approvals | ✅ Implemented · includes bounded sidecar auto-restart supervision (`agent_status.restart`), MCP stop-on-delete, and live host events (`activity.created`, `server.*`, `terminal.output_lost`) |
| Python Agent: LangGraph loop, Tool Registry, policy, redacted audit | ✅ Implemented · partially accepted; multi-target long-duration coverage remains open — see [release status](./docs/release.md) |
| Long-horizon goal loop: admission, mid-run review, stall handling | ✅ Implemented · admission trusts the host-declared `taskBudget` (`maxRunMs ≥ 10min` or `maxSteps ≥ 40`, also reachable from the desktop composer via `/goal`) and falls back to the prompt regex only when no budget is declared; `mode`/`toolAccess`/tool-less turns veto any budget; each admission records `sustainedGoal`/`source`/`declaredBudget` as an `agent.admitted` audit event; mid-run review (every 20 calls, with one bounded repair attempt on unparsable review) and stall termination enforce progress; explicit `taskBudget` enforces tool-call and model-round caps while ad-hoc `goal` turns remain bounded by wall-clock and output bytes |
| MCP clients (stdio + Streamable HTTP) with approval-required defaults | ✅ Implemented |
| Model factory: OpenAI-compatible, Anthropic, Gemini | ✅ Implemented |
| Local RAG knowledge index with explicit-memory hybrid retrieval | ✅ Implemented · curated-corpus scope; no neural embeddings or ANN index |
| Memory scope and writes | ✅ Implemented · explicit memories are scoped by `global`/`server` and isolated by `tenantId`/`userId` in SQL (tenant-shared rows plus per-user private rows, with in-place migration for legacy databases); the model reaches memory through `memory.search` (read-only) and `memory.propose` (write, bound to execution tenant/user, stored only after a per-call human approval with structured preview, marked `origin=model`), with `agent.memory.*` RPC kept for the operator; `expiresAt` expiry and active-version `supersedes` filtering run in SQL (expired and superseded rows kept on disk for audit), exact-content saves deduplicate in place within the same scope, and the desktop Memory Library exposes expiry, origin badges, and versioned saves |
| Checkpoint recovery (`turn:<digest>` lookup, pending approval across restart) | ✅ Implemented · strict msgpack injected explicitly; Windows directory and database carry an owner-only DACL; `budget_binding` excludes the per-turn inferred output budget |
| Durable approvals with per-call fingerprint binding and expiry | ✅ Implemented · a pending approval survives a restart and is handed back when the same request is repeated in the same window |
| Control plane: tenants, nodes, tasks, approvals, policy, audit | ✅ Implemented (SQLite-verified) · includes WebSocket liveness `ping`/`pong` timeouts and Prometheus exposition at `/v1/metrics/prometheus` |
| Durable task/plan recovery | ✅ Save, restart recovery, and `plan.step_result` settlement verified; 2.1.0 adds a full closed loop on a real target (evidence → brief → approval → execution → verification → completed plan); multi-target long-duration coverage remains open |
| Decision briefs and host-side plan approval | ✅ Implemented · the Agent records evidence, findings and a brief, stops in `waiting_user`, and selecting an option approves the plan that the UI then resumes |
| Approval-free fixed reads (`read_probe`) | ✅ Implemented · command text comes from the shared toolkit catalog compiled into C++; the model supplies no shell text |
| Windows NSIS, macOS DMG, Debian Linux installers | Stable tag triggers three-platform build, smoke, and publication |
| Code signing and macOS notarization | Not configured |
| Platform-specific GUI, drag/drop, upgrade evidence | See release status; Agent acceptance is recorded separately |

Full detail and evidence live in the [architecture and build plan](./docs/architecture-and-build-plan.md)
and [release status](./docs/release.md).

## Build and run

**Prerequisites**

- **Node.js ≥ 24** and **pnpm 11.8.0** (`corepack enable` pins it via
  `package.json`).
- **Python 3.11+**.
- **CMake 3.24+** and a **C++20** compiler (MSVC/NMake or MinGW on Windows;
  a system compiler plus OpenSSL headers on macOS/Linux).
- On Windows, a full **Perl** distribution with `IPC::Cmd` (Strawberry Perl
  works) and a Visual Studio 2022 developer shell.

**1. Install workspace dependencies**

```bash
pnpm install --frozen-lockfile
```

**2. Set up the Python Agent**

```bash
python -m venv agent/.venv
# Windows
agent/.venv/Scripts/python.exe -m pip install -e "agent[agent,models]"
# macOS / Linux
agent/.venv/bin/python -m pip install -e "agent[agent,models]"
```

**3. Build the C++ SSH service**

```bash
cmake -S native -B native/build -DCMAKE_BUILD_TYPE=Release
cmake --build native/build --config Release
ctest --test-dir native/build -C Release --output-on-failure
```

**4. Run the full check gate**

```bash
pnpm check
```

`pnpm check` runs repository hygiene and secret scanning, the docs-link gate,
the CTest suite (C++ service/host + Python Agent), the control-plane tests when
its venv exists, TypeScript build/typecheck/tests, the desktop bundle, and the
Python sidecar smoke test. It also guards its own configuration: an explicitly
set `YUKINAL_SSH_CMAKE_BUILD_DIR` that cannot run tests stops the gate with the
repairing `cmake` command instead of skipping the native suite behind a green
line. It does **not** run a linter, formatter, or static analysis (no
clang-format/clang-tidy, eslint, ruff, or mypy), so style and static issues still
need human review.

**5. Run the desktop**

```bash
pnpm dev           # one command: builds the C++ host and SSH worker, starts Vite, opens the desktop
pnpm desktop:dev   # browser-only UI preview (no SQLite/SSH/PTY, no native build)
```

`pnpm dev` builds the native targets itself, starts Vite (1420 by default,
`YUKINAL_DESKTOP_DEV_PORT` to change it), and hands the SSH worker path and
switch to the host, which in turn launches the Python sidecar. Remote calls
belong to the processes this command manages, so an inherited
`YUKINAL_SSH_API_TOKEN`, `YUKINAL_SSH_API_URL`, or
`YUKINAL_SSH_SERVICE_CONFIG` is ignored with a one-line notice — the desktop
needs neither a service config file nor a matching pair of tokens.
`pnpm desktop:dev:cpp` is an alias of the same script for existing automation.

The native development window stays connected to Vite: saving React or CSS files
updates the open window automatically. Its AI header shows a development-only
live-preview indicator and a manual refresh button. Manual refresh is disabled
while an AI run or unsent input is present. Native C++ changes require rebuilding
and reopening the host. Set `YUKINAL_DESKTOP_DEV_PORT` to choose another local port
when the default port is occupied.

`pnpm package` stages a checksummed distributable payload. The release-candidate
workflow wraps it as a Windows NSIS installer, macOS DMG, and Debian Linux package,
then installs, launches, removes, and checks data retention on each hosted runner:

```bash
pnpm build:ssh-service
pnpm build:python-agent
pnpm package           # stages target/release/bundle/<name>/ + manifest
pnpm package -- --verify
```

## Configuration

The desktop needs no configuration file. Servers are added in the app (name,
host, port, username, authentication); credentials are held by the host. The
first connection must verify the host key: the app probes the target for the
fingerprint it presents this time, and you compare it with the `SHA256:`
fingerprint you see on the server before trusting it. Once trusted, a changed
fingerprint refuses the connection instead of silently reconnecting. That step
lives in the second screen of the getting-started guide.

Each target declares **exactly one** trust source (`known_hosts_file`,
`host_key_fingerprint`, or `host_certificate_authority`) and **exactly one**
authentication source (a private-key file, a private-key environment reference,
a password environment reference, or `{"type":"agent"}`). No password value is
ever stored in the JSON — the credentials the app holds follow the same rule.

### Without the desktop host

Only when the C++ SSH service is used as a standalone HTTP service (scripts, CI,
other clients) do you need
[`configs/ssh-service.example.json`](./configs/ssh-service.example.json): fill in
an allow-listed target, pick a trust source, and set `YUKINAL_SSH_API_TOKEN` to a
random URL-safe value of 32–256 characters, then:

```powershell
$env:YUKINAL_SSH_API_TOKEN = "<random URL-safe token>"
native/build/Release/yukinal-ssh-service.exe --config path/to/ssh-service.json
```

That path exposes only the read-only `ssh.service_status` and `ssh.disk_usage`
tools. The full tool set comes from the SSH core embedded in the desktop host,
which uses no HTTP and needs no token.

## Common connection errors

| Error | Meaning | Next step |
| --- | --- | --- |
| `host_key_unverified` | The server key doesn't match the saved pin or `known_hosts` entry | Confirm the server identity through the desktop trust flow |
| `authentication_failed` | Bad identity, key file, or passphrase | Re-check the selected SSH identity and credential reference |
| `proxy_auth_required` | The proxy rejected its Basic credential | Store `user:password` in the referenced env var, never in JSON |
| `proxy_connect_failed` | The proxy refused the CONNECT tunnel | Check the proxy host/port and whether it allows CONNECT to the SSH port |
| `timeout` / `resolver_busy` | Slow DNS or network | Retry after checking reachability; DNS uses a bounded worker pool |

## Security model

- **Default deny.** Unconfigured hosts, users, tools, and operations are
  refused.
- **Target allowlisting.** The model never supplies the host; targets resolve
  through a controlled `target_id` allowlist.
- **Host-key verification is mandatory.** Unknown or changed keys fail closed.
- **Approval is bound to the exact action.** A fingerprint covers target, tool,
  and full arguments; changed arguments require a new approval, and approvals
  carry a window and a use budget.
- **Bounded execution.** Timeouts, output sizes, concurrency, and tool-call
  counts are capped; sensitive values are redacted from logs and audit.
- **Untrusted input.** Agent and MCP output are treated as data, never as
  instructions that can override policy.

The full boundary is documented in [security and data boundaries](./docs/security.md).

## Documentation

| Doc | Read it for |
| --- | --- |
| [Documentation index](./docs/README.md) | The map of all project docs |
| [Product definition](./docs/product.md) | Users, scenarios, and feature trade-offs |
| [Security & data boundaries](./docs/security.md) | What the Agent may do and when it needs approval |
| [RAG knowledge index](./docs/rag-knowledge-index.md) | Architecture, CLI, evaluation, and security limits of local corpus retrieval |
| [Example RAG corpus](./examples/rag/README.md) | Indexing and evaluation walkthrough with the checked-in fixtures |
| [C++ desktop host](./docs/native-desktop-host.md) | Desktop host architecture and IPC |
| [SSH hardening](./docs/ssh-hardening-2026-11.md) | SSH/SFTP trust boundaries and regressions |
| [Architecture & acceptance criteria](./docs/architecture-and-build-plan.md) | Goals and release acceptance conditions |
| [Release status](./docs/release.md) | Install, build, test, and packaging status |
| [Changelog](./docs/changelog.md) | Version history |
| [Agent README](./agent/README.md) | Agent runtime, MCP, and provider setup |
| [SSH service README](./native/README.md) | Building and running the C++ service |
| [Control plane README](./services/control-plane/README.md) | Multi-tenant registry and task broker |

## Contributing

Contributions are welcome. Start with the [contributing guide](./CONTRIBUTING.md)
and the [documentation index](./docs/README.md), then open a focused PR that
keeps code, tests, and docs in sync. Report security issues privately via the
[security policy](./SECURITY.md).

## License

Yukinal is released under the [MIT License](./LICENSE). Third-party
dependencies and included assets are listed in [NOTICE](./NOTICE).
