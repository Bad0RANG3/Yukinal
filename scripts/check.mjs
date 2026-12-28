#!/usr/bin/env node
/**
 * Local build gate: hygiene, contracts, types, bundle.
 *
 * Stages, in order:
 *   1. repository hygiene (publication rules, secret scan, documentation links)
 *   2. Python agent test suite when agent/.venv is configured
 *   3. native compile when YUKINAL_NATIVE_BUILD_DIR points at a configured build
 *   4. contract libraries (consumers import their dist/*.d.ts)
 *   5. typecheck, desktop bundle
 *
 * A failed stage stops the run. Exit 2 means the environment cannot run the gate as
 * configured, exit 1 means a stage ran and failed.
 */

import { existsSync } from "node:fs";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { spawnCommandSync } from "./lib/commands.mjs";

/** The Python executable inside agent/.venv when present. */
export function agentPythonExecutable(exists = existsSync) {
  const candidates =
    process.platform === "win32"
      ? [resolve("agent/.venv/Scripts/python.exe")]
      : [resolve("agent/.venv/bin/python"), resolve("agent/.venv/bin/python3")];
  return candidates.find((candidate) => exists(candidate));
}

/** The native build directory named by the environment, when it is configured. */
export function nativeBuildDirectory(env = process.env, exists = existsSync) {
  const configured = env.YUKINAL_NATIVE_BUILD_DIR?.trim();
  if (!configured) return undefined;
  const directory = resolve(configured);
  return exists(join(directory, "CMakeCache.txt")) ? directory : undefined;
}

/** argv for `cmake --build`; NMake ignores `--parallel` and warns. */
export function nativeBuildArgs(directory) {
  return ["--build", directory, "--config", "Release", "--parallel"];
}

export function stepsFor({ native = undefined, agentPython = undefined, node = process.execPath } = {}) {
  return [
    { name: "publication hygiene", command: node, args: ["scripts/check-publication.mjs"] },
    { name: "secret scan", command: node, args: ["scripts/check-secrets.mjs"] },
    { name: "docs links", command: node, args: ["scripts/check-docs-links.mjs"] },
    {
      name: "python agent tests",
      command: agentPython ?? "python",
      args: ["-m", "pytest", "agent/tests", "-q"],
      skip: !agentPython,
      skipReason: "create agent/.venv with pytest to run Python agent tests",
    },
    {
      name: "native build",
      command: "cmake",
      args: nativeBuildArgs(native ?? "native/build"),
      skip: !native,
      skipReason: "set YUKINAL_NATIVE_BUILD_DIR to a configured CMake build directory",
    },
    {
      name: "build contract libs",
      command: "pnpm",
      args: ["--filter", "@yukinal/shared", "--filter", "@yukinal/provider-sdk", "--filter", "@yukinal/agent-sdk", "build"],
    },
    { name: "typecheck", command: "pnpm", args: ["-r", "--if-present", "typecheck"] },
    { name: "desktop bundle (vite build)", command: "pnpm", args: ["--filter", "@yukinal/desktop", "build"] },
  ];
}

async function main() {
  if (!existsSync("pnpm-workspace.yaml")) {
    console.error("run this from the repository root");
    process.exit(2);
  }
  const configured = process.env.YUKINAL_NATIVE_BUILD_DIR?.trim();
  const native = nativeBuildDirectory();
  const agentPython = agentPythonExecutable();
  if (configured && !native) {
    console.error(`\n✗ native build: ${configured} has no CMakeCache.txt`);
    console.error(`  fix: cmake -S native -B "${configured}"`);
    process.exit(2);
  }

  let failures = 0;
  for (const step of stepsFor({ native, agentPython })) {
    if (step.skip) {
      console.log(`\n── ${step.name}: skipped (${step.skipReason})`);
      continue;
    }
    console.log(`\n── ${step.name}`);
    const result = spawnCommandSync(step.command, step.args, { stdio: "inherit" });
    if (result.status !== 0) {
      failures += 1;
      console.error(`✗ ${step.name} failed (exit ${result.status})`);
      break;
    }
    console.log(`✓ ${step.name}`);
  }

  console.log(failures === 0 ? "\ncheck: green" : `\ncheck: ${failures} step(s) failed`);
  process.exit(failures === 0 ? 0 : 1);
}

const invokedDirectly =
  process.argv[1] !== undefined && import.meta.url === pathToFileURL(resolve(process.argv[1])).href;
if (invokedDirectly) {
  main().catch((error) => {
    console.error(error);
    process.exit(1);
  });
}
