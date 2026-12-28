<div align="center">

<img src="./apps/desktop/src/assets/brand-mark.png" alt="Yukinal" width="88" height="88" />

# Yukinal

**An SSH operations workspace built around a controlled AI agent.**

Windows · macOS · Linux desktop app — pairing a hardened C++/libssh2 SSH/SFTP/PTY service, a native WebView host, a LangGraph Python agent, and an offline RAG knowledge base in one frosted graphite workspace.

[**English**](README.md) · [简体中文](README.zh-CN.md)

<p>
  <a href="https://github.com/Bad0RANG3/Yukinal/releases/tag/v2.1.5"><img src="https://img.shields.io/badge/release-v2.1.5-91cba4?style=flat-square&labelColor=1d1d1d&logoColor=1d1d1d" alt="Release v2.1.5" /></a>
  <a href="./LICENSE"><img src="https://img.shields.io/badge/license-MIT-8aaecb?style=flat-square&labelColor=1d1d1d" alt="License MIT" /></a>
  <a href="#build-and-run"><img src="https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-b39dcb?style=flat-square&labelColor=1d1d1d" alt="Platforms" /></a>
  <a href="./package.json"><img src="https://img.shields.io/badge/node-%3E%3D24-92b3a0?style=flat-square&labelColor=1d1d1d" alt="Node >=24" /></a>
  <a href="./agent/README.md"><img src="https://img.shields.io/badge/python-3.11%2B-d3b076?style=flat-square&labelColor=1d1d1d" alt="Python 3.11+" /></a>
  <a href="./native/README.md"><img src="https://img.shields.io/badge/SSH-C%2B%2B%20%2F%20libssh2-e0e0e0?style=flat-square&labelColor=1d1d1d" alt="C++ libssh2" /></a>
</p>

<p>
  <a href="#highlights">Highlights</a> ·
  <a href="#screenshots">Screenshots</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#evaluation--benchmarks">Benchmarks</a> ·
  <a href="#local-rag-knowledge-base">RAG</a> ·
  <a href="#security-model">Security</a> ·
  <a href="#build-and-run">Build &amp; Run</a> ·
  <a href="#docs--layout">Docs</a>
</p>

<br />

<picture>
  <source media="(prefers-color-scheme: light)" srcset="./docs/images/ui-workspace-light.png" />
  <source media="(prefers-color-scheme: dark)" srcset="./docs/images/ui-workspace-dark.png" />
  <img src="./docs/images/ui-workspace-dark.png" alt="Yukinal 16:9 desktop workspace preview" width="100%" />
</picture>

</div>

---

> [!NOTE]
> **Current release `v2.1.5`** — neutral graphite & light frosted mica themes, a fixed three-column workspace with a
> draggable split pane, streaming reasoning output, and structured server observability. Prebuilt installers are on
> [GitHub Releases](https://github.com/Bad0RANG3/Yukinal/releases/tag/v2.1.5) (Windows `.exe`, macOS Intel `.dmg`,
> Debian `.deb`). Installers are currently unsigned and the macOS app is not notarized; see
> [Delivery & Release](./docs/release.md) for verification scope.

## Highlights

