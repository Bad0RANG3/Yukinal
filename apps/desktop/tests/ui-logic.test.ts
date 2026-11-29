import assert from "node:assert/strict";
import { afterEach, test } from "node:test";
import { AGENT_PERMISSION_MODES, AGENT_RUN_MODES, IPC_COMMANDS, isReadOnlyRunMode } from "@yukinal/shared";
import { callDesktop } from "../src/lib/ipc.js";
import { installHost, removeHost } from "./host-mock.js";
import { PRIMARY_NAV, useWorkspaceStore } from "../src/stores/workspace-store.js";
import { agentScope } from "../src/features/agent/run-scope.js";
import { buildServerInput, type ServerFormValues } from "../src/features/servers/server-form.js";
import { resetAdmissionOnFailure, RunLifecycle, type PendingAdmission } from "../src/features/agent/run-lifecycle.js";
import {
  AUDIO_ATTACHMENT_ACCEPT,
  audioAttachmentUrl,
  FILE_ATTACHMENT_ACCEPT,
  promptPartsWithAttachments,
  readAudioAttachment,
  readDocumentAttachment,
  readImageAttachment,
  readTextFileAttachment,
} from "../src/features/agent/image-attachments.js";
import {
  appendAssistantDelta,
  appendEntries,
  appendReasoningDelta,
  appendToolCall,
  entriesFromMessages,
  MAX_TRANSCRIPT_ENTRIES,
  sessionTitleFromPrompt,
  settleAssistantText,
  settleToolResult,
  targetLabel,
  toolResultSummary,
  type Entry,
  type ToolCallFacts,
} from "../src/features/agent/transcript.js";

Object.defineProperty(globalThis, "window", { value: {}, configurable: true });
afterEach(() => {
  removeHost();
  useWorkspaceStore.setState(useWorkspaceStore.getInitialState(), true);
});

test("server selection opens its workspace without resetting the current server's tab", () => {
  const workspace = useWorkspaceStore.getState();
  workspace.selectServer("srv_first");
  workspace.setServerPage("activity");
  workspace.selectServer("srv_first");
  assert.equal(useWorkspaceStore.getState().serverPage, "activity");
  workspace.setPrimary("settings");
  workspace.selectServer("srv_second");
  assert.equal(useWorkspaceStore.getState().primary, "servers");
  assert.equal(useWorkspaceStore.getState().serverPage, "overview");
});

test("opening the operations workbench from a selected server keeps that server available as the goal target", () => {
  const workspace = useWorkspaceStore.getState();
  workspace.selectServer("srv_goal_target");
  workspace.setPrimary("agents");

  assert.equal(useWorkspaceStore.getState().primary, "agents");
  assert.equal(useWorkspaceStore.getState().selectedServerId, "srv_goal_target");
});

test("explicit global scope detaches a selected task and suppresses the sole-server fallback", () => {
  const workspace = useWorkspaceStore.getState();
  workspace.selectServer("srv_goal_target");
  workspace.selectTask("task_goal_target");
  assert.equal(useWorkspaceStore.getState().agentScopeMode, "auto");

  useWorkspaceStore.getState().selectGlobalScope();

  const global = useWorkspaceStore.getState();
  assert.equal(global.selectedServerId, null);
  assert.equal(global.selectedTaskId, null);
  assert.equal(global.agentScopeMode, "global");
  assert.equal(agentScope("show a synthetic UI sample", [], null, "srv_goal_target", true), null);
  assert.equal(agentScope("show a synthetic UI sample", [], null, "srv_goal_target"), "srv_goal_target");

  global.selectServer("srv_goal_target");
  assert.equal(useWorkspaceStore.getState().agentScopeMode, "auto");
});

test("the operations workbench replaces the standalone board and activity pages and keeps the target and draft", () => {
  assert.deepEqual(PRIMARY_NAV, ["agents", "settings"]);
  assert.equal(useWorkspaceStore.getInitialState().primary, "agents");
  const workspace = useWorkspaceStore.getState();
  workspace.selectServer("srv_role_target");
  workspace.setServerPage("activity");
  workspace.setAgentDraft("尚未发送的排查内容");
  workspace.selectProvider("prv_existing", "ops-model");
  workspace.setPrimary("agents");
  workspace.syncServerSelection(["srv_role_target"]);
  const state = useWorkspaceStore.getState();
  assert.equal(state.primary, "agents");
  assert.equal(state.selectedServerId, "srv_role_target");
  assert.equal(state.serverPage, "activity");
  assert.equal(state.agentDraft, "尚未发送的排查内容");
  assert.equal(state.selectedProviderId, "prv_existing");
  assert.equal(state.selectedModel, "ops-model");
});

test("every desktop command sends the shared flat contract to the host", async () => {
  const calls: unknown[] = [];
  const server = {
    id: "srv_test",
    name: "Test",
    connection: { host: "example.test", port: 22, username: "deploy" },
    capabilities: {},
    status: "disconnected",
    metadata: { environment: "staging" },
    createdAt: "2026-01-01T00:00:00Z",
    updatedAt: "2026-01-01T00:00:00Z",
  };
  installHost({
    invoke: async (command, args) => {
      calls.push({ command, args });
      if (command === "server_add" || command === "server_update") return { server };
      if (command === "server_connect") return { status: "connected" };
      return {};
    },
  });
  const input = {
    name: "Test", host: "example.test", port: 22, username: "deploy",
    environment: "staging" as const,
    authentication: { method: "password" as const, password: "test-only" },
  };
  await callDesktop(IPC_COMMANDS.serverAdd, input);
  await callDesktop(IPC_COMMANDS.serverUpdate, { ...input, serverId: "srv_test" });
  await callDesktop(IPC_COMMANDS.serverConnect, { serverId: "srv_test" });
  assert.deepEqual(calls, [
    { command: "server_add", args: input },
    { command: "server_update", args: { ...input, serverId: "srv_test" } },
    { command: "server_connect", args: { serverId: "srv_test" } },
  ]);
});

