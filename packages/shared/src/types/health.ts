/**
 * Health thresholds — the single vocabulary for "is this server ok?".
 *
 * Raw numbers become health classes exactly once per language. The Python agent keeps
 * its own copy of these values in `agent/src/yukinal_agent/system_snapshot.py`; keep
 * the two in step when the numbers change. The C++ host validates the *class* strings
 * it is handed, not the numbers.
 */

export const HEALTH_THRESHOLDS = {
  cpu: { warning: 70, critical: 90 },
  memory: { warning: 70, critical: 90 },
  disk: { warning: 75, critical: 90 },
} as const;

export type HealthClass = "healthy" | "warning" | "critical";

/** usagePercent → health class (the same arithmetic the Python agent uses). */
export function healthClass(
  usagePercent: number,
  thresholds: { warning: number; critical: number } = HEALTH_THRESHOLDS.cpu,
): HealthClass {
  if (usagePercent >= thresholds.critical) return "critical";
  if (usagePercent >= thresholds.warning) return "warning";
  return "healthy";
}