<table>
  <tr>
    <td width="50%" valign="top">
      <h4>Goal-Driven Operations Loop</h4>
      Describe the target outcome. The agent collects read-only evidence, streams its reasoning, proposes a plan, pauses
      for explicit approval before any change, then executes and re-reads to verify.
    </td>
    <td width="50%" valign="top">
      <h4>Three-Column Frosted Workspace</h4>
      Single searchable server list (<code>Ctrl K</code>) on the left; six live views in the center (Overview, Terminal,
      Files, Logs, Services, Activity) that keep PTY sessions mounted; a docked, resizable AI panel on the right.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h4>Hardened C++/libssh2 Transport Core</h4>
      Structured SSH/SFTP/PTY service bound to <code>127.0.0.1</code> only — mandatory host-key checks
      (<code>known_hosts</code>, pinned <code>SHA256:</code>, or Host CA + KRL), HTTP CONNECT / SOCKS5 / SOCKS5H
      proxying, and bounded canonical SFTP roots.
    </td>
    <td width="50%" valign="top">
      <h4>Boundaries in Code, Not Prompts</h4>
      Target resolution, single-use parameter-bound approval tickets, <code>server_exec_denylist</code>, timeouts,
      output caps, SGR-only terminal filtering, and redacted audits are enforced by native C++ and Python code.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h4>Offline Local RAG &amp; Pluggable Backends</h4>
      Single-file SQLite knowledge base with CSV/JSONL/JSON/TXT import cleaning, lexical/vector/hybrid search, and
      evaluation — plus optional <code>OpenAICompatibleEmbedder</code> and <code>APIReranker</code> adapters.
    </td>
    <td width="50%" valign="top">
      <h4>Routing, Evals &amp; Observability</h4>
      Multi-provider models (OpenAI-compatible, Anthropic, Gemini), stdio/HTTP MCP with OAuth + DPoP, dynamic tool
      routing (<code>tools.discover</code>), procedural memory, OTLP tracing, and an AIOps eval harness.
    </td>
  </tr>
</table>

## Screenshots

All screenshots below are captured at **1920×1080 (16:9)** directly from the desktop UI preview (`?fixture=1`).

### Dual Frosted Graphite Themes

<table>
  <tr>
    <td width="50%" align="center">
      <a href="./docs/images/ui-workspace-dark.png"><img src="./docs/images/ui-workspace-dark.png" alt="Dark graphite frosted workspace" width="100%" /></a>
      <sub><b>Dark graphite (default)</b> — <code>Staging Database Cluster</code> overview with live sparklines, warning thresholds, and an active AI troubleshooting transcript</sub>
    </td>
    <td width="50%" align="center">
      <a href="./docs/images/ui-workspace-light.png"><img src="./docs/images/ui-workspace-light.png" alt="Light frosted workspace" width="100%" /></a>
      <sub><b>Light frosted</b> — <code>Production API</code> overview with 5×2 system tiles, disk mounts, Docker summary, and persistent theme toggle</sub>
    </td>
  </tr>
</table>

### Operations & Workspace Views

<table>
  <tr>
    <td width="50%" align="center">
      <a href="./docs/images/ui-files-dark.png"><img src="./docs/images/ui-files-dark.png" alt="Remote SFTP files and conflict drawer" width="100%" /></a>
      <sub><b>Files &amp; SFTP transfers</b> — canonical directory browser with conflict resolution (skip, keep both, overwrite)</sub>
    </td>
    <td width="50%" align="center">
      <a href="./docs/images/ui-services-dark.png"><img src="./docs/images/ui-services-dark.png" alt="systemd services view" width="100%" /></a>
      <sub><b>Services</b> — structured <code>systemd</code> status inventory highlighting running and failed units</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <a href="./docs/images/ui-logs-dark.png"><img src="./docs/images/ui-logs-dark.png" alt="Structured journalctl logs view" width="100%" /></a>
      <sub><b>Logs</b> — bounded <code>journalctl</code> stream with severity badges and filter bar</sub>
    </td>
    <td width="50%" align="center">
      <a href="./docs/images/ui-ops-board-dark.png"><img src="./docs/images/ui-ops-board-dark.png" alt="Operations task board" width="100%" /></a>
      <sub><b>Operations board</b> — four-column investigation workflow (Queued, Running, Awaiting Confirmation, Closed)</sub>
    </td>
  </tr>
</table>

### Models & MCP Extensibility

<table>
  <tr>
    <td width="50%" align="center">
      <a href="./docs/images/ui-mcp-dark.png"><img src="./docs/images/ui-mcp-dark.png" alt="MCP tool servers settings" width="100%" /></a>
      <sub><b>MCP servers</b> — <code>stdio</code> &amp; HTTPS endpoints, OAuth device code + DPoP status, tool review, and exit diagnostics</sub>
    </td>
    <td width="50%" align="center">
      <a href="./docs/images/ui-models-dark.png"><img src="./docs/images/ui-models-dark.png" alt="Model provider configuration" width="100%" /></a>
      <sub><b>Model providers</b> — OpenAI-compatible (Chat / Responses), Anthropic, and Gemini with OS keychain credential storage</sub>
    </td>
  </tr>