test("native string errors become visible Error messages", async () => {
  installHost({ invoke: () => Promise.reject("SSH authentication failed") });
  await assert.rejects(callDesktop(IPC_COMMANDS.serverConnect, { serverId: "srv_test" }), {
    name: "Error", message: "SSH authentication failed",
  });
});

/**
 * The other half of tolerating an unknown field: tolerating it silently would be worse
 * than throwing. `provider_list` is one of the commands the C++ host forwards verbatim
 * from the Python sidecar, so a field the sidecar adds must not break the call — but the
 * UI still has to say that the contract and the sidecar disagree.
 */
test("a sidecar response with an unknown field parses, and the addition is reported", async (context) => {
  const warn = context.mock.method(console, "warn", () => {});
  const provider = {
    id: "prv_sidecar", kind: "openai-compatible", label: "Sidecar",
    baseUrl: "https://api.example.test/v1", model: "example-model",
    enabled: true, createdAt: "2026-01-01T00:00:00Z", updatedAt: "2026-01-01T00:00:00Z",
  };
  installHost({
    invoke: async () => ({
      providers: [
        { ...provider, sidecarAddedField: { nested: true } },
        { ...provider, id: "prv_known" },
      ],
    }),
  });

  const response = await callDesktop(IPC_COMMANDS.providerList, {});
  assert.equal(response.providers.length, 2, "a tolerated field must not drop the entry that carries it");
  assert.equal(response.providers[0]?.id, "prv_sidecar", "known fields stay readable next to the addition");
  assert.equal(warn.mock.calls.length, 1, "the drift must be reported exactly once");
  const [, reported] = warn.mock.calls[0]?.arguments ?? [];
  assert.match(String(reported), /sidecarAddedField/);
});

test("a host-composed response with an unknown field still fails loudly", async () => {
  // The tolerance is scoped to the sidecar-forwarded rows. `agent_status` is built by the
  // host itself, so an unknown field there is a disagreement inside this repository and
  // must keep throwing rather than joining the tolerant path.
  installHost({
    invoke: async () => ({
      running: true, pid: 1, protocolVersion: "1.0", agentVersion: "1.0.0", toolCount: 1,
      entry: "python-agent/yukinal-agent.exe", startedAt: "2026-01-01T00:00:00Z", lastExit: null,
      hostAddedField: true,
    }),
  });
  await assert.rejects(callDesktop(IPC_COMMANDS.agentStatus, {}), { name: "ZodError" });
});

const formValues: ServerFormValues = {
  name: " staging ", host: "example.test", port: "2222", username: "deploy", environment: "staging",
  authMethod: "password", password: "secret", privateKeyPem: "", passphrase: "",
  certificatePath: "", privateKeyPath: "",
  hostCertificateEnabled: false, hostCertificateConfigured: false, hostCaPublicKey: "", hostPrincipals: "",
  hostRevocationListPath: "", hostRevocationListUrl: "", hostRevocationListSigners: "",
};

test("server form normalizes values and validates port and first-time credentials", () => {
  assert.deepEqual(buildServerInput(formValues), {
    name: "staging", host: "example.test", port: 2222, username: "deploy", environment: "staging",
    authentication: { method: "password", password: "secret" },
  });
  assert.deepEqual(buildServerInput({ ...formValues, password: "" }, "srv_existing"), {
    name: "staging", host: "example.test", port: 2222, username: "deploy", environment: "staging", serverId: "srv_existing",
  });
  assert.throws(() => buildServerInput({ ...formValues, port: "0" }), /端口/);
  assert.throws(() => buildServerInput({ ...formValues, password: "" }), /SSH 密码/);
});

test("server form preserves truecolor opt-out and explicit SFTP roots", () => {
  const input = buildServerInput({ ...formValues, truecolor: false, sftpAllowedRoots: ".\n/srv/app\n" });
  assert.equal(input.truecolor, false);
  assert.deepEqual(input.sftpAllowedRoots, [".", "/srv/app"]);
  assert.throws(() => buildServerInput({ ...formValues, sftpAllowedRoots: "/srv/../etc" }));
  assert.throws(() => buildServerInput({ ...formValues, host: "-oProxyCommand=evil" }));
});

test("server form validation uses the UTF-8 Chinese messages shown in the desktop form", () => {
  assert.throws(() => buildServerInput({ ...formValues, port: "0" }), {
    message: "端口必须是 1 到 65535 之间的整数。",
  });
  assert.throws(() => buildServerInput({ ...formValues, name: "" }), {
    message: "请填写名称、主机和用户名。",
  });
  assert.throws(() => buildServerInput({ ...formValues, password: "" }), {
    message: "请填写 SSH 密码。",
  });
  assert.throws(() => buildServerInput({ ...formValues, authMethod: "privateKey", password: "", privateKeyPem: "" }), {
    message: "请填写 SSH 私钥。",
  });
});

test("certificate authentication persists paths and keeps the key transient", () => {
  const input = buildServerInput({
    ...formValues,
    authMethod: "certificate",
    password: "",
    privateKeyPem: "-----BEGIN OPENSSH PRIVATE KEY-----\nkey\n",
    passphrase: "secret",
    certificatePath: " ~/.ssh/id_ed25519-cert.pub ",
    privateKeyPath: " ~/.ssh/id_ed25519 ",
  });
  assert.deepEqual(input.authentication, {
    method: "certificate",
    privateKeyPem: "-----BEGIN OPENSSH PRIVATE KEY-----\nkey",
    passphrase: "secret",
    certificatePath: "~/.ssh/id_ed25519-cert.pub",
    privateKeyPath: "~/.ssh/id_ed25519",
  });
  assert.throws(
    () => buildServerInput({
      ...formValues,
      authMethod: "certificate",
      privateKeyPem: "-----BEGIN OPENSSH PRIVATE KEY-----",
      certificatePath: "",
    }),
    /证书路径/,
  );
});

