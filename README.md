<div align="center">

<img src="./apps/desktop/src/assets/brand-mark.png" alt="Yukinal" width="88" height="88" />

# Yukinal

**AI-native remote operations workspace for SSH servers.**

Pair a controlled AI Agent with a hardened C++ SSH/SFTP service in one desktop workspace.

[**English**](README.md) · [中文](README.zh-CN.md)

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](./LICENSE)
[![Version](https://img.shields.io/badge/release-2.1.5-10b981.svg)](https://github.com/Bad0RANG3/Yukinal/releases/tag/v2.1.5)
[![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-6f42c1.svg)](#build-and-run)
[![Node](https://img.shields.io/badge/node-%3E%3D24-339933.svg)](./package.json)
[![Python](https://img.shields.io/badge/python-3.11%2B-3776ab.svg)](./agent/README.md)

<br />

<picture>
  <source media="(prefers-color-scheme: light)" srcset="./docs/images/ui-workspace-light.png" />
  <source media="(prefers-color-scheme: dark)" srcset="./docs/images/ui-workspace-dark.png" />
  <img src="./docs/images/ui-workspace-dark.png" alt="Yukinal desktop workspace" width="100%" />
</picture>

</div>

---

> **Latest release: `2.1.5`** — Refactored desktop UI with neutral graphite & light frosted themes, fixed 3-column workspace, and structured server overview cards.
> Download installers from [GitHub Releases](https://github.com/Bad0RANG3/Yukinal/releases/tag/v2.1.5) (Windows `.exe`, macOS `.dmg`, Debian `.deb`) · Read [Release Notes](./docs/releases/2.1.5.md) & [Delivery Status](./docs/release.md). *(Installers are currently unsigned; macOS app is not notarized.)*

## Highlights

- **Fixed 3-column workspace** — Left navigation & server list, center unified 6-tab server view (**Overview · Terminal · Files · Logs · Services · Activity**) with persistent terminal sessions, and a permanently docked right AI Agent panel.
- **Goal-driven AI operations** — Describe an objective; the Agent gathers evidence via read-only probes, drafts a decision brief, pauses for human approval before mutations, executes authorized steps, and verifies the result.
- **Hardened C++ / libssh2 transport** — Structured SSH/SFTP/PTY service bound to `127.0.0.1` with mandatory host-key verification (`known_hosts`, SHA-256 pin, or Host CA + KRL) and proxy routing (HTTP CONNECT, SOCKS5/SOCKS5H).
- **Code-enforced boundaries** — The model proposes plans and selects tools; **target allowlisting, exact-action approvals, timeouts, and redaction are enforced by native and Python code, never by prompts.**

## Workspace UI

| Dark Graphite (Default) | Light Frosted |
| :---: | :---: |
| ![Yukinal Dark Graphite UI](./docs/images/ui-workspace-dark.png) | ![Yukinal Light Frosted UI](./docs/images/ui-workspace-light.png) |

- **Left sidebar** keeps **Operations / Settings** and the single server directory with instant search (`Ctrl K`).
- **Center workspace** presents structured CPU / Memory / Disk KPI cards, system tiles, mounts, and Docker containers, and switches cleanly across Terminal, Files, Logs, Services, and Activity without dropping open PTY sessions.
- **Right AI panel** stays anchored in place across view switches and supports OpenAI-compatible, Anthropic, Gemini, and MCP tools.

## Architecture

```text
┌──────────────────────────────────────────────────────────────────┐
│  React Desktop UI (TypeScript + Vite)                            │
│  rendered inside the native C++ WebView host                     │
└───────────────▲──────────────────────────────────────────────────┘
                │ Host IPC (JSON)
┌───────────────┴──────────────────────────────────────────────────┐
│  C++ Desktop Host (native/desktop_host)                          │
│  window · IPC router · SQLite · OS keychain · approval tickets   │
└───────┬───────────────────────────────────────────────┬──────────┘
        │ NDJSON JSON-RPC 2.0 (stdio sidecar)           │ loopback / native
┌───────▼──────────────────────────────┐        ┌───────▼──────────┐
│  Python Agent (agent/)               │        │  C++ SSH Service │
│  LangGraph · Tool Registry · Policy  │───────▶│  (native/src)    │
│  MCP Clients · ModelFactory · Audit  │  HTTP  │  127.0.0.1 only  │
└──────────────────────────────────────┘        └────────┬─────────┘
                                                         │ SSH / SFTP / PTY
                                                  ┌──────▼──────┐
                                                  │  Target(s)  │
                                                  └─────────────┘
```

An optional multi-tenant **Control Plane** ([`services/control-plane/`](./services/control-plane)) provides a FastAPI + PostgreSQL node registry and task broker without changing the local desktop path.

## Capability Summary

| Area | Status | Notes |
| --- | --- | --- |
| **C++ SSH / SFTP / PTY Core** | ✅ Ready | Structured ops, host-key pinning & CA/KRL, CONNECT/SOCKS5 proxies, bounded SFTP |
| **C++ Native Desktop Host** | ✅ Ready | WebView UI shell, SQLite state, OS credential store, sidecar supervision, live events |
| **Python Agent & Plan Loop** | ✅ Live-verified | Evidence → brief → approval → execution → verification closed loop on a real target |
| **Approvals & Recovery** | ✅ Ready | Exact-argument approval fingerprints, expiry, checkpoint recovery across restarts |
| **Models, MCP & Memory** | ✅ Ready | OpenAI-compatible / Anthropic / Gemini, stdio & HTTP MCP, scoped SQL memory + local RAG |
| **Cross-platform Installers** | ✅ CI-built | Windows NSIS, macOS Intel DMG, Debian `.deb` with install/uninstall smoke tests |
| **Code Signing & Multi-target Stress** | ⏳ Open | Installers unsigned; multi-target long-duration & packaged GUI acceptance remain open |

See [Delivery & Release Status](./docs/release.md) and [Architecture & Build Plan](./docs/architecture-and-build-plan.md) for full test evidence and scope boundaries.

## Security Model

- **Default deny** — Unconfigured hosts, tools, paths, and operations are rejected.
- **Target allowlisting** — The model only references configured `target_id`s, never raw hostnames or SSH flags.
- **Mandatory host-key verification** — First connection requires explicit fingerprint verification; changed keys fail closed.
- **Action-bound approvals** — Approval tickets bind target, tool, full arguments, and expiry; changed arguments require a new decision.
- **Bounded & redacted** — Execution time, output bytes, concurrency, and tool budgets are capped; credentials are never logged or stored in plaintext JSON.
- **Untrusted outputs** — Remote stdout, logs, and MCP responses are treated as data and can never authorize mutations.

Full threat model and invariants: [Security & Data Boundaries](./docs/security.md) · [SSH Hardening](./docs/ssh-hardening-2026-11.md).

## Build and run

### Download an installer

Prebuilt packages for Windows, macOS (Intel), and Debian/Ubuntu Linux are published on [GitHub Releases](https://github.com/Bad0RANG3/Yukinal/releases/tag/v2.1.5) — no local Node.js or Python installation is required.

### Build from source

**Prerequisites:** Node.js ≥ 24, pnpm 11.8.0 (`corepack enable`), Python 3.11+, CMake 3.24+ with a C++20 compiler (on Windows: VS 2022 C++ tools + Strawberry Perl).

```bash
# 1. Install JS workspace dependencies
pnpm install --frozen-lockfile

# 2. Set up the Python Agent virtual environment
python -m venv agent/.venv
# Windows:
agent/.venv/Scripts/python.exe -m pip install -e "agent[agent,models]"
# macOS / Linux:
agent/.venv/bin/python -m pip install -e "agent[agent,models]"

# 3. Run the desktop app (builds native C++ host & SSH worker + starts Vite)
pnpm dev

# Or preview the UI in a browser with fixture data (no native build needed)
pnpm desktop:dev
```

Run the full local verification gate:

```bash
pnpm check
```

<details>
<summary><strong>Manual native build, packaging, standalone SSH service & common connection errors</strong></summary>

#### Native build & CTest

```bash
cmake -S native -B native/build -DCMAKE_BUILD_TYPE=Release
cmake --build native/build --config Release
ctest --test-dir native/build -C Release --output-on-failure
```

#### Stage & verify a release payload

```bash
pnpm build:ssh-service
pnpm build:python-agent
pnpm package
pnpm package -- --verify
```

#### Standalone HTTP SSH service (without desktop host)

Configure an allowlisted target in [`configs/ssh-service.example.json`](./configs/ssh-service.example.json), set a 32–256 char URL-safe `YUKINAL_SSH_API_TOKEN`, and start:

```powershell
$env:YUKINAL_SSH_API_TOKEN = "<random-url-safe-token>"
native/build/Release/yukinal-ssh-service.exe --config path/to/ssh-service.json
```

#### Common connection errors

| Error | Meaning | Next step |
| --- | --- | --- |
| `host_key_unverified` | Key mismatch against saved pin or `known_hosts` | Verify the server SHA-256 fingerprint via the desktop trust prompt |
| `authentication_failed` | Invalid identity, key file, or passphrase | Check the selected SSH identity and credential reference |
| `proxy_auth_required` | Proxy rejected Basic credentials | Store `user:password` in the referenced env var (never in JSON) |
| `proxy_connect_failed` | Proxy refused the CONNECT tunnel | Check proxy host/port and SSH port policy |
| `timeout` / `resolver_busy` | Slow DNS or unreachable host | Verify reachability and retry |

</details>

## Project Layout & Docs

| Area | Location |
| --- | --- |
| Desktop UI (React + Vite) | [`apps/desktop/`](./apps/desktop) |
| C++ SSH Service & Native Host | [`native/`](./native) · [README](./native/README.md) |
| Python Agent Runtime | [`agent/`](./agent) · [README](./agent/README.md) |
| Shared Contracts & SDKs | [`packages/shared/`](./packages/shared), [`packages/agent-sdk/`](./packages/agent-sdk), [`packages/provider-sdk/`](./packages/provider-sdk) |
| Optional Control Plane | [`services/control-plane/`](./services/control-plane) · [README](./services/control-plane/README.md) |
| Full Documentation Index | [`docs/README.md`](./docs/README.md) · [Product](./docs/product.md) · [Security](./docs/security.md) · [Release](./docs/release.md) · [Changelog](./docs/changelog.md) |

## Contributing & License

Contributions are welcome — see [CONTRIBUTING.md](./CONTRIBUTING.md) and report security vulnerabilities privately via [SECURITY.md](./SECURITY.md).

Released under the [MIT License](./LICENSE). Third-party attributions are listed in [NOTICE](./NOTICE).
