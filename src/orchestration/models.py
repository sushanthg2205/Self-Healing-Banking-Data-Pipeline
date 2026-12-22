"""Models for self-healing banking workflow execution."""

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4


class WorkflowStatus(StrEnum):
    """Lifecycle states for an incident recovery workflow."""

    PENDING = "PENDING"
    RUNNING = "RUNNING"
    WAITING_FOR_APPROVAL = "WAITING_FOR_APPROVAL"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


ALLOWED_TRANSITIONS = {
    WorkflowStatus.PENDING: {
        WorkflowStatus.RUNNING,
        WorkflowStatus.FAILED,
    },
    WorkflowStatus.RUNNING: {
        WorkflowStatus.WAITING_FOR_APPROVAL,
        WorkflowStatus.COMPLETED,
        WorkflowStatus.FAILED,
    },
    WorkflowStatus.WAITING_FOR_APPROVAL: {
        WorkflowStatus.RUNNING,
        WorkflowStatus.FAILED,
    },
    WorkflowStatus.COMPLETED: set(),
    WorkflowStatus.FAILED: set(),
}


@dataclass
class WorkflowRun:
    """Track one complete banking incident recovery workflow."""

    batch_id: str
    workflow_id: str = field(default_factory=lambda: f"WF-{uuid4().hex[:12].upper()}")
    status: WorkflowStatus = WorkflowStatus.PENDING
    current_stage: str = "INITIALIZED"
    incident_ids: list[str] = field(default_factory=list)
    investigation_report: str | None = None
    proposals_report: str | None = None
    repair_ids: list[str] = field(default_factory=list)
    stage_results: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    created_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    started_at: str | None = None
    completed_at: str | None = None
    updated_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    version: int = 0

    def transition(self, new_status: WorkflowStatus) -> None:
        """Move the workflow to a valid lifecycle state."""
        if not isinstance(new_status, WorkflowStatus):
            raise TypeError("new_status must be a WorkflowStatus.")

        allowed = ALLOWED_TRANSITIONS[self.status]

        if new_status not in allowed:
            raise ValueError(
                f"Invalid workflow transition: {self.status.value} -> {new_status.value}"
            )

        now = datetime.now(UTC).isoformat()

        if new_status == WorkflowStatus.RUNNING and self.started_at is None:
            self.started_at = now

        if new_status in {
            WorkflowStatus.COMPLETED,
            WorkflowStatus.FAILED,
        }:
            self.completed_at = now

        self.status = new_status
        self.updated_at = now

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-compatible workflow representation."""
        result = asdict(self)
        result["status"] = self.status.value
        return result
