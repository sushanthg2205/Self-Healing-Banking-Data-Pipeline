"""Tests for persistent notification history and delivery tracking."""

import json

import pytest

from src.monitoring.models import EventSeverity
from src.monitoring.notification_service import Notification
from src.monitoring.notification_store import NotificationStore


def create_notification(
    notification_id: str = "NTF-TEST000001",
    notification_type: str = "INCIDENT_DETECTED",
    recipient: str = "operations-team",
    severity: EventSeverity = EventSeverity.ERROR,
) -> Notification:
    """Create a notification for store tests."""
    return Notification(
        notification_id=notification_id,
        notification_type=notification_type,
        recipient=recipient,
        subject="Banking pipeline incident",
        message="A data quality incident was detected.",
        severity=severity,
        metadata={"incident_id": "INC-TEST001"},
    )


def create_provider_result(
    notification_id: str = "NTF-TEST000001",
    status: str = "QUEUED",
    accepted: bool = True,
    delivered: bool = False,
) -> dict:
    """Create a simulated provider response."""
    return {
        "notification_id": notification_id,
        "provider": "local",
        "status": status,
        "accepted": accepted,
        "delivered": delivered,
        "message": "Notification recorded locally.",
    }


def save_test_notification(
    store: NotificationStore,
    notification_id: str = "NTF-TEST000001",
    notification_type: str = "INCIDENT_DETECTED",
    recipient: str = "operations-team",
    severity: EventSeverity = EventSeverity.ERROR,
) -> dict:
    """Save a notification with a local provider response."""
    notification = create_notification(
        notification_id=notification_id,
        notification_type=notification_type,
        recipient=recipient,
        severity=severity,
    )
    return store.save_submission(
        notification,
        create_provider_result(notification_id),
    )


def test_save_submission_creates_jsonl_record(tmp_path):
    """A submitted notification is persisted with delivery metadata."""
    store = NotificationStore(tmp_path / "notifications.jsonl")

    record = save_test_notification(store)

    assert record["notification_id"] == "NTF-TEST000001"
    assert record["delivery_status"] == "QUEUED"
    assert record["accepted"] is True
    assert record["delivered"] is False
    assert record["provider"] == "local"
    assert record["delivery_attempts"] == 1
    assert len(record["status_history"]) == 1
    assert store.store_path.exists()


def test_save_submission_preserves_notification_metadata(tmp_path):
    """Notification details and metadata survive persistence."""
    store = NotificationStore(tmp_path / "notifications.jsonl")

    save_test_notification(store)

    record = store.get_notification("NTF-TEST000001")

    assert record is not None
    assert record["notification_type"] == "INCIDENT_DETECTED"
    assert record["recipient"] == "operations-team"
    assert record["severity"] == "ERROR"
    assert record["metadata"]["incident_id"] == "INC-TEST001"


def test_duplicate_notification_id_is_rejected(tmp_path):
    """A notification ID cannot be inserted twice."""
    store = NotificationStore(tmp_path / "notifications.jsonl")

    save_test_notification(store)

    with pytest.raises(ValueError, match="already exists"):
        save_test_notification(store)

    assert store.count() == 1


def test_store_survives_new_instance(tmp_path):
    """Persisted notifications can be read by another store instance."""
    path = tmp_path / "notifications.jsonl"

    first_store = NotificationStore(path)
    save_test_notification(first_store)

    second_store = NotificationStore(path)

    assert second_store.count() == 1
    assert second_store.get_notification("NTF-TEST000001")["delivery_status"] == "QUEUED"


def test_update_delivery_status_to_accepted(tmp_path):
    """A queued notification can transition to accepted."""
    store = NotificationStore(tmp_path / "notifications.jsonl")
    save_test_notification(store)

    record = store.update_delivery_status(
        "NTF-TEST000001",
        "ACCEPTED",
        details="Provider accepted the notification.",
    )

    assert record["delivery_status"] == "ACCEPTED"
    assert record["accepted"] is True
    assert record["delivered"] is False
    assert len(record["status_history"]) == 2


