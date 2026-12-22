"""Structured models for banking incident investigations."""

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any


@dataclass
class Investigation:
    """Evidence-based investigation result for one data quality incident."""

    incident_id: str
    dataset_name: str
    rule_id: str
    severity: str
    root_cause: str
    explanation: str
    confidence: str
    business_impact: str
    technical_impact: str
    recommended_actions: list[str] = field(default_factory=list)
    evidence: dict[str, Any] = field(default_factory=dict)
    investigated_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    investigation_method: str = "deterministic"

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-compatible investigation dictionary."""
        return asdict(self)