test("host certificate authority is explicit, bounded and clearable on edit", () => {
  const enabled = buildServerInput({
    ...formValues,
    hostCertificateEnabled: true,
    hostCaPublicKey: "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAITest host-ca",
    hostPrincipals: "*.example.test, api.internal\nedge.example.test",
    hostRevocationListPath: " /etc/ssh/revoked_hosts.krl ",
    hostRevocationListSigners:
      " ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIKrlOld old\nssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIKrlNew new ",
  });
  assert.deepEqual(enabled.hostCertificateAuthority, {
    caPublicKey: "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAITest host-ca",
    principals: ["*.example.test", "api.internal", "edge.example.test"],
    revocationListPath: "/etc/ssh/revoked_hosts.krl",
    revocationListSigners: [
      "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIKrlOld old",
      "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIKrlNew new",
    ],
  });

  const online = buildServerInput({
    ...formValues,
    hostCertificateEnabled: true,
    hostCaPublicKey: "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAITest host-ca",
    hostPrincipals: "*.example.test",
    hostRevocationListUrl: " https://ca.example.test/revoked.krl ",
  });
  assert.deepEqual(online.hostCertificateAuthority, {
    caPublicKey: "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAITest host-ca",
    principals: ["*.example.test"],
    revocationListUrl: "https://ca.example.test/revoked.krl",
  });
  assert.throws(
    () =>
      buildServerInput({
        ...formValues,
        hostCertificateEnabled: true,
        hostCaPublicKey: "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAITest host-ca",
        hostPrincipals: "*.example.test",
        hostRevocationListPath: "/etc/ssh/revoked_hosts.krl",
        hostRevocationListUrl: "https://ca.example.test/revoked.krl",
      }),
    /mutually exclusive/,
  );

  assert.throws(
    () => buildServerInput({ ...formValues, hostCertificateEnabled: true, hostCaPublicKey: "" }),
    /CA 公钥/,
  );
  assert.throws(
    () => buildServerInput({ ...formValues, hostCertificateEnabled: true, hostCaPublicKey: "key", hostPrincipals: "" }),
    /principal/,
  );
  assert.deepEqual(buildServerInput({ ...formValues, password: "", hostCertificateConfigured: true }, "srv_existing"), {
    name: "staging",
    host: "example.test",
    port: 2222,
    username: "deploy",
    environment: "staging",
    serverId: "srv_existing",
    clearHostCertificateAuthority: true,
  });
});

test("run lifecycle accepts one start and ignores duplicate or stale terminal events", () => {
  const lifecycle = new RunLifecycle();
  assert.equal(lifecycle.begin("run_a"), true);
  assert.equal(lifecycle.begin(), false);
  assert.equal(lifecycle.started("run_other"), false);
  assert.equal(lifecycle.started("run_a"), true);
  assert.equal(lifecycle.started("run_b"), false);
  assert.equal(lifecycle.isActive("run_b"), false);
  assert.equal(lifecycle.finish("run_b"), false);
  assert.equal(lifecycle.finish("run_a"), true);
  assert.equal(lifecycle.finish("run_a"), false);
});

test("every terminal start failure clears the pending admission in useAgentRun", async () => {
  // Hooks need a DOM to render, and this suite deliberately has none. The wiring is
  // therefore pinned at the source level: all three terminal paths (sidecar exit,
  // automatic restart, thrown start) must call the same reset, or a retry would reuse
  // a runId/messageId the new sidecar never admitted.
  //
  // The two sidecar-death paths live in the watchdog module; the thrown-start path stays
  // in the hook. Both files are read so a refactor cannot quietly drop one of them.
  const { readFile } = await import("node:fs/promises");
  const source = await readFile(new URL("../src/features/agent/useAgentRun.ts", import.meta.url), "utf8");
  const watchdog = await readFile(new URL("../src/features/agent/sidecar-watchdog.ts", import.meta.url), "utf8");
  const terminal = `${source}\n${watchdog}`;
  const calls = terminal.match(/resetAdmissionOnFailure\(pendingAdmission\)/g) ?? [];
  // Two call sites now cover three paths: the watchdog's shared helper serves both
  // sidecar-death signals, and start()'s catch handles the thrown case.
  assert.equal(calls.length, 2, "the shared sidecar helper and start()'s catch must both clear the admission");

  const sidecarExit = watchdog.slice(watchdog.indexOf("if (!running || sidecarRunning !== false) return;"));
  assert.ok(sidecarExit.slice(0, 500).includes("markInterrupted(options, SIDECAR_EXIT_NOTICE)"), "sidecar exit must drop the admission");
  const restart = watchdog.slice(watchdog.indexOf("if (next === null || next === seenRestart.current) return;"));
  assert.ok(restart.slice(0, 700).includes("markInterrupted(options, SIDECAR_RESTART_NOTICE)"), "an automatic restart must drop the admission");
  // Both notices must go through the one helper that resets the admission.
  assert.equal(watchdog.match(/markInterrupted\(options, SIDECAR_(EXIT|RESTART)_NOTICE\)/g)?.length, 2);
  assert.ok(
    watchdog.slice(watchdog.indexOf("function markInterrupted"), watchdog.indexOf("export function useSidecarWatchdog")).includes("resetAdmissionOnFailure(pendingAdmission)"),
    "the shared helper must be the only place that resets, so neither path can skip it",
  );

  const startBody = source.slice(source.indexOf("const start = useCallback"));
  const startCatch = startBody.slice(startBody.indexOf("} catch (error) {"));
  assert.ok(startCatch.slice(0, 500).includes("resetAdmissionOnFailure(pendingAdmission)"), "a thrown start must drop the admission");

  // The retry path reads this ref; keeping it non-null is exactly the bug.
  assert.ok(source.includes("const reusable ="), "the retry must still reuse only a live admission");
});