def test_update_delivery_status_to_delivered(tmp_path):
    """A notification can transition to delivered."""
    store = NotificationStore(tmp_path / "notifications.jsonl")
    save_test_notification(store)

    record = store.update_delivery_status(
        "NTF-TEST000001",
        "DELIVERED",
        delivered=True,
        details="Provider confirmed delivery.",
    )

    assert record["delivery_status"] == "DELIVERED"
    assert record["delivered"] is True


def test_accepted_notification_can_be_delivered(tmp_path):
    """An accepted notification can subsequently be delivered."""
    store = NotificationStore(tmp_path / "notifications.jsonl")
    save_test_notification(store)

    store.update_delivery_status("NTF-TEST000001", "ACCEPTED")

    record = store.update_delivery_status(
        "NTF-TEST000001",
        "DELIVERED",
        delivered=True,
    )

    assert record["delivery_status"] == "DELIVERED"
    assert record["delivered"] is True
    assert len(record["status_history"]) == 3


def test_update_delivery_status_to_failed_records_error(tmp_path):
    """A queued notification can fail and preserve its error."""
    store = NotificationStore(tmp_path / "notifications.jsonl")
    save_test_notification(store)

    record = store.update_delivery_status(
        "NTF-TEST000001",
        "FAILED",
        error="Provider connection failed.",
    )

    assert record["delivery_status"] == "FAILED"
    assert record["delivered"] is False
    assert record["error"] == "Provider connection failed."


def test_terminal_status_cannot_transition_again(tmp_path):
    """Delivered and failed notifications cannot transition further."""
    store = NotificationStore(tmp_path / "notifications.jsonl")
    save_test_notification(store)

    store.update_delivery_status(
        "NTF-TEST000001",
        "DELIVERED",
        delivered=True,
    )

    with pytest.raises(ValueError, match="Invalid notification transition"):
        store.update_delivery_status("NTF-TEST000001", "FAILED")


def test_update_rejects_unknown_notification(tmp_path):
    """Updating an unknown notification raises KeyError."""
    store = NotificationStore(tmp_path / "notifications.jsonl")

    with pytest.raises(KeyError, match="Unknown notification"):
        store.update_delivery_status("NTF-UNKNOWN", "DELIVERED")


def test_update_rejects_invalid_status_transition(tmp_path):
    """A queued notification cannot transition directly to an invalid state."""
    store = NotificationStore(tmp_path / "notifications.jsonl")
    save_test_notification(store)

    with pytest.raises(ValueError, match="Invalid notification transition"):
        store.update_delivery_status("NTF-TEST000001", "QUEUED")


def test_delivered_status_requires_delivery_confirmation(tmp_path):
    """A notification cannot be marked delivered with delivered=False."""
    store = NotificationStore(tmp_path / "notifications.jsonl")
    save_test_notification(store)

    with pytest.raises(ValueError, match="requires delivered=True"):
        store.update_delivery_status(
            "NTF-TEST000001",
            "DELIVERED",
            delivered=False,
        )


def test_provider_notification_id_must_match(tmp_path):
    """Provider responses must refer to the submitted notification."""
    store = NotificationStore(tmp_path / "notifications.jsonl")
    notification = create_notification()

    with pytest.raises(ValueError, match="does not match"):
        store.save_submission(
            notification,
            create_provider_result(notification_id="NTF-WRONG"),
        )


def test_provider_response_requires_valid_status(tmp_path):
    """Unsupported provider statuses are rejected."""
    store = NotificationStore(tmp_path / "notifications.jsonl")
    notification = create_notification()
    result = create_provider_result(status="UNKNOWN")

    with pytest.raises(ValueError, match="Unsupported delivery status"):
        store.save_submission(notification, result)


