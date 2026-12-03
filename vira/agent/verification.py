"""Task verification contracts and evidence.

Verification is a completion concern, not a tool concern. Tools such as
`shell.run` or `vira.verify` provide evidence; this module decides whether a
Build-style task may finish.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

VERIFICATION_MODES = {"none", "on_write", "always"}
_WORKSPACE_MUTATIONS = {"workspace.write_file", "workspace.edit_file",
                        "workspace.make_directory"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class VerificationEvidence:
    kind: str                       # command | manual
    tool: str
    ok: bool
    summary: str = ""
    command: List[str] = field(default_factory=list)
    project: Optional[str] = None
    cwd: Optional[str] = None
    exit_code: Optional[int] = None
    tool_call_id: Optional[str] = None
    captured_at: str = field(default_factory=_now)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "kind": self.kind,
            "tool": self.tool,
            "ok": self.ok,
            "summary": self.summary,
            "command": list(self.command),
            "project": self.project,
            "cwd": self.cwd,
            "exit_code": self.exit_code,
            "tool_call_id": self.tool_call_id,
            "captured_at": self.captured_at,
        }


@dataclass
class VerificationResult:
    required: bool
    complete: bool
    mutated: bool
    evidence: List[Dict[str, Any]] = field(default_factory=list)
    reason: str = ""
    command_attempts: int = 0
    last_command_ok: Optional[bool] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "required": self.required,
            "complete": self.complete,
            "mutated": self.mutated,
            "evidence": list(self.evidence),
            "reason": self.reason,
            "command_attempts": self.command_attempts,
            "last_command_ok": self.last_command_ok,
        }


def normalize_mode(mode: Optional[str]) -> str:
    value = str(mode or "none").strip().lower()
    return value if value in VERIFICATION_MODES else "none"


def is_mutation(tool_name: str, action: Optional[str],
                params: Dict[str, Any], spec: Optional[Dict[str, Any]] = None
                ) -> bool:
    """Return whether this call changed project/work products."""
    if tool_name == "vira.verify":
        return False
    if tool_name in _WORKSPACE_MUTATIONS:
        return True
    capabilities = set((spec or {}).get("capabilities") or ())
    if "filesystem.write" in capabilities:
        return True
    if "process.execute" in capabilities:
        return True
    return False


def evidence_for(tool_name: str, params: Dict[str, Any],
                 structured: Optional[Dict[str, Any]], ok: bool,
                 tool_call_id: Optional[str] = None
                 ) -> Optional[Dict[str, Any]]:
    """Extract verification evidence from a successful tool result."""
    if not ok or not isinstance(structured, dict):
        return None
    data = structured.get("data")
    payload = data.get("payload") if isinstance(data, dict) else None
    if not isinstance(payload, dict):
        payload = data if isinstance(data, dict) else {}

    if tool_name == "vira.verify":
        if payload.get("passed") is True:
            return VerificationEvidence(
                kind="manual", tool=tool_name, ok=True,
                summary=str(payload.get("summary") or "manual verification"),
                tool_call_id=tool_call_id,
            ).to_dict()
        return None

    if tool_name == "shell.run":
        exit_code = payload.get("exit_code")
        command = [str(item) for item in (payload.get("command") or [])]
        if exit_code is None and not command:
            return None
        return VerificationEvidence(
            kind="command", tool=tool_name, ok=exit_code in (None, 0),
            summary="shell command",
            command=command,
            project=payload.get("environment"),
            cwd=payload.get("workdir"),
            exit_code=exit_code,
            tool_call_id=tool_call_id,
        ).to_dict()

    return None


def evaluate(mode: Optional[str], steps: List[Any]) -> VerificationResult:
    normalized = normalize_mode(mode)
    last_mutation = max(
        (index for index, step in enumerate(steps)
         if getattr(step, "mutates", False)),
        default=-1,
    )
    mutated = last_mutation >= 0
    records = [
        dict(getattr(step, "verification"))
        for index, step in enumerate(steps)
        if index >= last_mutation
        and getattr(step, "verification", None)
    ]
    successful = [record for record in records if record.get("ok")]
    commands = [record for record in records
                if record.get("kind") == "command"]
    manual = [record for record in records
              if record.get("kind") == "manual" and record.get("ok")]
    last_command_ok = bool(commands[-1].get("ok")) if commands else None
    required = normalized == "always" or (
        normalized == "on_write" and mutated)
    if commands:
        complete = (not required) or bool(last_command_ok)
    else:
        complete = (not required) or bool(manual)
    reason = ""
    if required and not complete:
        if commands and not last_command_ok:
            reason = ("The latest command verification failed. Run a successful "
                      "command; manual verification cannot override it.")
        else:
            reason = ("Changes were made but no successful verification evidence "
                      "was recorded.")
    return VerificationResult(
        required=required, complete=complete, mutated=mutated,
        evidence=successful, reason=reason,
        command_attempts=len(commands), last_command_ok=last_command_ok,
    )
