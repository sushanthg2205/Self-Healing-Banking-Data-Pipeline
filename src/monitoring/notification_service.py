"""Local-first notification service for banking operations."""

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol
from uuid import uuid4

from src.monitoring.models import EventSeverity
from src.monitoring.notification_store import NotificationStore


@dataclass
class Notification:
    """Represent an operational notification."""

    notification_type: str
    recipient: str
    subject: str
    message: str
    severity: EventSeverity = EventSeverity.INFO
    metadata: dict[str, Any] = field(default_factory=dict)
    notification_id: str = field(default_factory=lambda: f"NTF-{uuid4().hex[:12].upper()}")
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    def __post_init__(self) -> None:
        """Validate notification fields."""
        for name in ("notification_type", "recipient", "subject", "message"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string.")

        if not isinstance(self.severity, EventSeverity):
            raise ValueError("severity must be an EventSeverity value.")

        if not isinstance(self.metadata, dict):
            raise ValueError("metadata must be a dictionary.")

        if not isinstance(self.created_at, datetime):
            raise ValueError("created_at must be a datetime.")

        if self.created_at.tzinfo is None or self.created_at.utcoffset() is None:
            raise ValueError("created_at must be timezone-aware.")

        if not isinstance(self.notification_id, str) or not self.notification_id.strip():
            raise ValueError("notification_id must be a non-empty string.")

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-friendly notification representation."""
        record = asdict(self)
        record["severity"] = self.severity.value
        record["created_at"] = self.created_at.isoformat()
        return record


class NotificationProvider(Protocol):
    """Interface implemented by notification providers."""

    def send(self, notification: Notification) -> dict[str, Any]:
        """Submit a notification through the provider."""


class LocalNotificationProvider:
    """Simulate notification submission without sending external messages."""

    def send(self, notification: Notification) -> dict[str, Any]:
        """Return a local queue acknowledgement."""
        if not isinstance(notification, Notification):
            raise TypeError("notification must be a Notification instance.")

        return {
            "notification_id": notification.notification_id,
            "provider": "local",
            "status": "QUEUED",
            "accepted": True,
            "delivered": False,
            "message": "Notification recorded locally; no external message was sent.",
            "queued_at": datetime.now(UTC).isoformat(),
        }


class NotificationService:
    """Create, submit, and optionally persist operational notifications."""

    def __init__(
        self,
        provider: NotificationProvider | None = None,
        default_recipient: str = "operations-team",
        store: NotificationStore | None = None,
    ) -> None:
        if not isinstance(default_recipient, str) or not default_recipient.strip():
            raise ValueError("default_recipient must be a non-empty string.")

        if store is not None and not isinstance(store, NotificationStore):
            raise TypeError("store must be a NotificationStore instance or None.")

        self.provider = provider if provider is not None else LocalNotificationProvider()
        self.default_recipient = default_recipient
        self.store = store

    @staticmethod
    def _as_dict(value: Any, object_name: str) -> dict[str, Any]:
        """Normalize a dictionary or an object exposing to_dict()."""
        if isinstance(value, dict):
            return value

        serializer = getattr(value, "to_dict", None)
        if callable(serializer):
            result = serializer()
            if isinstance(result, dict):
                return result

        raise TypeError(f"{object_name} must be a dictionary or support to_dict().")

    @staticmethod
    def _required(record: dict[str, Any], field_name: str, object_name: str) -> Any:
        """Return a required non-empty field."""
        value = record.get(field_name)
        if value is None or (isinstance(value, str) and not value.strip()):
            raise ValueError(f"{object_name} requires '{field_name}'.")
        return value

    @staticmethod
    def _severity(value: Any, default: EventSeverity = EventSeverity.INFO) -> EventSeverity:
        """Map banking incident severity to operational event severity."""
        if value is None:
            return default

        if isinstance(value, EventSeverity):
            return value

        severity_mapping = {
            "CRITICAL": EventSeverity.CRITICAL,
            "HIGH": EventSeverity.ERROR,
            "MEDIUM": EventSeverity.WARNING,
            "LOW": EventSeverity.INFO,
            "ERROR": EventSeverity.ERROR,
            "WARNING": EventSeverity.WARNING,
            "INFO": EventSeverity.INFO,
        }

        normalized = str(value).strip().upper()

        if normalized not in severity_mapping:
            raise ValueError(f"Unsupported notification severity: {value}.")

        return severity_mapping[normalized]

    def _persist_submission(
        self,
        notification: Notification,
        provider_result: dict[str, Any],
    ) -> None:
        """Persist a provider response without changing the returned response."""
        if self.store is None:
            return

        status = provider_result.get("status")
        normalized_status = status.upper() if isinstance(status, str) else status

        stored_result = dict(provider_result)
        stored_result["provider"] = stored_result.get("provider") or type(self.provider).__name__

        if "accepted" not in stored_result:
            stored_result["accepted"] = normalized_status in {
                "ACCEPTED",
                "DELIVERED",
            }

        if "delivered" not in stored_result:
            stored_result["delivered"] = normalized_status == "DELIVERED"

        self.store.save_submission(notification, stored_result)

    def _persist_failure(
        self,
        notification: Notification,
        error: Exception,
    ) -> None:
        """Record a provider submission failure."""
        if self.store is None:
            return

        self.store.save_submission(
            notification,
            {
                "notification_id": notification.notification_id,
                "provider": type(self.provider).__name__,
                "status": "FAILED",
                "accepted": False,
                "delivered": False,
                "message": str(error),
                "error": str(error),
            },
        )

    def get_notification_history(
        self,
        status: str | None = None,
        severity: str | None = None,
        notification_type: str | None = None,
        recipient: str | None = None,
    ) -> list[dict[str, Any]]:
        """Retrieve persisted notification history."""
        if self.store is None:
            raise RuntimeError("Notification history requires a configured NotificationStore.")

        return self.store.list_notifications(
            status=status,
            severity=severity,
            notification_type=notification_type,
            recipient=recipient,
        )

    def get_notification(self, notification_id: str) -> dict[str, Any] | None:
        """Retrieve one persisted notification by ID."""
        if self.store is None:
            raise RuntimeError("Notification history requires a configured NotificationStore.")

        return self.store.get_notification(notification_id)

    def _submit(
        self,
        notification_type: str,
        subject: str,
        message: str,
        severity: EventSeverity,
        recipient: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Create a notification, submit it, and optionally persist its result."""
        notification = Notification(
            notification_type=notification_type,
            recipient=recipient if recipient is not None else self.default_recipient,
            subject=subject,
            message=message,
            severity=severity,
            metadata=metadata or {},
        )

        try:
            result = self.provider.send(notification)
        except Exception as error:
            self._persist_failure(notification, error)
            raise

        if not isinstance(result, dict):
            raise TypeError("Notification provider must return a dictionary.")

        self._persist_submission(notification, result)

        return result

    def notify_incident(
        self,
        incident: dict[str, Any] | Any,
        recipient: str | None = None,
    ) -> dict[str, Any]:
        """Notify operations about a detected incident."""
        record = self._as_dict(incident, "incident")
        incident_id = self._required(record, "incident_id", "incident")
        dataset = self._required(record, "dataset_name", "incident")
        rule_id = self._required(record, "rule_id", "incident")
        message = self._required(record, "message", "incident")
        severity = self._severity(record.get("severity"))

        notification_type = (
            "CRITICAL_INCIDENT" if severity == EventSeverity.CRITICAL else "INCIDENT_DETECTED"
        )

        return self._submit(
            notification_type=notification_type,
            subject=f"{severity.value}: Banking data incident {incident_id}",
            message=(
                f"Incident {incident_id} detected in dataset '{dataset}'. "
                f"Rule: {rule_id}. Details: {message}"
            ),
            severity=severity,
            recipient=recipient,
            metadata={
                "incident_id": incident_id,
                "dataset_name": dataset,
                "rule_id": rule_id,
            },
        )

    def notify_repair_approval_required(
        self,
        proposal: dict[str, Any] | Any,
        recipient: str | None = None,
    ) -> dict[str, Any]:
        """Notify an authorized reviewer that a repair needs approval."""
        record = self._as_dict(proposal, "proposal")
        repair_id = self._required(record, "repair_id", "proposal")
        incident_id = self._required(record, "incident_id", "proposal")
        title = record.get("title") or "Banking data repair"
        risk_level = str(record.get("risk_level", "UNKNOWN")).upper()

        severity = EventSeverity.CRITICAL if risk_level == "CRITICAL" else EventSeverity.WARNING

        return self._submit(
            notification_type="REPAIR_APPROVAL_REQUIRED",
            subject=f"Approval required: repair {repair_id}",
            message=(
                f"Repair {repair_id} for incident {incident_id} requires human "
                f"review. Proposal: {title}. Risk level: {risk_level}."
            ),
            severity=severity,
            recipient=recipient,
            metadata={
                "repair_id": repair_id,
                "incident_id": incident_id,
                "risk_level": risk_level,
            },
        )

    def notify_repair_applied(
        self,
        proposal: dict[str, Any] | Any,
        actor: str,
        recipient: str | None = None,
    ) -> dict[str, Any]:
        """Notify operations that an approved repair was applied."""
        record = self._as_dict(proposal, "proposal")
        repair_id = self._required(record, "repair_id", "proposal")
        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("actor must be a non-empty string.")

        return self._submit(
            notification_type="REPAIR_APPLIED",
            subject=f"Repair applied: {repair_id}",
            message=f"Repair {repair_id} was applied by {actor}.",
            severity=EventSeverity.INFO,
            recipient=recipient,
            metadata={"repair_id": repair_id, "actor": actor},
        )

    def notify_repair_rolled_back(
        self,
        proposal: dict[str, Any] | Any,
        actor: str,
        reason: str,
        recipient: str | None = None,
    ) -> dict[str, Any]:
        """Alert operations that a repair was rolled back."""
        record = self._as_dict(proposal, "proposal")
        repair_id = self._required(record, "repair_id", "proposal")

        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("actor must be a non-empty string.")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("reason must be a non-empty string.")

        return self._submit(
            notification_type="REPAIR_ROLLED_BACK",
            subject=f"Repair rollback: {repair_id}",
            message=f"Repair {repair_id} was rolled back by {actor}. Reason: {reason}",
            severity=EventSeverity.ERROR,
            recipient=recipient,
            metadata={
                "repair_id": repair_id,
                "actor": actor,
                "reason": reason,
            },
        )

    def notify_workflow_completed(
        self,
        workflow: dict[str, Any] | Any,
        recipient: str | None = None,
    ) -> dict[str, Any]:
        """Notify operations that a workflow completed."""
        record = self._as_dict(workflow, "workflow")
        workflow_id = self._required(record, "workflow_id", "workflow")
        batch_id = record.get("batch_id", "unknown")

        return self._submit(
            notification_type="WORKFLOW_COMPLETED",
            subject=f"Banking workflow completed: {workflow_id}",
            message=f"Workflow {workflow_id} for batch {batch_id} completed successfully.",
            severity=EventSeverity.INFO,
            recipient=recipient,
            metadata={"workflow_id": workflow_id, "batch_id": batch_id},
        )

    def notify_workflow_failed(
        self,
        workflow: dict[str, Any] | Any,
        recipient: str | None = None,
    ) -> dict[str, Any]:
        """Alert operations that a workflow failed."""
        record = self._as_dict(workflow, "workflow")
        workflow_id = self._required(record, "workflow_id", "workflow")
        batch_id = record.get("batch_id", "unknown")
        error = record.get("error") or "No error details provided."

        return self._submit(
            notification_type="WORKFLOW_FAILED",
            subject=f"ALERT: Banking workflow failed: {workflow_id}",
            message=(f"Workflow {workflow_id} for batch {batch_id} failed. Error: {error}"),
            severity=EventSeverity.CRITICAL,
            recipient=recipient,
            metadata={
                "workflow_id": workflow_id,
                "batch_id": batch_id,
                "error": error,
            },
        )
