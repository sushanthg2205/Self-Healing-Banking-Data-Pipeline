"""Reusable data models for operational monitoring and telemetry."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from math import isfinite
from typing import Any
from uuid import uuid4


class EventSeverity(StrEnum):
    """Severity levels for operational events."""

    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"


@dataclass
class MetricPoint:
    """Represent one timestamped operational metric measurement."""

    metric_name: str
    value: int | float
    unit: str = "count"
    dimensions: dict[str, str] = field(default_factory=dict)
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))
    metric_id: str = field(default_factory=lambda: f"MET-{uuid4().hex[:12].upper()}")

    def __post_init__(self) -> None:
        """Validate metric data."""
        if not isinstance(self.metric_name, str) or not self.metric_name.strip():
            raise ValueError("Metric name must not be empty.")

        if isinstance(self.value, bool) or not isinstance(self.value, (int, float)):
            raise ValueError("Metric value must be numeric.")

        if not isfinite(self.value):
            raise ValueError("Metric value must be finite.")

        if not isinstance(self.unit, str) or not self.unit.strip():
            raise ValueError("Metric unit must not be empty.")

        if not isinstance(self.dimensions, dict):
            raise ValueError("Metric dimensions must be a dictionary.")

        for key, value in self.dimensions.items():
            if (
                not isinstance(key, str)
                or not key.strip()
                or not isinstance(value, str)
                or not value.strip()
            ):
                raise ValueError("Metric dimension keys and values must be non-empty strings.")

        if not isinstance(self.timestamp, datetime):
            raise ValueError("Metric timestamp must be a datetime.")

        if self.timestamp.tzinfo is None or self.timestamp.utcoffset() is None:
            raise ValueError("Metric timestamp must be timezone-aware.")

        if not isinstance(self.metric_id, str) or not self.metric_id.strip():
            raise ValueError("Metric ID must not be empty.")

    def to_dict(self) -> dict[str, Any]:
        """Serialize the metric into a JSON-compatible dictionary."""
        return {
            "metric_id": self.metric_id,
            "metric_name": self.metric_name,
            "value": self.value,
            "unit": self.unit,
            "dimensions": dict(self.dimensions),
            "timestamp": self.timestamp.isoformat(),
        }


@dataclass
class OperationalEvent:
    """Represent a timestamped event from a pipeline or recovery component."""

    event_type: str
    component: str
    message: str
    severity: EventSeverity = EventSeverity.INFO
    workflow_id: str | None = None
    batch_id: str | None = None
    details: dict[str, Any] = field(default_factory=dict)
    occurred_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    event_id: str = field(default_factory=lambda: f"EVT-{uuid4().hex[:12].upper()}")

    def __post_init__(self) -> None:
        """Validate operational event data."""
        for field_name in ("event_type", "component", "message", "event_id"):
            value = getattr(self, field_name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field_name} must not be empty.")

        if not isinstance(self.severity, EventSeverity):
            raise ValueError("Severity must be an EventSeverity value.")

        for field_name in ("workflow_id", "batch_id"):
            value = getattr(self, field_name)
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise ValueError(f"{field_name} must be None or non-empty text.")

        if not isinstance(self.details, dict):
            raise ValueError("Event details must be a dictionary.")

        if not isinstance(self.occurred_at, datetime):
            raise ValueError("Event occurrence time must be a datetime.")

        if self.occurred_at.tzinfo is None or self.occurred_at.utcoffset() is None:
            raise ValueError("Event occurrence time must be timezone-aware.")

    def to_dict(self) -> dict[str, Any]:
        """Serialize the event into a JSON-compatible dictionary."""
        return {
            "event_id": self.event_id,
            "event_type": self.event_type,
            "component": self.component,
            "message": self.message,
            "severity": self.severity.value,
            "workflow_id": self.workflow_id,
            "batch_id": self.batch_id,
            "details": dict(self.details),
            "occurred_at": self.occurred_at.isoformat(),
        }
