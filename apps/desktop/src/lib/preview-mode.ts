import type { AgentContextUsage, AgentTokenUsage } from "@yukinal/shared";

/**
 * True only in Vite dev builds when `?fixture=1` is requested or no native
 * desktop host is injected. Guarded by `import.meta.env.DEV` so production
 * builds eliminate every fixture branch and mock payload.
 */
export function isPreviewFixture(): boolean {
  return import.meta.env.DEV
    && typeof window !== "undefined"
    && (new URLSearchParams(window.location.search).get("fixture") === "1" || !window.__YUKINAL_HOST__);
}

/** Opt-in sample diagnostics for exercising the real usage UI without a model run. */
export function previewAgentDiagnostics(): { tokenUsage: AgentTokenUsage; contextUsage: AgentContextUsage | null } | null {
  if (!isPreviewFixture()) return null;
  const mode = new URLSearchParams(window.location.search).get("diagnostics");
  if (mode !== "1" && mode !== "tokens") return null;
  return {
    tokenUsage: {
      inputTokens: 12480,
      outputTokens: 2360,
      reportedRequests: 3,
      unreportedRequests: 1,
      reasoningTokens: 1840,
      reasoningReportedRequests: 2,
      cacheReadTokens: 8192,
      cacheReportedRequests: 2,
    },
    contextUsage: mode === "tokens"
      ? null
      : { includedTurns: 18, totalTurns: 32, compactedTurns: 14, inputBytes: 48256, maxInputBytes: 131072 },
  };
}
