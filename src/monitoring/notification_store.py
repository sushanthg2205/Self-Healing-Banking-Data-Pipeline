"""Persistent notification history and delivery tracking."""

import json
import os
import tempfile
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from config.settings import RECOVERY_DATA_DIR

DELIVERY_STATUSES = {"QUEUED", "ACCEPTED", "DELIVERED", "FAILED"}

ALLOWED_TRANSITIONS = {
    "QUEUED": {"ACCEPTED", "DELIVERED", "FAILED"},
    "ACCEPTED": {"DELIVERED", "FAILED"},
    "DELIVERED": set(),
    "FAILED": set(),
}


class NotificationStore:
    """Persist notification submissions and their delivery lifecycle."""

    def __init__(
        self,
        store_path: Path | str | None = None,
    ) -> None:
        self.store_path = Path(
            store_path
            if store_path is not None
            else RECOVERY_DATA_DIR / "monitoring" / "notifications.jsonl"
        )
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    @staticmethod
    def _timestamp() -> str:
        """Return the current timezone-aware UTC timestamp."""
        return datetime.now(UTC).isoformat()

    @staticmethod
    def _validate_status(status: str) -> str:
        """Validate and normalize a delivery status."""
        if not isinstance(status, str):
            raise ValueError("Delivery status must be a string.")

        normalized = status.strip().upper()

        if normalized not in DELIVERY_STATUSES:
            raise ValueError(f"Unsupported delivery status: {status}.")

        return normalized

    @staticmethod
    def _validate_notification(notification: Any) -> dict[str, Any]:
        """Convert a Notification object into a validated dictionary."""
        serializer = getattr(notification, "to_dict", None)

        if not callable(serializer):
            raise TypeError("notification must support to_dict().")

        record = serializer()

        if not isinstance(record, dict):
            raise TypeError("notification.to_dict() must return a dictionary.")

        required_fields = (
            "notification_id",
            "notification_type",
            "recipient",
            "subject",
            "message",
            "severity",
            "created_at",
        )

        for field_name in required_fields:
            value = record.get(field_name)
            if value is None or (isinstance(value, str) and not value.strip()):
                raise ValueError(f"Notification requires '{field_name}'.")

        if not isinstance(record.get("metadata"), dict):
            raise ValueError("Notification metadata must be a dictionary.")

        return record

    @staticmethod
    def _validate_provider_result(
        notification_id: str,
        provider_result: dict[str, Any],
    ) -> dict[str, Any]:
        """Validate and normalize a provider submission response."""
        if not isinstance(provider_result, dict):
            raise TypeError("provider_result must be a dictionary.")

        returned_id = provider_result.get("notification_id")

        if returned_id != notification_id:
            raise ValueError("Provider notification_id does not match the submitted notification.")

        provider = provider_result.get("provider")
        if not isinstance(provider, str) or not provider.strip():
            raise ValueError("Provider response requires a provider name.")

        status = NotificationStore._validate_status(provider_result.get("status"))

        accepted = provider_result.get("accepted")
        delivered = provider_result.get("delivered")

        if not isinstance(accepted, bool) or not isinstance(delivered, bool):
            raise ValueError("Provider response requires boolean accepted and delivered.")

        if status == "QUEUED" and (not accepted or delivered):
            raise ValueError("QUEUED status requires accepted=True and delivered=False.")

        if status == "ACCEPTED" and not accepted:
            raise ValueError("ACCEPTED status requires accepted=True.")

        if status == "DELIVERED" and not delivered:
            raise ValueError("DELIVERED status requires delivered=True.")

        if status == "FAILED" and delivered:
            raise ValueError("FAILED status cannot have delivered=True.")

        return dict(provider_result, status=status)

    def _read_records(self) -> dict[str, dict[str, Any]]:
        """Read all current notification records."""
        if not self.store_path.exists():
            return {}

        records: dict[str, dict[str, Any]] = {}

        with self.store_path.open("r", encoding="utf-8") as file:
            for line_number, line in enumerate(file, start=1):
                if not line.strip():
                    continue

                try:
                    record = json.loads(line)
                except json.JSONDecodeError as error:
                    raise ValueError(f"Invalid notification JSON at line {line_number}.") from error

                if not isinstance(record, dict):
                    raise ValueError(f"Invalid notification record at line {line_number}.")

                notification_id = record.get("notification_id")

                if not isinstance(notification_id, str) or not notification_id.strip():
                    raise ValueError(f"Missing notification ID at line {line_number}.")

                if notification_id in records:
                    raise ValueError(f"Duplicate notification ID at line {line_number}.")

                records[notification_id] = record

        return records

    def _write_records(self, records: dict[str, dict[str, Any]]) -> None:
        """Atomically replace the notification history file."""
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path: str | None = None

        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.store_path.parent,
                prefix=f".{self.store_path.name}.",
                suffix=".tmp",
                delete=False,
            ) as file:
                temporary_path = file.name

                for notification_id in sorted(records):
                    file.write(
                        json.dumps(
                            records[notification_id],
                            ensure_ascii=False,
                            sort_keys=True,
                            allow_nan=False,
                        )
                        + "\n"
                    )

                file.flush()
                os.fsync(file.fileno())

            os.replace(temporary_path, self.store_path)
            temporary_path = None

        finally:
            if temporary_path is not None:
                Path(temporary_path).unlink(missing_ok=True)

    def save_submission(
        self,
        notification: Any,
        provider_result: dict[str, Any],
    ) -> dict[str, Any]:
        """Persist a notification and its provider submission response."""
        notification_record = self._validate_notification(notification)
        notification_id = notification_record["notification_id"]

        normalized_result = self._validate_provider_result(
            notification_id,
            provider_result,
        )

        status = normalized_result["status"]
        submitted_at = self._timestamp()

        record = {
            **notification_record,
            "notification_id": notification_id,
            "provider": normalized_result["provider"],
            "delivery_status": status,
            "accepted": normalized_result["accepted"],
            "delivered": normalized_result["delivered"],
            "provider_result": normalized_result,
            "submitted_at": submitted_at,
            "updated_at": submitted_at,
            "delivery_attempts": 1,
            "error": (normalized_result.get("error") if status == "FAILED" else None),
            "status_history": [
                {
                    "status": status,
                    "timestamp": submitted_at,
                    "details": normalized_result.get("message"),
                }
            ],
        }

        with self._lock:
            records = self._read_records()

            if notification_id in records:
                raise ValueError(f"Notification '{notification_id}' already exists.")

            records[notification_id] = record
            self._write_records(records)

        return record

    def update_delivery_status(
        self,
        notification_id: str,
        new_status: str,
        *,
        delivered: bool | None = None,
        error: str | None = None,
        details: str | None = None,
    ) -> dict[str, Any]:
        """Update delivery status while enforcing lifecycle transitions."""
        if not isinstance(notification_id, str) or not notification_id.strip():
            raise ValueError("notification_id must be a non-empty string.")

        status = self._validate_status(new_status)

        if delivered is not None and not isinstance(delivered, bool):
            raise ValueError("delivered must be a boolean.")

        if error is not None and (not isinstance(error, str) or not error.strip()):
            raise ValueError("error must be a non-empty string when provided.")

        if details is not None and (not isinstance(details, str) or not details.strip()):
            raise ValueError("details must be a non-empty string when provided.")

        with self._lock:
            records = self._read_records()

            if notification_id not in records:
                raise KeyError(f"Unknown notification: {notification_id}.")

            record = records[notification_id]
            current_status = record["delivery_status"]

            if status not in ALLOWED_TRANSITIONS[current_status]:
                raise ValueError(f"Invalid notification transition: {current_status} -> {status}.")

            if status == "DELIVERED" and delivered is False:
                raise ValueError("DELIVERED status requires delivered=True.")

            if status == "FAILED" and delivered is True:
                raise ValueError("FAILED status cannot have delivered=True.")

            if status == "DELIVERED":
                record["delivered"] = True
            elif status == "FAILED":
                record["delivered"] = False

            if status == "ACCEPTED":
                record["accepted"] = True

            record["delivery_status"] = status
            record["updated_at"] = self._timestamp()

            if error is not None:
                record["error"] = error

            record["status_history"].append(
                {
                    "status": status,
                    "timestamp": record["updated_at"],
                    "details": details,
                    "error": error,
                }
            )

            records[notification_id] = record
            self._write_records(records)

        return record

    def get_notification(
        self,
        notification_id: str,
    ) -> dict[str, Any] | None:
        """Retrieve one notification by ID."""
        if not isinstance(notification_id, str) or not notification_id.strip():
            raise ValueError("notification_id must be a non-empty string.")

        with self._lock:
            return self._read_records().get(notification_id)

    def list_notifications(
        self,
        status: str | None = None,
        severity: str | None = None,
        notification_type: str | None = None,
        recipient: str | None = None,
    ) -> list[dict[str, Any]]:
        """List notification records with optional filters."""
        if status is not None:
            status = self._validate_status(status)

        for name, value in (
            ("severity", severity),
            ("notification_type", notification_type),
            ("recipient", recipient),
        ):
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise ValueError(f"{name} must be a non-empty string.")

        with self._lock:
            records = list(self._read_records().values())

        filtered = []

        for record in records:
            if status and record.get("delivery_status") != status:
                continue
            if severity and record.get("severity") != severity:
                continue
            if notification_type and record.get("notification_type") != notification_type:
                continue
            if recipient and record.get("recipient") != recipient:
                continue

            filtered.append(record)

        return sorted(
            filtered,
            key=lambda item: item.get("submitted_at", ""),
        )

    def count(self, status: str | None = None) -> int:
        """Return the total number of notifications, optionally by status."""
        return len(self.list_notifications(status=status))