test("a failed admission is dropped so the retry cannot reuse a dead run", () => {
  const admission: PendingAdmission = {
    runId: "run_dead",
    messageId: "msg_dead",
    sessionId: "ses_1",
    prompt: "restart nginx",
    parts: [{ type: "text", text: "restart nginx" }],
    taskId: null,
    routingKey: "{}",
  };
  const ref = { current: admission as PendingAdmission | null };
  // Retryable failure (resume rejected): the admission is kept on purpose, so this
  // helper is only expected to be called by the terminal paths. Pin the contract.
  assert.equal(ref.current?.runId, "run_dead");
  resetAdmissionOnFailure(ref);
  assert.equal(ref.current, null, "a retry after this failure must mint a fresh runId/messageId");

  // Sidecar exit / restart / thrown start all go through the same reset, and it must be
  // safe to call twice.
  resetAdmissionOnFailure(ref);
  assert.equal(ref.current, null);
});

test("transcript caps history without dropping the newest entries", () => {
  const full: Entry[] = Array.from({ length: MAX_TRANSCRIPT_ENTRIES }, (_value, index) => ({ kind: "user", text: `u${index}` }));
  const next = appendEntries(full, [{ kind: "assistant", text: "latest" }]);
  assert.equal(next.length, MAX_TRANSCRIPT_ENTRIES);
  assertEntryContent(next.at(-1), { kind: "assistant", text: "latest" });
  assert.deepEqual(next[0], { kind: "user", text: "u1" });
});

test("reasoning deltas accumulate separately from the answer", () => {
  const first = appendReasoningDelta([{ kind: "user", text: "hi" }], "think");
  const second = appendReasoningDelta(first, " more");
  assertEntryContent(second, [
    { kind: "user", text: "hi" },
    { kind: "reasoning", text: "think more" },
  ]);
  assert.equal(appendReasoningDelta(second, ""), second);
});

test("streaming deltas accumulate into the trailing assistant line", () => {
  const first = appendAssistantDelta([{ kind: "user", text: "hi" }], "你");
  const second = appendAssistantDelta(first, "好");
  assertEntryContent(second, [{ kind: "user", text: "hi" }, { kind: "assistant", text: "你好" }]);

  // An empty delta must not open a spurious empty assistant row.
  assert.equal(appendAssistantDelta(second, ""), second);
});

test("streaming keeps settled rows immutable and enforces the history limit", () => {
  for (const [kind, append] of [["assistant", appendAssistantDelta], ["reasoning", appendReasoningDelta]] as const) {
    const full: Entry[] = Array.from({ length: MAX_TRANSCRIPT_ENTRIES + 2 }, () => ({ kind: "user", text: "history" }));
    full.push({ kind, text: "first" });
    const next = append(full, " second");
    assert.equal(next.length, MAX_TRANSCRIPT_ENTRIES);
    assert.equal(next[0], full[full.length - MAX_TRANSCRIPT_ENTRIES]);
    assert.equal(full.length, MAX_TRANSCRIPT_ENTRIES + 3);
    assertEntryContent(next.at(-1), { kind, text: "first second" });
    assert.deepEqual(full.at(-1), { kind, text: "first" });
  }
});

test("a delta arriving after a tool card opens a fresh assistant line", () => {
  const entries: Entry[] = [
    { kind: "assistant", text: "先看一下" },
    { kind: "tool", callId: "c1", toolName: "docker.ps", target: "local", riskLevel: "read", decision: "auto" },
  ];
  assertEntryContent(appendAssistantDelta(entries, "继续"), [
    ...entries,
    { kind: "assistant", text: "继续" },
  ]);
});

import {
  AGENT_COMMANDS,
  commandAvailable,
  commandHelpText,
  findActiveTrigger,
  matchCommands,
  matchMentions,
  replaceTrigger,
  resolveMentionedServer,
  resolveSubmission,
  unavailableReason,
  type CommandContext,
  type MentionCandidate,
} from "../src/features/agent/composer-triggers.js";

const idleDesktop: CommandContext = { running: false, archived: false, desktop: true };
const runningDesktop: CommandContext = { running: true, archived: false, desktop: true };

test("a trigger is only live while the caret sits inside an unterminated token", () => {
  assert.deepEqual(findActiveTrigger("/ne", 3), { kind: "command", start: 0, end: 3, query: "ne" });
  assert.deepEqual(findActiveTrigger("看看 @pro", 7), { kind: "mention", start: 3, end: 7, query: "pro" });
  // A space closes the token: the suggestion list must not linger.
  assert.equal(findActiveTrigger("/new ", 5), null);
  assert.equal(findActiveTrigger("@prod 后面", 8), null);
  // A command acts on the whole line, so it cannot appear mid-sentence.
  assert.equal(findActiveTrigger("然后 /new", 7), null);
  // An email-ish "@" glued to a word is not a mention.
  assert.equal(findActiveTrigger("a@b", 3), null);
  assert.equal(findActiveTrigger("plain text", 10), null);
});

test("accepting a suggestion replaces only the trigger and leaves the rest alone", () => {
  const trigger = findActiveTrigger("看看 @pro 的磁盘", 7);
  assert.ok(trigger);
  const result = replaceTrigger("看看 @pro 的磁盘", trigger, "@prod-1");
  assert.deepEqual(result, { text: "看看 @prod-1 的磁盘", caret: 10 });
});

test("accepting a suggestion adds a trailing space only when one is missing", () => {
  const open = findActiveTrigger("/ne", 3);
  assert.ok(open);
  // Nothing follows: insert a space so the user can keep typing, caret at the end.
  assert.deepEqual(replaceTrigger("/ne", open, "/new"), { text: "/new ", caret: 5 });

  // A space already follows: do not double it, and land the caret right after
  // the inserted command (index 4), before the existing space.
  const closed = findActiveTrigger("/ne", 3);
  assert.ok(closed);
  assert.deepEqual(replaceTrigger("/ne 再说", closed, "/new"), { text: "/new 再说", caret: 4 });
});