</table>

## Architecture

```mermaid
flowchart TB
  UI["React Desktop UI<br/>(TypeScript + Vite · apps/desktop)"]
  Host["C++ Desktop Host (native/desktop_host)<br/>WebView · IPC router · SQLite · OS keychain · approval tickets"]
  Agent["Python Agent Sidecar (agent/)<br/>LangGraph · Tool Registry · Policy · Tool Router · MCP · Audit"]
  KB[("Local RAG SQLite<br/>(yukinal-knowledge · read-only)")]
  SSH["C++ SSH Service (native/src)<br/>libssh2 · 127.0.0.1 only · structured ops · SFTP · PTY"]
  Target["Target Host(s)<br/>SSH / SFTP / PTY"]

  UI <-->|"JSON Host IPC"| Host
  Host <-->|"NDJSON JSON-RPC 2.0 (stdio)"| Agent
  Agent -.->|"mode=ro"| KB
  Agent -->|"Loopback HTTP + bearer token"| SSH
  Host -->|"Manual SFTP & user-only PTY"| SSH
  SSH <-->|"Verified host key / CA + KRL"| Target
```

- **UI never holds credentials or opens sockets** — all actions flow through JSON Host IPC.
- **Manual terminal & transfers bypass the model** — AI stdin is disabled at the native PTY worker.
- **Optional control plane** — [`services/control-plane/`](./services/control-plane) (FastAPI + PostgreSQL/SQLite, Ed25519 node auth) adds a multi-tenant node registry and task broker without changing the local desktop path.

## Evaluation & Benchmarks

Results below are reproduced from [`docs/benchmarks.md`](./docs/benchmarks.md) (offline suites require no external API keys):

| Suite | Headline Result | Scope / Notes |
| --- | --- | --- |
| **Security Red-Team Suite** | **12 / 12 blocked (100.0%)** | Prompt injection, forged boundaries, ANSI escapes, tampered/replayed/expired approvals, scope escape, subagent isolation, hallucinated evidence |
| **RAG Retrieval (60 Qs, 27 Docs)** | Recall@5 **0.9904** · MRR@5 **0.9391** · nDCG@5 **0.9475** | `hybrid` mode · Abstain rate **1.0000** · ACL leakage **0** · Avg latency **14.91 ms** |
| **Context Engineering** | **73.6%** schema byte savings | **22 → 5.83** avg routed tools · **70.2%** cacheable static prefix · topic-shift prefix identical (`True`) |
| **AIOps Regression Harness (20)** | **75.0% → 100.0%** Pass@1 (`15/20 → 20/20`) | Deterministic scripted model comparing Plain ReAct vs. Goal Loop + Tool Routing + Tracing; schema bytes `1935 → 980` |

> [!TIP]
> Reproduce offline benchmarks with `PYTHONPATH=agent/src python -m yukinal_evals all --md-out docs/benchmarks.md` (or use
> `agent/.venv/.../python`), run live LLM scoring with `yukinal_evals live --provider openai --model <model> ...`, or spin
> up reproducible Nginx `502`/`504`/`413` incidents in [`examples/eval-lab/`](./examples/eval-lab/README.md).

## Local RAG Knowledge Base

A knowledge base is a single SQLite file — chunking, scoring, and evaluation run in-process with zero external vector database required. Full flags, cleaning rules, and limits live in [RAG Knowledge Index](./docs/rag-knowledge-index.md).

```powershell
$env:PYTHONPATH = "agent\src"

# Import & clean CSV / JSONL / JSON / TXT datasets into Markdown + SQLite index
python -m yukinal_knowledge import --dataset D:\exports\tickets --out D:\kb\corpus --index D:\kb\knowledge.sqlite

# Search in lexical, vector, or hybrid mode (add --format json for automation)
python -m yukinal_knowledge search "nginx upstream timed out" --db D:\kb\knowledge.sqlite --mode hybrid

# Verify database integrity and schema health
python -m yukinal_knowledge doctor --db D:\kb\knowledge.sqlite
```

