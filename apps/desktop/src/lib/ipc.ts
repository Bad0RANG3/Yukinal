/**
 * The only way the UI touches native capability (-R9-R10).
 *
 * Design constraints:
 * - `command` is keyed by the shared allow-list, so the UI cannot invent native surface.
 * - params/response types come from `IpcCommandMap`, the shared contract for the
 *   React-to-native boundary.
 * - When a command starts returning data that the UI branches on, a zod schema from
 *   `@yukinal/shared` is passed to `parse` — parse, never cast.
 * - Events go through `listenDesktop`, gated by `EVENT_SCHEMAS`, so a native
 *   payload is parsed before a component sees it for the same reason.
 */

import {
  EVENT_SCHEMAS,
  IPC_SCHEMAS,
  WindowShellContextSchema,
  WindowShellSurfaceSchema,
  unknownResponseKeys,
  type WindowShellContext,
  type WindowShellSurface,
  type IpcCommandMap,
  type IpcCommandName,
} from "@yukinal/shared";
// 只用它的类型层（`z.output`），所以是 `import type`：这行不会进入运行时产物。
import type { z } from "zod";

import { nativePreviewChatParams, usesNativePreviewChat } from "./preview-chat.js";
import { isPreviewFixture } from "./preview-mode.js";

type UnlistenFn = () => void;

type NativeDesktopHost = {
  windowShell?: {
    titlebarOverlay?: boolean;
    updateContext: (context: WindowShellContext) => Promise<void>;
    updateSurface?: (surface: WindowShellSurface) => Promise<{ maximized: boolean } | void>;
    openWorkpage?: (page: { kind: "terminal" | "files" | "logs" | "services"; serverId: string }) => Promise<unknown>;
  };
  workpageWindow?: { setPinned: (pinned: boolean) => Promise<{ pinned: boolean }>; hide: () => Promise<unknown> };
  invoke: (command: string, params: Record<string, unknown>) => Promise<unknown>;
  listen: (event: string, handler: (payload: unknown) => void) => Promise<UnlistenFn>;
  openUrl: (url: string) => Promise<unknown>;
};

declare global {
  interface Window {
    __YUKINAL_HOST__?: NativeDesktopHost;
  }
}

/** True only when the native C++ Yukinal desktop host is present. */
export function isNativeDesktopShell(): boolean {
  return typeof window !== "undefined" && window.__YUKINAL_HOST__ !== undefined;
}

/** A narrow native-shell presentation channel, separate from business tools. */
export async function updateNativeWindowContext(context: WindowShellContext): Promise<void> {
  const shell = window.__YUKINAL_HOST__?.windowShell;
  if (shell) await shell.updateContext(WindowShellContextSchema.parse(context));
}

export function supportsNativeCaptionSurface(): boolean {
  return typeof window.__YUKINAL_HOST__?.windowShell?.updateSurface === "function";
}

export function supportsNativeTitlebarControls(): boolean {
  return window.__YUKINAL_HOST__?.windowShell?.titlebarOverlay === true;
}

export async function openNativeWorkpage(page: { kind: "terminal" | "files" | "logs" | "services"; serverId: string }): Promise<void> {
  const open = window.__YUKINAL_HOST__?.windowShell?.openWorkpage;
  if (!open) throw new Error("独立窗口需要新版桌面应用");
  await open(page);
}

export async function pinNativeWorkpage(pinned: boolean): Promise<boolean> {
  const host = window.__YUKINAL_HOST__?.workpageWindow;
  if (!host) throw new Error("当前窗口不支持桌面置顶");
  return (await host.setPinned(pinned)).pinned;
}

export async function hideNativeWorkpage(): Promise<void> {
  await window.__YUKINAL_HOST__?.workpageWindow?.hide();
}

export async function updateNativeCaptionSurface(surface: WindowShellSurface): Promise<{ maximized: boolean } | undefined> {
  const presentation = await window.__YUKINAL_HOST__?.windowShell?.updateSurface?.(WindowShellSurfaceSchema.parse(surface));
  return presentation && typeof presentation.maximized === "boolean" ? { maximized: presentation.maximized } : undefined;
}

/**
 * Whether desktop-shaped data is usable.
 *
 * The development fixture is a local, schema-validated adapter used only for
 * visual audits. It is intentionally kept separate from `isNativeDesktopShell`
 * so code that needs an actual native API (for example opening an external URL)
 * cannot mistake preview data for a native host capability.
 */