test("command availability is driven by declared requirements, not by guessing", () => {
  const find = (name: string) => AGENT_COMMANDS.find((c) => c.name === name)!;
  assert.equal(commandAvailable(find("stop"), runningDesktop), true);
  assert.equal(commandAvailable(find("stop"), idleDesktop), false);
  assert.equal(unavailableReason(find("stop"), idleDesktop), "当前没有运行");

  assert.equal(commandAvailable(find("new"), runningDesktop), false);
  assert.equal(unavailableReason(find("new"), runningDesktop), "运行中不可用");
  assert.equal(commandAvailable(find("new"), { ...idleDesktop, desktop: false }), true);
  assert.equal(unavailableReason(find("new"), { running: false, archived: true, desktop: true }), "对话已归档");

  assert.equal(unavailableReason(find("history"), { running: false, archived: false, desktop: false }), "仅桌面应用可用");
  assert.equal(unavailableReason(find("help"), runningDesktop), null);
});

test("unavailable commands stay listed with a reason instead of vanishing", () => {
  const matches = matchCommands("", idleDesktop);
  assert.equal(matches.length, AGENT_COMMANDS.length);
  const stop = matches.find((m) => m.spec.name === "stop");
  assert.equal(stop?.reason, "当前没有运行");
  assert.equal(matches.find((m) => m.spec.name === "new")?.reason, null);
});

test("the help text is generated from the command table so it cannot drift", () => {
  const text = commandHelpText(idleDesktop);
  for (const spec of AGENT_COMMANDS) assert.match(text, new RegExp(`/${spec.name} —`));
  assert.match(text, /\/stop — .*（当前没有运行）/);
});

test("submitting a known command never becomes a prompt", () => {
  assert.deepEqual(resolveSubmission("/new"), { kind: "command", spec: AGENT_COMMANDS[0], args: "" });
  const stopped = resolveSubmission("  /stop  ");
  assert.equal(stopped.kind, "command");

  // An unknown slash word is reported, never silently sent as a question —
  // a typo must not turn into a real remote operation.
  assert.deepEqual(resolveSubmission("/deploy now"), { kind: "unknown", name: "deploy" });

  assert.deepEqual(resolveSubmission("重启 nginx"), { kind: "prompt", text: "重启 nginx" });
  // A bare slash is not a command either.
  assert.deepEqual(resolveSubmission("/"), { kind: "unknown", name: "" });
  const goal = resolveSubmission("/goal 排查 502 并验证恢复");
  assert.equal(goal.kind, "command");
  if (goal.kind === "command") {
    assert.equal(goal.spec.name, "goal");
    assert.equal(goal.args, "排查 502 并验证恢复");
  }
});

const servers: MentionCandidate[] = [
  { id: "srv_prod", label: "prod-1" },
  { id: "srv_stage", label: "staging" },
  { id: "srv_stageprod", label: "staging-prod" },
];

test("mentions rank prefix matches above substring matches", () => {
  assert.deepEqual(matchMentions(servers, "prod").map((c) => c.label), ["prod-1", "staging-prod"]);
  assert.deepEqual(matchMentions(servers, "stag").map((c) => c.label), ["staging", "staging-prod"]);
  // An empty query lists everything, so typing @ is a usable entry point.
  assert.equal(matchMentions(servers, "").length, 3);
  assert.deepEqual(matchMentions(servers, "zzz"), []);
  assert.equal(matchMentions(servers, "", 2).length, 2);
});

test("a mention resolves only on a whole-label boundary", () => {
  // `@prod-1` must not be matched as `@prod`, and short names must not
  // swallow longer ones that contain them.
  assert.equal(resolveMentionedServer("@prod-1 看看", servers)?.id, "srv_prod");
  assert.equal(resolveMentionedServer("@staging-prod 看看", servers)?.id, "srv_stageprod");
  assert.equal(resolveMentionedServer("@staging 看看", servers)?.id, "srv_stage");
  // Unknown names and partial tokens resolve to nothing rather than a wrong server.
  assert.equal(resolveMentionedServer("@prod 看看", servers), null);
  assert.equal(resolveMentionedServer("没有提及", servers), null);
  // The earliest mention wins when several are present.
  assert.equal(resolveMentionedServer("@staging 然后 @prod-1", servers)?.id, "srv_stage");
});

test("anything starting with a slash is never resolved as a plain prompt", () => {
  // The invariant that keeps a typo from becoming a real remote operation:
  // slash-prefixed input always resolves to a command or an explicit unknown,
  // so the caller can never fall through to "send it to the model anyway".
  const inputs = ["/", "/x", "/new", "/NEW", "/stop now", "/deploy prod", "/ help", "/unknown-command"];
  for (const input of inputs) {
    assert.notEqual(resolveSubmission(input).kind, "prompt", `"${input}" must not become a prompt`);
  }
  // Case is folded, and leading whitespace is trimmed.
  assert.equal(resolveSubmission("/NEW").kind, "command");
  assert.equal(resolveSubmission("  /stop  ").kind, "command");
  // A slash that is not at the start of the trimmed input is ordinary text.
  assert.deepEqual(resolveSubmission("看看 /var/log"), { kind: "prompt", text: "看看 /var/log" });
});

import {
  APPROVAL_ORDER,
  RUN_MODE_ORDER,
  RUN_MODE_SPECS,
  approvalOptionSpec,
  runModeSpec,
} from "../src/features/agent/run-mode.js";

// --- run modes and approval options -----------------------------------------


test("every run mode and approval option has reachable display copy", () => {
  // A mode with no spec would render an undefined label — the Record type
  // forces exhaustiveness, and this keeps the order arrays in step with it.
  for (const mode of AGENT_RUN_MODES) {
    const spec = runModeSpec(mode);
    assert.equal(spec.mode, mode);
    assert.ok(spec.label.length > 0, `${mode} needs a label`);
    assert.ok(spec.summary.length > 0, `${mode} needs a summary`);
    assert.ok(RUN_MODE_ORDER.includes(mode), `${mode} is missing from the menu order`);
  }
  assert.equal(RUN_MODE_ORDER.length, AGENT_RUN_MODES.length);

  for (const mode of AGENT_PERMISSION_MODES) {
    const spec = approvalOptionSpec(mode);
    assert.equal(spec.value, mode);
    assert.ok(spec.label.length > 0);
    assert.ok(APPROVAL_ORDER.includes(mode));
  }
  assert.equal(APPROVAL_ORDER.length, AGENT_PERMISSION_MODES.length);
});

