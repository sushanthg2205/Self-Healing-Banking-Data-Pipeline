"""Structured models for controlled banking pipeline code repairs."""

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4


class RepairStatus(StrEnum):
    """Lifecycle states for a repair proposal."""

    DRAFT = "DRAFT"
    VALIDATED = "VALIDATED"
    REJECTED = "REJECTED"
    APPROVED = "APPROVED"
    APPLIED = "APPLIED"
    ROLLED_BACK = "ROLLED_BACK"


@dataclass
class RepairValidation:
    """Results from static analysis of proposed Python source code."""

    passed: bool
    checks: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    command_results: dict[str, Any] = field(default_factory=dict)
    validated_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())

    def to_dict(self) -> dict[str, Any]:
        """Convert validation results into a JSON-compatible dictionary."""
        return asdict(self)


@dataclass
class RepairVerification:
    """Results from automated tests executed after a repair is applied."""

    status: str
    command: list[str]
    test_paths: list[str]
    exit_code: int | None
    passed_count: int
    failed_count: int
    duration_seconds: float
    stdout: str = ""
    stderr: str = ""
    started_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    completed_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    timed_out: bool = False
    rollback_attempted: bool = False
    rollback_succeeded: bool = False
    rollback_error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Convert verification results into a JSON-compatible dictionary."""
        return asdict(self)


@dataclass
class RepairProposal:
    """A proposed repair linked to an investigated banking incident."""

    incident_id: str
    rule_id: str
    dataset_name: str
    repair_type: str
    title: str
    root_cause: str
    proposed_change: str
    target_files: list[str]
    risk_level: str
    rationale: str
    manual_review_steps: list[str] = field(default_factory=list)
    prohibited_actions: list[str] = field(default_factory=list)
    evidence: dict[str, Any] = field(default_factory=dict)
    code_patch: str | None = None
    validation: RepairValidation | None = None
    verification: RepairVerification | None = None
    repair_id: str = field(default_factory=lambda: f"REP-{uuid4().hex[:12].upper()}")
    status: RepairStatus = RepairStatus.DRAFT
    requires_approval: bool = True
    created_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    validated_target_file: str | None = None
    approved_by: str | None = None
    approval_reason: str | None = None
    approved_at: str | None = None
    original_sha256: str | None = None
    patch_sha256: str | None = None
    applied_by: str | None = None
    applied_at: str | None = None
    backup_file: str | None = None
    applied_sha256: str | None = None
    rolled_back_by: str | None = None
    rolled_back_at: str | None = None
    version: int = 0

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-compatible representation of the proposal."""
        result = asdict(self)
        result["status"] = self.status.value
        return result
