"""Structured pre-change snapshot and rollback plan builder for mutating operations.

In production Linux operations, proposing a mutation is incomplete without a
reversible rollback path and a post-change verification read. Every rollback
step generated here is advisory and still passes through normal host approval
gates — it never bypasses ToolRegistry or approval fingerprints.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class RollbackPlan:
    tool_name: str
    target_id: str | None
    pre_change_checks: tuple[str, ...]
    rollback_steps: tuple[str, ...]
    verify_after_change: tuple[str, ...]
    reversible: bool

    def as_dict(self) -> dict[str, Any]:
        return {
            "toolName": self.tool_name,
            "targetId": self.target_id,
            "preChangeChecks": list(self.pre_change_checks),
            "rollbackSteps": list(self.rollback_steps),
            "verifyAfterChange": list(self.verify_after_change),
            "reversible": self.reversible,
        }


def build_rollback_plan(
    tool_name: str,
    arguments: dict[str, Any],
    *,
    target_id: str | None = None,
) -> RollbackPlan:
    """Generate a structured, tool-aware snapshot & rollback plan for a proposed mutation."""
    if tool_name in {"filesystem.write", "file.write", "ssh.write_file"}:
        path = str(arguments.get("path") or "<target-path>")
        return RollbackPlan(
            tool_name=tool_name,
            target_id=target_id,
            pre_change_checks=(
                f"Read current contents and hash of `{path}` before writing.",
                "Verify parent directory permissions and available disk space.",
            ),
            rollback_steps=(
                f"Restore the pre-change snapshot of `{path}` using an approved write call.",
                "Validate dependent service configuration (e.g. `nginx -t`) after restore.",
            ),
            verify_after_change=(
                f"Read back `{path}` and confirm exact expected content.",
                "Run configuration syntax validation before reloading any service.",
            ),
            reversible=True,
        )

    if tool_name in {"service.restart", "service.reload", "systemd.restart", "systemd.reload"}:
        unit = str(arguments.get("service") or arguments.get("unit") or "<unit>")
        return RollbackPlan(
            tool_name=tool_name,
            target_id=target_id,
            pre_change_checks=(
                f"Record current `ActiveState`, `MainPID`, and recent journal entries for `{unit}`.",
                f"Validate configuration files owned by `{unit}` before restart.",
            ),
            rollback_steps=(
                f"If `{unit}` fails to stabilize, restore the previous config drop-in/file and re-run `daemon-reload` + restart.",
                f"Inspect `journalctl -u {unit}` for the first fatal error before any second restart.",
            ),
            verify_after_change=(
                f"Confirm `{unit}` is `active (running)` with no crash loop.",
                "Verify listening sockets and local health endpoint respond with 2xx.",
            ),
            reversible=True,
        )

    if tool_name.startswith("docker."):
        container = str(arguments.get("container") or arguments.get("name") or "<container>")
        return RollbackPlan(
            tool_name=tool_name,
            target_id=target_id,
            pre_change_checks=(
                f"Record image digest, restart count, and env/mount spec for `{container}`.",
            ),
            rollback_steps=(
                f"Recreate or restart `{container}` pinned to the previously recorded image digest.",
            ),
            verify_after_change=(
                f"Check `docker ps` health status and recent container logs for `{container}`.",
            ),
            reversible=True,
        )

    return RollbackPlan(
        tool_name=tool_name,
        target_id=target_id,
        pre_change_checks=(
            "Collect a read-only baseline snapshot of the affected service, file, or resource.",
        ),
        rollback_steps=(
            "Revert the applied change using the recorded baseline state and re-verify host health.",
        ),
        verify_after_change=(
            "Run an independent read-only check confirming the target reached the desired state.",
        ),
        reversible=False if tool_name == "server.exec" else True,
    )