export function isDesktopShell(): boolean {
  return isNativeDesktopShell() || isPreviewFixture();
}

export class IpcUnavailableError extends Error {
  constructor(command: string) {
    super(`请在 Yukinal 桌面应用中执行此操作（${command}）。`);
    this.name = "IpcUnavailableError";
  }
}

/**
 * Call a native command and validate its response.
 *
 * Validation is not the same question for every command, because the *author* of the
 * payload is not the same. A response the host composes itself must match the contract
 * exactly. A response the host forwards verbatim from the Python sidecar tolerates
 * unknown keys — the sidecar is separately versioned and an added field there must not
 * turn a successful call into an exception — but tolerance is paired with reporting:
 * `reportUnknownResponseKeys` names every field the contract does not know, so drift
 * stays visible instead of becoming silence.
 */
export async function callDesktop<C extends IpcCommandName>(
  command: C,
  params: IpcCommandMap[C]["params"],
): Promise<IpcCommandMap[C]["response"]> {
  const schema = IPC_SCHEMAS[command].response;
  return callDesktopParsed(command, params, (raw) => {
    const parsed = schema.parse(raw);
    reportUnknownResponseKeys(command, schema, raw);
    return parsed;
  });
}

const reportedUnknownResponseKeys = new Set<string>();

/**
 * Say which fields a response carried that this contract does not declare.
 *
 * The tolerant sidecar-forwarded gates deliberately keep such a field rather than
 * throwing, which is only defensible while the addition is still *observable*: without
 * this, a sidecar that renamed or added a field would look exactly like one that did
 * not, and the contract would drift with nothing to notice it. Reported once per
 * command — a hot `provider_list` must not flood the console — with the field names, so
 * the fix (extend the contract, or fix the sidecar) is a decision someone can make.
 */
function reportUnknownResponseKeys(command: string, schema: z.ZodType, raw: unknown): void {
  if (reportedUnknownResponseKeys.has(command)) return;
  const unknown = unknownResponseKeys(schema, raw);
  if (unknown.length === 0) return;
  reportedUnknownResponseKeys.add(command);
  console.warn(
    `[ipc] "${command}" response carried ${unknown.length} field(s) this contract does not declare:`,
    unknown.join(", "),
  );
}

/** Same as `callDesktop`, but validates/normalises the raw payload first. */
export async function callDesktopParsed<C extends IpcCommandName, T>(
  command: C,
  params: IpcCommandMap[C]["params"],
  parse: (raw: unknown) => T,
): Promise<T> {
  if (!isDesktopShell()) throw new IpcUnavailableError(command);
  const validatedParams = IPC_SCHEMAS[command].params.parse(params);
  const livePreviewChat = isPreviewFixture() && usesNativePreviewChat(command, isNativeDesktopShell());
  const nativeArgs = livePreviewChat ? nativePreviewChatParams(command, validatedParams as Record<string, unknown>) : { ...(validatedParams as Record<string, unknown>) };
  try {
    if (import.meta.env.DEV && isPreviewFixture() && !livePreviewChat) {
      const { previewResponse } = await import("./preview-fixtures.js");
      return parse(previewResponse(command, validatedParams));
    }
    if (!window.__YUKINAL_HOST__) throw new IpcUnavailableError(command);
    const raw = await window.__YUKINAL_HOST__.invoke(command, nativeArgs);
    return parse(raw);
  } catch (error) {
    throw error instanceof Error ? error : new Error(String(error));
  }
}

/** Event channels the UI may subscribe to, and the payload each one carries. */
export type DesktopEventName = keyof typeof EVENT_SCHEMAS;

/**
 * The payload type of one channel, resolved **per channel**.
 *
 * This used to be `ReturnType<(typeof EVENT_SCHEMAS)[E]["parse"]>`, and it used to
 * resolve to the union of every payload — `DesktopEventPayload<"agent.completed">` was
 * not the completed event. The cause was **not** this type: it was `EVENT_SCHEMAS`
 * mapping all eight `agent.*` channels to one union schema, because with every channel
 * pointing at the same schema there is nothing for the index to narrow *to*.
 * `ReturnType` and `z.output` both narrow correctly once the channels are per-member —
 * measured against a rebuild rather than assumed, since a stale `packages/shared/dist`
 * made an earlier attempt at this look like a `ReturnType` limitation.
 *
 * `z.output` is kept because it is the repo's existing idiom for exactly this job
 * (a generic schema → its output type): see `Assignable<S extends z.ZodType, …>` in
 * `schemas/consistency.ts`. It also states the intent directly instead of going through
 * whichever method happens to be called `parse`.
 */
