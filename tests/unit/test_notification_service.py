from datetime import datetime

import pytest

from src.monitoring.models import EventSeverity
from src.monitoring.notification_service import (
    LocalNotificationProvider,
    Notification,
    NotificationService,
)


class RecordingProvider:
    """Capture notifications for service tests."""

    def __init__(self):
        self.notifications = []

    def send(self, notification):
        self.notifications.append(notification)
        return {
            "notification_id": notification.notification_id,
            "provider": "test",
            "status": "ACCEPTED",
            "delivered": False,
        }


def test_local_provider_queues_notification_without_delivery():
    service = NotificationService()

    result = service.notify_incident(
        {
            "incident_id": "INC-001",
            "dataset_name": "customers",
            "rule_id": "CU004",
            "severity": "CRITICAL",
            "message": "Invalid branch reference.",
        }
    )

    assert result["provider"] == "local"
    assert result["status"] == "QUEUED"
    assert result["accepted"] is True
    assert result["delivered"] is False


def test_critical_incident_creates_critical_alert():
    provider = RecordingProvider()
    service = NotificationService(provider=provider)

    service.notify_incident(
        {
            "incident_id": "INC-002",
            "dataset_name": "accounts",
            "rule_id": "AC005",
            "severity": "CRITICAL",
            "message": "Negative account balance.",
        }
    )

    notification = provider.notifications[0]

    assert notification.notification_type == "CRITICAL_INCIDENT"
    assert notification.severity == EventSeverity.CRITICAL
    assert notification.metadata["incident_id"] == "INC-002"


def test_noncritical_incident_creates_standard_notification():
    provider = RecordingProvider()
    service = NotificationService(provider=provider)

    service.notify_incident(
        {
            "incident_id": "INC-003",
            "dataset_name": "payments",
            "rule_id": "PA005",
            "severity": "HIGH",
            "message": "Invalid payment status.",
        }
    )

    notification = provider.notifications[0]

    assert notification.notification_type == "INCIDENT_DETECTED"
    assert notification.severity == EventSeverity.ERROR


def test_incident_notification_rejects_missing_required_fields():
    service = NotificationService()

    with pytest.raises(ValueError, match="incident_id"):
        service.notify_incident(
            {
                "dataset_name": "customers",
                "rule_id": "CU004",
                "severity": "HIGH",
                "message": "Invalid reference.",
            }
        )


def test_incident_notification_rejects_invalid_severity():
    service = NotificationService()

    with pytest.raises(ValueError, match="Unsupported"):
        service.notify_incident(
            {
                "incident_id": "INC-004",
                "dataset_name": "customers",
                "rule_id": "CU004",
                "severity": "UNKNOWN",
                "message": "Invalid reference.",
            }
        )


def test_repair_approval_notification_uses_risk_level():
    provider = RecordingProvider()
    service = NotificationService(provider=provider)

    service.notify_repair_approval_required(
        {
            "repair_id": "REP-001",
            "incident_id": "INC-001",
            "title": "Correct invalid branch references",
            "risk_level": "CRITICAL",
        }
    )

    notification = provider.notifications[0]

    assert notification.notification_type == "REPAIR_APPROVAL_REQUIRED"
    assert notification.severity == EventSeverity.CRITICAL
    assert notification.metadata["repair_id"] == "REP-001"
    assert notification.metadata["risk_level"] == "CRITICAL"


def test_repair_applied_notification_records_actor():
    provider = RecordingProvider()
    service = NotificationService(provider=provider)

    service.notify_repair_applied(
        {"repair_id": "REP-002"},
        actor="reviewer@example.com",
    )

    notification = provider.notifications[0]

    assert notification.notification_type == "REPAIR_APPLIED"
    assert notification.metadata["actor"] == "reviewer@example.com"
    assert notification.severity == EventSeverity.INFO