def test_provider_queued_response_cannot_claim_delivery(tmp_path):
    """A queued provider response must not claim actual delivery."""
    store = NotificationStore(tmp_path / "notifications.jsonl")
    notification = create_notification()
    result = create_provider_result(delivered=True)

    with pytest.raises(ValueError, match="QUEUED status"):
        store.save_submission(notification, result)


def test_list_notifications_filters_by_status(tmp_path):
    """Notifications can be filtered by delivery status."""
    store = NotificationStore(tmp_path / "notifications.jsonl")

    save_test_notification(store, "NTF-TEST000001")
    save_test_notification(store, "NTF-TEST000002")

    store.update_delivery_status("NTF-TEST000001", "FAILED", error="Test failure.")

    failed = store.list_notifications(status="FAILED")
    queued = store.list_notifications(status="QUEUED")

    assert len(failed) == 1
    assert failed[0]["notification_id"] == "NTF-TEST000001"
    assert len(queued) == 1
    assert queued[0]["notification_id"] == "NTF-TEST000002"


def test_list_notifications_filters_by_type_severity_and_recipient(tmp_path):
    """Notifications support combined metadata filters."""
    store = NotificationStore(tmp_path / "notifications.jsonl")

    save_test_notification(
        store,
        notification_id="NTF-TEST000001",
        notification_type="INCIDENT_DETECTED",
        recipient="operations-team",
        severity=EventSeverity.ERROR,
    )
    save_test_notification(
        store,
        notification_id="NTF-TEST000002",
        notification_type="WORKFLOW_FAILED",
        recipient="admin-team",
        severity=EventSeverity.CRITICAL,
    )

    results = store.list_notifications(
        severity="CRITICAL",
        notification_type="WORKFLOW_FAILED",
        recipient="admin-team",
    )

    assert len(results) == 1
    assert results[0]["notification_id"] == "NTF-TEST000002"


def test_count_supports_delivery_status_filter(tmp_path):
    """Notification counts can be filtered by status."""
    store = NotificationStore(tmp_path / "notifications.jsonl")

    save_test_notification(store, "NTF-TEST000001")
    save_test_notification(store, "NTF-TEST000002")

    store.update_delivery_status("NTF-TEST000001", "FAILED", error="Failure.")

    assert store.count() == 2
    assert store.count(status="QUEUED") == 1
    assert store.count(status="FAILED") == 1


def test_get_notification_returns_none_for_unknown_id(tmp_path):
    """An unknown notification lookup returns None."""
    store = NotificationStore(tmp_path / "notifications.jsonl")

    assert store.get_notification("NTF-UNKNOWN") is None


def test_corrupted_jsonl_is_rejected(tmp_path):
    """Corrupted notification history raises a clear error."""
    path = tmp_path / "notifications.jsonl"
    path.write_text('{"notification_id": "NTF-1"\n', encoding="utf-8")

    store = NotificationStore(path)

    with pytest.raises(ValueError, match="Invalid notification JSON"):
        store.list_notifications()


def test_invalid_notification_object_is_rejected(tmp_path):
    """Objects without a notification serializer are rejected."""
    store = NotificationStore(tmp_path / "notifications.jsonl")

    with pytest.raises(TypeError, match="support to_dict"):
        store.save_submission(
            object(),
            create_provider_result(),
        )


def test_notification_history_is_valid_jsonl(tmp_path):
    """Every persisted line is independently valid JSON."""
    store = NotificationStore(tmp_path / "notifications.jsonl")

    save_test_notification(store, "NTF-TEST000001")
    save_test_notification(store, "NTF-TEST000002")

    lines = store.store_path.read_text(encoding="utf-8").splitlines()
    records = [json.loads(line) for line in lines]

    assert len(records) == 2
    assert {record["notification_id"] for record in records} == {
        "NTF-TEST000001",
        "NTF-TEST000002",
    }