export type DesktopEventPayload<E extends DesktopEventName> = z.output<(typeof EVENT_SCHEMAS)[E]>;

/** The subset of channels that carry an `AgentStreamEvent`. */
export type AgentEventName = Extract<DesktopEventName, `agent.${string}`>;

/**
 * Subscribe to a native event through the same gate as commands.
 *
 * Event names are keyed by `EVENT_SCHEMAS`, so the UI cannot subscribe to a
 * channel that is not in the shared contract, and the handler only ever receives
 * a payload that parsed. A payload that fails validation is dropped and reported
 * once per channel name, because an event cannot be re-asked and a hot channel
 * like `terminal.data` must not spam the console.
 */
export async function listenDesktop<E extends DesktopEventName>(
  name: E,
  handler: (payload: DesktopEventPayload<E>) => void,
): Promise<UnlistenFn> {
  // Browser preview cannot install native event listeners. Returning a no-op
  // subscription keeps components that always mount a listener (such as the
  // SSH authentication modal) from producing an unhandled browser rejection.
  if (!isNativeDesktopShell() || (isPreviewFixture() && !name.startsWith("agent."))) return () => {};
  const schema = EVENT_SCHEMAS[name];
  const deliver = (payload: unknown) => {
    const parsed = schema.safeParse(payload);
    if (!parsed.success) {
      warnDroppedEvent(name, parsed.error);
      return;
    }
    handler(parsed.data as DesktopEventPayload<E>);
  };
  if (window.__YUKINAL_HOST__) return window.__YUKINAL_HOST__.listen(name, deliver);
  return () => {};
}

const reportedDroppedEvents = new Set<string>();

function warnDroppedEvent(name: string, error: unknown): void {
  if (reportedDroppedEvents.has(name)) return;
  reportedDroppedEvents.add(name);
  console.warn(`[ipc] dropped a malformed "${name}" event payload`, error);
}

/**
 * A live native-event subscription.
 *
 * `stop()` is deliberately **synchronous**: every caller unsubscribes from a React
 * effect's cleanup or a teardown path, neither of which can await. `ready` exists
 * for the one caller that needs to know the subscription is actually established —
 * `useAgentRun` keeps its composer disabled until every agent channel is registered,
 * because sending a prompt into a not-yet-listening channel loses the answer.
 */
export type DesktopSubscription = {
  /** Resolves once the native side has accepted the channel; rejects if it did not. */
  ready: Promise<void>;
  /** Synchronous teardown. Safe to call before `ready` settles, and safe to call twice. */
  stop: () => void;
};

/**
 * Subscribe to a native event through the same gate as commands.
 *
 * This wraps the unlisten race that every call site had to solve by hand.
 * `listenDesktop` is async — the host hands back the unlisten function in a promise —
 * but teardown is synchronous, so the four existing call sites each wrote their own
 * version of:
 *
 *     let disposed = false;
 *     let unlisten;
 *     void listenDesktop(name, handler).then((stop) => {
 *       if (disposed) stop(); else unlisten = stop;
 *     });
 *     return () => { disposed = true; unlisten?.(); };
 *
 * The `disposed` flag is the whole point rather than bookkeeping. Without it, a
 * subscription that resolves *after* teardown has nobody left to call its unlisten,
 * so the native listener stays registered and keeps firing into a dead handler —
 * a leak visible only under fast navigation (open a terminal, switch server,
 * repeat), which is exactly the case review misses. `useAgentRun` and
 * `TerminalPane` each solved it with a flag, `ActivityFeed` with a flag plus an
 * `undefined` sentinel. Writing it once means it cannot be reintroduced by
 * reconstructing those four lines from memory.
 */
export function subscribeDesktop<E extends DesktopEventName>(
  name: E,
  handler: (payload: DesktopEventPayload<E>) => void,
): DesktopSubscription {
  let disposed = false;
  let unlisten: UnlistenFn | undefined;
  const ready = listenDesktop(name, handler).then((stop) => {
    // 订阅比清理晚到：当场退订，而不是存进一个再也不会被读到的变量。
    if (disposed) stop();
    else unlisten = stop;
  });
  return {
    ready,
    stop: () => {
      disposed = true;
      unlisten?.();
    },
  };
}