test("the UI marks exactly the modes the backend enforces as read-only", () => {
  // The badge is a promise about enforcement. It must be true of the same
  // modes the permission engine actually denies, not a hand-kept list.
  for (const mode of AGENT_RUN_MODES) {
    assert.equal(
      runModeSpec(mode).readOnly,
      isReadOnlyRunMode(mode),
      `${mode}: UI badge disagrees with the enforced rule`,
    );
  }
  assert.equal(RUN_MODE_SPECS.goal.readOnly, false);
  assert.equal(RUN_MODE_SPECS.plan.readOnly, true);
  assert.equal(RUN_MODE_SPECS.readonly.readOnly, true);
});

test("the two mode axes stay independent", () => {
  // "plan mode + auto approve" is a legitimate combination: the run mode
  // bounds scope, the approval mode decides who signs off. Neither setting
  // may silently reinterpret the other.
  assert.equal(approvalOptionSpec("auto").value, "auto");
  assert.equal(approvalOptionSpec("ask").value, "ask");
  assert.notEqual(runModeSpec("plan").mode, "goal");
  assert.equal(AGENT_RUN_MODES.includes("ask" as never), false);
  assert.equal(AGENT_PERMISSION_MODES.includes("plan" as never), false);
});


function assertEntryContent(actual: unknown, expected: unknown): void {
  const content = (value: unknown): unknown => {
    if (Array.isArray(value)) return value.map(content);
    if (value && typeof value === "object" && "kind" in value) {
      const { entryId: _entryId, ...rest } = value as Record<string, unknown>;
      return rest;
    }
    return value;
  };
  assert.deepEqual(content(actual), expected);
}

const dockerCall: ToolCallFacts = {  callId: "call_1", toolName: "docker.ps", target: "local · 本地环境", riskLevel: "read", decision: "auto",
};

test("a tool call opens a pending card and its result fills in the same card", () => {
  const pending = appendToolCall([{ kind: "user", text: "看看容器" }], dockerCall);
  assertEntryContent(pending.at(-1), { kind: "tool", ...dockerCall });

  const settled = settleToolResult(pending, dockerCall, { status: "success", durationMs: 120, summary: "3 个容器" });
  // One row, not two: the call and its result stay a single card.
  assert.equal(settled.length, pending.length);
  assertEntryContent(settled.at(-1), {
    kind: "tool", ...dockerCall, result: { status: "success", durationMs: 120, summary: "3 个容器" },
  });
});

test("tool results pair by callId, not by position", () => {
  const a = { ...dockerCall, callId: "call_a", toolName: "docker.ps" };
  const b = { ...dockerCall, callId: "call_b", toolName: "filesystem.read" };
  // Two calls are in flight; the FIRST one's result arrives first.
  let entries = appendToolCall(appendToolCall([], a), b);
  entries = settleToolResult(entries, a, { status: "success", durationMs: 10, summary: "A" });
  assertEntryContent(entries[0], { kind: "tool", ...a, result: { status: "success", durationMs: 10, summary: "A" } });
  // B must still be pending — a positional match would have wrongly settled it.
  assert.equal((entries[1] as Extract<Entry, { kind: "tool" }>).result, undefined);
});

test("a result without its call is never dropped", () => {
  const settled = settleToolResult([], dockerCall, { status: "failed", durationMs: 30, summary: "daemon 未运行" });
  assertEntryContent(settled, [
    { kind: "tool", ...dockerCall, result: { status: "failed", durationMs: 30, summary: "daemon 未运行" } },
  ]);
});

test("final assistant text extends the stream or preserves a divergent streamed prefix", () => {
  const streamed: Entry[] = [{ kind: "user", text: "hi" }, { kind: "assistant", text: "部分" }];
  assertEntryContent(settleAssistantText(streamed, "部分回答"), [
    { kind: "user", text: "hi" },
    { kind: "assistant", text: "部分回答" },
  ]);
  assertEntryContent(settleAssistantText(streamed, "完全不同的最终文本"), [
    { kind: "user", text: "hi" },
    { kind: "assistant", text: "部分" },
    { kind: "assistant", text: "完全不同的最终文本" },
  ]);

  // With no trailing assistant line, the final text is appended once.
  assertEntryContent(settleAssistantText([{ kind: "user", text: "hi" }], "完整回答"), [
    { kind: "user", text: "hi" },
    { kind: "assistant", text: "完整回答" },
  ]);
});

test("restoring a stored conversation keeps only the user and assistant turns", () => {
  const entries = entriesFromMessages([
    { id: "m1", sessionId: "s1", role: "user", content: "部署一下", createdAt: "2026-01-01T00:00:00Z" },
    { id: "m2", sessionId: "s1", role: "assistant", content: "好的", createdAt: "2026-01-01T00:00:01Z" },
    { id: "m3", sessionId: "s1", role: "tool", content: "{\"hidden\":true}", traceId: "tr_1", createdAt: "2026-01-01T00:00:02Z" },
    { id: "m4", sessionId: "s1", role: "system", content: "internal", createdAt: "2026-01-01T00:00:03Z" },
  ]);
  assertEntryContent(entries, [
    { kind: "user", text: "部署一下" },
    { kind: "assistant", text: "好的" },
  ]);
});

