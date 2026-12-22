"""Integration tests for notification service and persistent history."""

import pytest

from src.monitoring.notification_service import (
    Notification,
    NotificationService,
)
from src.monitoring.notification_store import NotificationStore


class AcceptedProvider:
    """Simulate a provider that accepts notifications."""

    def send(self, notification: Notification) -> dict:
        return {
            "notification_id": notification.notification_id,
            "provider": "test",
            "status": "ACCEPTED",
            "delivered": False,
        }


class FailingProvider:
    """Simulate a provider submission failure."""

    def send(self, notification: Notification) -> dict:
        raise ConnectionError("Simulated provider connection failure.")


def create_service(tmp_path, provider=None):
    """Create a service with an isolated notification store."""
    store = NotificationStore(tmp_path / "notifications.jsonl")
    service = NotificationService(
        provider=provider,
        store=store,
    )
    return service, store


def create_incident():
    """Create a representative banking incident."""
    return {
        "incident_id": "INC-INT-001",
        "dataset_name": "customers",
        "rule_id": "CU004",
        "severity": "CRITICAL",
        "message": "Invalid branch reference.",
    }


def test_service_persists_local_provider_notification(tmp_path):
    """Default local provider submissions are stored."""
    service, store = create_service(tmp_path)

    result = service.notify_incident(create_incident())

    record = store.get_notification(result["notification_id"])

    assert record is not None
    assert record["delivery_status"] == "QUEUED"
    assert record["provider"] == "local"
    assert record["accepted"] is True
    assert record["delivered"] is False


def test_service_persists_custom_provider_response(tmp_path):
    """Custom provider submissions are stored with inferred acceptance."""
    service, store = create_service(
        tmp_path,
        provider=AcceptedProvider(),
    )

    result = service.notify_incident(create_incident())

    record = store.get_notification(result["notification_id"])

    assert result["status"] == "ACCEPTED"
    assert record is not None
    assert record["delivery_status"] == "ACCEPTED"
    assert record["accepted"] is True
    assert record["delivered"] is False


def test_service_preserves_original_provider_response(tmp_path):
    """Persistence does not modify the provider response returned to callers."""
    service, _ = create_service(
        tmp_path,
        provider=AcceptedProvider(),
    )

    result = service.notify_incident(create_incident())

    assert result == {
        "notification_id": result["notification_id"],
        "provider": "test",
        "status": "ACCEPTED",
        "delivered": False,
    }
    assert "accepted" not in result


def test_service_retrieves_notification_history(tmp_path):
    """The service exposes persisted notification history."""
    service, _ = create_service(tmp_path)

    service.notify_incident(create_incident())
    service.notify_workflow_completed(
        {
            "workflow_id": "WF-INT-001",
            "batch_id": "batch_int_001",
        }
    )

    history = service.get_notification_history()

    assert len(history) == 2


def test_service_history_supports_filters(tmp_path):
    """The service forwards history filters to the store."""
    service, _ = create_service(tmp_path)

    service.notify_incident(create_incident())
    service.notify_workflow_failed(
        {
            "workflow_id": "WF-INT-002",
            "batch_id": "batch_int_002",
            "error": "Transformation failed.",
        }
    )

    history = service.get_notification_history(
        severity="CRITICAL",
        notification_type="WORKFLOW_FAILED",
    )

    assert len(history) == 1
    assert history[0]["notification_type"] == "WORKFLOW_FAILED"


def test_service_retrieves_notification_by_id(tmp_path):
    """The service can retrieve one notification by its ID."""
    service, _ = create_service(tmp_path)

    result = service.notify_incident(create_incident())

    record = service.get_notification(result["notification_id"])

    assert record is not None
    assert record["notification_id"] == result["notification_id"]


def test_service_records_provider_failure_and_reraises(tmp_path):
    """Provider exceptions are persisted before being re-raised."""
    service, store = create_service(
        tmp_path,
        provider=FailingProvider(),
    )

    with pytest.raises(ConnectionError, match="Simulated provider connection failure"):
        service.notify_incident(create_incident())

    records = store.list_notifications(status="FAILED")

    assert len(records) == 1
    assert records[0]["provider"] == "FailingProvider"
    assert records[0]["accepted"] is False
    assert records[0]["delivered"] is False
    assert "Simulated provider connection failure" in records[0]["error"]


def test_history_requires_configured_store():
    """History retrieval fails clearly when storage is not configured."""
    service = NotificationService()

    with pytest.raises(RuntimeError, match="configured NotificationStore"):
        service.get_notification_history()


def test_service_rejects_invalid_store():
    """A service cannot be configured with an unrelated storage object."""
    with pytest.raises(TypeError, match="NotificationStore"):
        NotificationService(store=object())