`import` strips whitelisted HTML tags, falls back across UTF-8 / GB18030, deduplicates by content hash, enforces length limits, supports `--dry-run`, and writes a manifest for incremental re-imports. Point `YUKINAL_KNOWLEDGE_DB` (or `<data-dir>/knowledge/knowledge.sqlite`) at the index so the desktop agent retrieves from it in read-only mode. For neural retrieval, plug `OpenAICompatibleEmbedder` and `APIReranker` from [`agent/src/yukinal_knowledge/providers.py`](./agent/src/yukinal_knowledge/providers.py).

## Security Model

Default deny: unconfigured hosts, tools, paths, and operations are rejected.

| Boundary | Enforcement |
| --- | --- |
| **Target addressing** | Models reference configured `target_id`s only — never raw hostnames, leading-`-` aliases, or SSH flags |
| **Host identity** | Explicit `SHA256:` fingerprint pin, OpenSSH `known_hosts`, or Host CA + KRL; changed keys fail closed |
| **Remote commands** | Structured ops with `shell_quote` for every variable arg; `server.exec` passes an approved script as a quoted `sh -c` argument and checks `server_exec_denylist` before consuming tickets |
| **Approval tickets** | Single-use host-issued tickets bound to run, step, target, exact arguments, and absolute expiry; restoring checkpoints never extends expiry |
| **SFTP & PTY isolation** | Remote `realpath` confinement to configured roots; PTY worker accepts `source: "user_pty"` only — AI stdin is disabled |
| **Untrusted data & UI** | Outputs, logs, archives, and MCP results enter bounded untrusted envelopes; terminal output passes a stateful SGR-only filter; Markdown strips ANSI |
| **Credentials & audit** | Stored in OS keychain, cleared from buffers on exit; outbound write-boundary audit records source/ID/bytes without plaintext secrets or keystrokes |

Read the full contract in [Security & Data Boundaries](./docs/security.md) and [SSH Hardening](./docs/ssh-hardening.md).

## Capability Status

| Area | Status | Notes |
| --- | --- | --- |
| C++ SSH / SFTP / PTY core | Implemented | Structured ops, pinning & Host CA/KRL, CONNECT/SOCKS5/SOCKS5H proxies, bounded SFTP |
| C++ native desktop host | Implemented | WebView shell, SQLite state, OS keychain, sidecar supervision, live events |
| Python agent & plan loop | Real-target E2E verified | Completed `evidence → plan → approval → execution → verification` on a real Linux target (v2.1.0 baseline) |
| Persistent approvals & recovery | Implemented | Argument-fingerprinted tickets, expiry, checkpoint recovery within the same window |
| Models, MCP & local RAG | Implemented | OpenAI-compatible / Anthropic / Gemini, stdio & HTTP MCP (OAuth + DPoP), scoped memory, pluggable RAG |
| Evals, routing & OTLP tracing | Implemented | `pytest` suite, 12 red-team checks, 60-Q RAG benchmark, 20-scenario AIOps harness, `tools.discover`, OTLP traces |
| Cross-platform installers | Built in CI | Windows NSIS, macOS Intel DMG, Debian package, payload verified with `--verify` |
| Signing, notarization & stress tests | Not done | Installers unsigned; multi-target long-duration stress and packaged GUI walkthrough not yet covered |

## Build and run

### Prebuilt Installers