test("stored attachment prompt parts survive transcript restoration", () => {
  const image = {
    type: "image" as const,
    mediaType: "image/png" as const,
    data: "aGVsbG8=",
    name: "screen.png",
  };
  const file = {
    type: "file" as const,
    mediaType: "text/plain" as const,
    data: "PORT=8080\n",
    name: "app.env",
  };
  const document = {
    type: "document" as const,
    mediaType: "application/pdf" as const,
    data: "JVBERi0xLjcK",
    name: "guide.pdf",
  };
  const entries = entriesFromMessages([
    {
      id: "m1",
      sessionId: "s1",
      role: "user",
      content: "",
      parts: [image, file, document],
      createdAt: "2026-01-01T00:00:00Z",
    },
  ]);
  assertEntryContent(entries, [
    { kind: "user", text: "", attachments: [image, file, document] },
  ]);
});

test("PDF attachments are sniffed, normalized and bounded", async () => {
  const pdf = await readDocumentAttachment(
    new File([new TextEncoder().encode("%PDF-1.7\n")], " Guide.PDF ", {
      type: "application/octet-stream",
    }),
    [],
  );
  assert.deepEqual(pdf, {
    type: "document",
    mediaType: "application/pdf",
    data: "JVBERi0xLjcK",
    name: "Guide.PDF",
  });
  assert.deepEqual(promptPartsWithAttachments("", [pdf]), [pdf]);

  await assert.rejects(
    readDocumentAttachment(
      new File([new TextEncoder().encode("not a pdf")], "fake.pdf", {
        type: "application/pdf",
      }),
      [],
    ),
    /有效的 PDF/,
  );
  await assert.rejects(
    readDocumentAttachment(
      new File([new Uint8Array(8 * 1024 * 1024 + 1)], "large.pdf", {
        type: "application/pdf",
      }),
      [],
    ),
    /MiB/,
  );
});

test("image attachments are sniffed, bounded and converted to provider-neutral parts", async () => {
  const png = new Uint8Array([
    0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a,
    0x00, 0x00, 0x00, 0x00,
  ]);
  const image = await readImageAttachment(
    new File([png], "screen.png", { type: "application/octet-stream" }),
    [],
  );
  assert.equal(image.mediaType, "image/png");
  assert.equal(image.name, "screen.png");
  assert.equal(image.data, "iVBORw0KGgoAAAAA");
  assert.deepEqual(promptPartsWithAttachments(" inspect this ", [image]), [
    { type: "text", text: "inspect this" },
    image,
  ]);

  await assert.rejects(
    readImageAttachment(new File([new Uint8Array([1, 2, 3])], "fake.png", { type: "image/png" }), []),
    /文件内容/,
  );
});

test("audio attachments are sniffed by magic bytes and bounded", async () => {
  const wav = new Uint8Array([
    0x52, 0x49, 0x46, 0x46, 0x00, 0x00, 0x00, 0x00, 0x57, 0x41, 0x56, 0x45, 0x00,
  ]);
  const audio = await readAudioAttachment(
    new File([wav], " Note.wav ", { type: "application/octet-stream" }),
    [],
  );
  assert.deepEqual(audio, {
    type: "audio",
    mediaType: "audio/wav",
    data: "UklGRgAAAABXQVZFAA==",
    name: "Note.wav",
  });
  assert.deepEqual(promptPartsWithAttachments("", [audio]), [audio]);
  // 预览用的就是同一份内联字节，没有第二条取数据的路。
  assert.equal(
    audioAttachmentUrl(audio),
    "data:audio/wav;base64,UklGRgAAAABXQVZFAA==",
  );

  // 四种格式各按自己的魔数识别；文件扩展名和浏览器给的 MIME 都不参与判断。
  const byMagic: Array<[number[], string]> = [
    [[0x49, 0x44, 0x33, 0x03, 0x00], "audio/mpeg"],
    [[0xff, 0xfb, 0x90, 0x00], "audio/mpeg"],
    [[0x4f, 0x67, 0x67, 0x53, 0x00], "audio/ogg"],
    [[0x66, 0x4c, 0x61, 0x43, 0x00], "audio/flac"],
  ];
  for (const [bytes, mediaType] of byMagic) {
    const detected = await readAudioAttachment(
      new File([new Uint8Array(bytes)], "clip.bin", { type: "application/octet-stream" }),
      [],
    );
    assert.equal(detected.mediaType, mediaType, `bytes ${bytes.join(",")}`);
  }

  await assert.rejects(
    readAudioAttachment(
      new File([new Uint8Array([1, 2, 3, 4])], "fake.wav", { type: "audio/wav" }),
      [],
    ),
    /文件内容/,
    "an extension and a MIME type are not evidence",
  );
  await assert.rejects(
    readAudioAttachment(
      new File([new Uint8Array(8 * 1024 * 1024 + 1)], "large.wav", { type: "audio/wav" }),
      [],
    ),
    /MiB/,
  );
  await assert.rejects(
    readAudioAttachment(
      new File([wav], "third.wav", { type: "audio/wav" }),
      [audio, audio, audio, audio],
    ),
    /最多/,
  );
  // 总预算与图片、PDF 共用：一份贴着单图上限的图片再加一段 7.5 MiB 的音频就超了
  // （两者各自都还在自己的上限之内，所以拒绝的理由只能是那个共享预算）。
  const biggestImage = {
    type: "image" as const,
    mediaType: "image/png" as const,
    data: "A".repeat(6_990_508),
  };
  const bulkyClip = {
    type: "audio" as const,
    mediaType: "audio/ogg" as const,
    data: "A".repeat(10_485_760),
  };
  await assert.rejects(
    readAudioAttachment(new File([wav], "note.wav", { type: "audio/wav" }), [
      biggestImage,
      bulkyClip,
    ]),
    /总大小/,
  );

  // 附件入口必须真的收音频：那个「其他文件」选择框的 accept 串里要有音频，
  // 否则 addFiles 能处理它、而用户根本选不到它。
  assert.ok(
    FILE_ATTACHMENT_ACCEPT.includes(AUDIO_ATTACHMENT_ACCEPT),
    "the file picker must offer audio, not only sniff it on drop",
  );
});

