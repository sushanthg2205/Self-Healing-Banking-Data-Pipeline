"""Models for banking data quality rules and incidents."""

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4


class Severity(StrEnum):
    """Supported data quality incident severity levels."""

    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


@dataclass
class QualityRule:
    """Configuration for an individual data quality rule."""

    rule_id: str
    dataset_name: str
    column: str
    rule_type: str
    severity: Severity
    params: dict[str, Any] = field(default_factory=dict)
    description: str = ""


@dataclass
class QualityIncident:
    """Structured record describing a detected data quality problem."""

    dataset_name: str
    rule_id: str
    rule_type: str
    severity: Severity
    affected_rows: int
    total_rows: int
    message: str
    observed_values: list[Any] = field(default_factory=list)
    evidence: dict[str, Any] = field(default_factory=dict)
    incident_id: str = field(default_factory=lambda: f"INC-{uuid4().hex[:12].upper()}")
    detected_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    status: str = "OPEN"

    def to_dict(self) -> dict[str, Any]:
        """Convert an incident into a serialization-friendly dictionary."""
        result = asdict(self)
        result["severity"] = self.severity.value
        result["detected_at"] = self.detected_at.isoformat()
        return result