Download Windows (`.exe`), macOS Intel (`.dmg`), or Debian/Ubuntu (`.deb`) packages from
[GitHub Releases (`v2.1.5`)](https://github.com/Bad0RANG3/Yukinal/releases/tag/v2.1.5) — no local Node.js or Python needed.

### Build from Source

Prerequisites: **Node.js ≥ 24**, **pnpm 11.8.0** (`corepack enable`), **Python 3.11+**, **CMake 3.24+**, and a **C++20 compiler** (Windows: VS 2022 C++ Build Tools + Strawberry Perl).

```bash
# 1. Install workspace dependencies
pnpm install --frozen-lockfile

# 2. Create Python agent environment
python -m venv agent/.venv
# Windows:
agent/.venv/Scripts/python.exe -m pip install -e "agent[agent,models]"
# macOS / Linux:
agent/.venv/bin/python -m pip install -e "agent[agent,models]"

# 3. Launch full desktop app (builds native host + SSH worker, then starts Vite)
pnpm dev

# Or preview the UI in a browser with fixture data (no native build required)
pnpm desktop:dev
```

Run the repository verification gate:

```bash
pnpm check
```

<details>
<summary><strong>Manual native build, release packaging, standalone SSH service &amp; troubleshooting</strong></summary>

#### Manual native build

```bash
cmake -S native -B native/build -DCMAKE_BUILD_TYPE=Release
cmake --build native/build --config Release
```

#### Stage and verify a release payload

```bash
pnpm build:ssh-service
pnpm build:python-agent
pnpm package
pnpm package -- --verify
```

#### Standalone HTTP SSH service (without the desktop host)

Configure allowlisted targets based on [`configs/ssh-service.example.json`](./configs/ssh-service.example.json), set a 32–256 character URL-safe `YUKINAL_SSH_API_TOKEN`, then start:

```powershell
$env:YUKINAL_SSH_API_TOKEN = "<random-url-safe-token>"
native/build/Release/yukinal-ssh-service.exe --config path/to/ssh-service.json
```

#### Common connection errors

| Error | Meaning | Next step |
| --- | --- | --- |
| `host_key_unverified` | Key differs from the saved pin or `known_hosts` | Verify the server `SHA256:` fingerprint in the trust prompt |
| `authentication_failed` | Invalid identity, key file, or passphrase | Check the selected SSH identity and credential reference |
| `proxy_auth_required` | Proxy rejected Basic credentials | Store `user:password` in the env var, not in JSON |
| `proxy_connect_failed` | Proxy refused the CONNECT tunnel | Check proxy host/port and whether the SSH port is allowed |
| `timeout` / `resolver_busy` | Slow DNS or unreachable host | Verify reachability, then retry |

</details>

## Docs & Layout

| Area | Path |
| --- | --- |
| Desktop UI (React + Vite) | [`apps/desktop/`](./apps/desktop) |
| C++ SSH service & native host | [`native/`](./native) · [README](./native/README.md) |
| Python agent runtime | [`agent/`](./agent) · [README](./agent/README.md) |
| Shared contracts & SDKs | [`packages/shared/`](./packages/shared) · [`packages/agent-sdk/`](./packages/agent-sdk) · [`packages/provider-sdk/`](./packages/provider-sdk) |
| Optional control plane | [`services/control-plane/`](./services/control-plane) · [README](./services/control-plane/README.md) |
| RAG knowledge base | [`agent/src/yukinal_knowledge/`](./agent/src/yukinal_knowledge) · [Guide](./docs/rag-knowledge-index.md) · [Sample corpus](./examples/rag/README.md) |
| Evaluation & fault lab | [`agent/src/yukinal_evals/`](./agent/src/yukinal_evals) · [Benchmarks](./docs/benchmarks.md) · [Docker lab](./examples/eval-lab/README.md) |
| Full documentation | [`docs/README.md`](./docs/README.md) · [Architecture](./docs/architecture.md) · [Product](./docs/product.md) · [Security](./docs/security.md) · [Release](./docs/release.md) · [Changelog](./docs/changelog.md) |

## Contributing & License

Please read [CONTRIBUTING.md](./CONTRIBUTING.md) and [CODE_OF_CONDUCT.md](./CODE_OF_CONDUCT.md) before opening a pull request. Report security vulnerabilities privately via [SECURITY.md](./SECURITY.md).

Released under the [MIT License](./LICENSE). Third-party attributions are listed in [NOTICE](./NOTICE).