def test_repair_rollback_notification_is_error_severity():
    provider = RecordingProvider()
    service = NotificationService(provider=provider)

    service.notify_repair_rolled_back(
        {"repair_id": "REP-003"},
        actor="operator@example.com",
        reason="Post-repair tests failed.",
    )

    notification = provider.notifications[0]

    assert notification.notification_type == "REPAIR_ROLLED_BACK"
    assert notification.severity == EventSeverity.ERROR
    assert notification.metadata["reason"] == "Post-repair tests failed."


def test_workflow_completed_notification():
    provider = RecordingProvider()
    service = NotificationService(provider=provider)

    service.notify_workflow_completed(
        {
            "workflow_id": "WF-001",
            "batch_id": "batch_001",
        }
    )

    notification = provider.notifications[0]

    assert notification.notification_type == "WORKFLOW_COMPLETED"
    assert notification.severity == EventSeverity.INFO
    assert notification.metadata["workflow_id"] == "WF-001"


def test_workflow_failed_notification_is_critical():
    provider = RecordingProvider()
    service = NotificationService(provider=provider)

    service.notify_workflow_failed(
        {
            "workflow_id": "WF-002",
            "batch_id": "batch_002",
            "error": "Silver transformation failed.",
        }
    )

    notification = provider.notifications[0]

    assert notification.notification_type == "WORKFLOW_FAILED"
    assert notification.severity == EventSeverity.CRITICAL
    assert "Silver transformation failed" in notification.message


def test_custom_recipient_is_used():
    provider = RecordingProvider()
    service = NotificationService(provider=provider)

    service.notify_workflow_failed(
        {"workflow_id": "WF-003"},
        recipient="risk-team@example.com",
    )

    assert provider.notifications[0].recipient == "risk-team@example.com"


def test_default_recipient_is_used():
    provider = RecordingProvider()
    service = NotificationService(
        provider=provider,
        default_recipient="banking-operations",
    )

    service.notify_workflow_completed({"workflow_id": "WF-004"})

    assert provider.notifications[0].recipient == "banking-operations"


def test_service_accepts_object_with_to_dict():
    provider = RecordingProvider()
    service = NotificationService(provider=provider)

    class Incident:
        def to_dict(self):
            return {
                "incident_id": "INC-005",
                "dataset_name": "transactions",
                "rule_id": "TR004",
                "severity": "HIGH",
                "message": "Invalid transaction amount.",
            }

    service.notify_incident(Incident())

    assert provider.notifications[0].metadata["incident_id"] == "INC-005"


def test_service_rejects_empty_default_recipient():
    with pytest.raises(ValueError, match="default_recipient"):
        NotificationService(default_recipient=" ")


def test_notification_rejects_empty_required_fields():
    with pytest.raises(ValueError, match="subject"):
        Notification(
            notification_type="INCIDENT",
            recipient="operations",
            subject=" ",
            message="An incident occurred.",
        )


def test_notification_rejects_invalid_severity():
    with pytest.raises(ValueError, match="EventSeverity"):
        Notification(
            notification_type="INCIDENT",
            recipient="operations",
            subject="Incident detected",
            message="An incident occurred.",
            severity="CRITICAL",
        )


def test_notification_rejects_naive_timestamp():
    with pytest.raises(ValueError, match="timezone-aware"):
        Notification(
            notification_type="INCIDENT",
            recipient="operations",
            subject="Incident detected",
            message="An incident occurred.",
            created_at=datetime(2026, 1, 1),
        )


def test_notification_ids_are_unique():
    first = Notification(
        notification_type="INCIDENT",
        recipient="operations",
        subject="First incident",
        message="First message.",
    )
    second = Notification(
        notification_type="INCIDENT",
        recipient="operations",
        subject="Second incident",
        message="Second message.",
    )

    assert first.notification_id != second.notification_id


def test_local_provider_rejects_invalid_notification():
    provider = LocalNotificationProvider()

    with pytest.raises(TypeError, match="Notification"):
        provider.send({"notification_type": "INVALID"})