test("text files are decoded as bounded UTF-8 attachments", async () => {
  const textFile = await readTextFileAttachment(
    new File(["# Notes\nhello"], "notes.md", { type: "text/markdown" }),
    [],
  );
  assert.deepEqual(textFile, {
    type: "file",
    mediaType: "text/plain",
    data: "# Notes\nhello",
    name: "notes.md",
  });
  assert.deepEqual(promptPartsWithAttachments("", [textFile]), [textFile]);

  await assert.rejects(
    readTextFileAttachment(
      new File([new Uint8Array([0xff, 0xfe])], "binary.txt", { type: "text/plain" }),
      [],
    ),
    /UTF-8/,
  );
  await assert.rejects(
    readTextFileAttachment(
      new File([new Uint8Array([0x61, 0x00, 0x62])], "binary.txt", {
        type: "text/plain",
      }),
      [],
    ),
    /控制字符/,
  );
  await assert.rejects(
    readTextFileAttachment(
      new File([new Uint8Array(512 * 1024 + 1)], "large.txt", { type: "text/plain" }),
      [],
    ),
    /KiB/,
  );
});

test("session titles come from the prompt with leading markdown headings removed", () => {
  assert.equal(sessionTitleFromPrompt("# 紧急排查\n重启 staging 的 nginx"), "重启 staging 的 nginx");
  assert.equal(sessionTitleFromPrompt("   多个    空格   "), "多个 空格");
  assert.equal(sessionTitleFromPrompt("   "), "未命名任务");
  assert.equal(sessionTitleFromPrompt("x".repeat(80)).length, 48);
});

test("file bodies never reach the transcript, and other tool output preserves the bounded server summary", () => {
  assert.equal(
    toolResultSummary("filesystem.read", "SECRET=1"),
    "文件内容已返回给 Agent（正文不在动态中保存）",
  );
  assert.equal(toolResultSummary("docker.ps", "a".repeat(400)).length, 400);
});

test("tool targets prefer the server id and fall back to the host scope", () => {
  assert.equal(targetLabel({ host: "local", environment: "local" }), "local · 本地环境");
  assert.equal(targetLabel({ host: "remote", serverId: "srv_a", environment: "production" }), "srv_a · 生产环境");
});

// ---------------------------------------------------------------------------
// server form: ssh-agent and encrypted private keys
// (appended; the cases above are untouched)

test("the ssh-agent option sends a bare agent method and no secret at all", () => {
  const agent: ServerFormValues = { ...formValues, authMethod: "agent", password: "", privateKeyPem: "" };
  assert.deepEqual(buildServerInput(agent), {
    name: "staging", host: "example.test", port: 2222, username: "deploy", environment: "staging",
    authentication: { method: "agent" },
  });
  // 编辑时同样**必须**送出 authentication：省略它等于「保留现有凭据」，
  // 用户选了 agent 却还在用旧密码连服务器。
  assert.deepEqual(buildServerInput(agent, "srv_existing"), {
    name: "staging", host: "example.test", port: 2222, username: "deploy", environment: "staging",
    serverId: "srv_existing", authentication: { method: "agent" },
  });
  // agent 没有 secret 可填，所以「没输入 secret 就报错」这条首次添加的校验不适用。
  assert.doesNotThrow(() => buildServerInput(agent));
});

test("a passphrase rides along with the private key, and a blank one is omitted", () => {
  const encrypted: ServerFormValues = {
    ...formValues, authMethod: "privateKey", password: "",
    privateKeyPem: "-----BEGIN OPENSSH PRIVATE KEY-----", passphrase: "hunter2",
  };
  assert.deepEqual(buildServerInput(encrypted), {
    name: "staging", host: "example.test", port: 2222, username: "deploy", environment: "staging",
    authentication: {
      method: "privateKey",
      privateKeyPem: "-----BEGIN OPENSSH PRIVATE KEY-----",
      passphrase: "hunter2",
    },
  });

  // 空 / 纯空白口令 = 「没有口令」：字段必须**省略**，而不是送一个 "" —— 契约里
  // passphrase 是 min(1) 的可选字段，空串会被 schema 直接拒掉。
  for (const blank of ["", "   ", "\n"]) {
    const plaintext = buildServerInput({ ...encrypted, passphrase: blank });
    assert.deepEqual(plaintext.authentication, {
      method: "privateKey",
      privateKeyPem: "-----BEGIN OPENSSH PRIVATE KEY-----",
    });
  }

  // 口令里的空格是口令的一部分：只在判断「是否填写」时忽略，材料原样送出。
  assert.deepEqual(buildServerInput({ ...encrypted, passphrase: " p w " }).authentication, {
    method: "privateKey",
    privateKeyPem: "-----BEGIN OPENSSH PRIVATE KEY-----",
    passphrase: " p w ",
  });

  // 编辑时口令跟着新的私钥一起替换。
  assert.deepEqual(buildServerInput(encrypted, "srv_existing").authentication, {
    method: "privateKey",
    privateKeyPem: "-----BEGIN OPENSSH PRIVATE KEY-----",
    passphrase: "hunter2",
  });
});

test("an edit that types no secret still omits authentication, with or without a passphrase", () => {
  const untouched: ServerFormValues = {
    ...formValues, password: "", privateKeyPem: "", passphrase: "",
  };
  assert.deepEqual(buildServerInput(untouched, "srv_existing"), {
    name: "staging", host: "example.test", port: 2222, username: "deploy", environment: "staging",
    serverId: "srv_existing",
  });
  // 只填了口令、没填私钥：没有新凭据可存，仍然是「保留现有认证」。
  assert.deepEqual(
    buildServerInput({ ...untouched, authMethod: "privateKey", passphrase: "hunter2" }, "srv_existing"),
    {
      name: "staging", host: "example.test", port: 2222, username: "deploy", environment: "staging",
      serverId: "srv_existing",
    },
  );
});
