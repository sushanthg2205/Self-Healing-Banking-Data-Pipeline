"""Local development store for Step Functions task tokens."""

import json
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any


class TaskTokenStoreError(RuntimeError):
    """Raised when task-token storage fails."""


class DuplicateTaskTokenError(TaskTokenStoreError):
    """Raised when an active token already exists for a repair."""


class TaskTokenStore:
    """Persist task tokens for local approval callback development."""

    def __init__(self, store_path: Path | str) -> None:
        self.store_path = Path(store_path)
        self._lock = threading.RLock()

    @staticmethod
    def _validate_identifier(value: str, field: str) -> str:
        if not isinstance(value, str):
            raise ValueError(f"{field} must be a string.")

        value = value.strip()

        if not value or len(value) > 500:
            raise ValueError(f"{field} must contain 1 to 500 characters.")

        return value

    @classmethod
    def _record_key(cls, workflow_id: str, repair_id: str) -> str:
        workflow_id = cls._validate_identifier(workflow_id, "workflow_id")
        repair_id = cls._validate_identifier(repair_id, "repair_id")
        return f"{workflow_id}::{repair_id}"

    def _read_records(self) -> dict[str, Any]:
        if not self.store_path.exists():
            return {}

        try:
            with self.store_path.open("r", encoding="utf-8") as file:
                records = json.load(file)
        except (OSError, json.JSONDecodeError) as error:
            raise TaskTokenStoreError("Unable to read task-token storage.") from error

        if not isinstance(records, dict):
            raise TaskTokenStoreError("Task-token storage must contain a JSON object.")

        return records

    def _write_records(self, records: dict[str, Any]) -> None:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = None

        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.store_path.parent,
                prefix=f".{self.store_path.name}.",
                suffix=".tmp",
                delete=False,
            ) as file:
                temporary_path = Path(file.name)
                json.dump(records, file, indent=2, allow_nan=False)
                file.flush()
                os.fsync(file.fileno())

            os.replace(temporary_path, self.store_path)

        except (OSError, TypeError, ValueError) as error:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)

            raise TaskTokenStoreError("Unable to persist task-token storage.") from error

    def save(
        self,
        workflow_id: str,
        repair_id: str,
        task_token: str,
        expires_at: int,
    ) -> dict[str, Any]:
        """Save a token if no unexpired pending or processing token exists."""
        key = self._record_key(workflow_id, repair_id)

        if not isinstance(task_token, str) or not task_token.strip():
            raise ValueError("task_token must be a non-empty string.")

        if not isinstance(expires_at, int) or isinstance(expires_at, bool):
            raise ValueError("expires_at must be an integer Unix timestamp.")

        if expires_at <= int(time.time()):
            raise ValueError("Task-token expiration must be in the future.")

        with self._lock:
            records = self._read_records()
            existing = records.get(key)

            if existing is not None:
                existing_expiry = existing.get("expires_at", 0)

                if (
                    existing.get("status") in {"PENDING", "PROCESSING"}
                    and isinstance(existing_expiry, int)
                    and existing_expiry > int(time.time())
                ):
                    raise DuplicateTaskTokenError(
                        "An active approval token already exists for this repair."
                    )

            record = {
                "workflow_id": workflow_id.strip(),
                "repair_id": repair_id.strip(),
                "task_token": task_token,
                "status": "PENDING",
                "expires_at": expires_at,
                "created_at": int(time.time()),
            }

            records[key] = record
            self._write_records(records)

            return {
                "workflow_id": record["workflow_id"],
                "repair_id": record["repair_id"],
                "status": record["status"],
                "expires_at": record["expires_at"],
            }

    def get_status(
        self,
        workflow_id: str,
        repair_id: str,
    ) -> str | None:
        """Return the active token status without exposing the task token."""
        key = self._record_key(workflow_id, repair_id)

        with self._lock:
            records = self._read_records()
            record = records.get(key)

            if record is None:
                return None

            expires_at = record.get("expires_at")

            if not isinstance(expires_at, int) or expires_at <= int(time.time()):
                records.pop(key, None)
                self._write_records(records)
                return None

            status = record.get("status")

            if status not in {"PENDING", "PROCESSING"}:
                return None

            return status

    def get(
        self,
        workflow_id: str,
        repair_id: str,
    ) -> dict[str, Any] | None:
        """Retrieve an unexpired pending token."""
        key = self._record_key(workflow_id, repair_id)

        with self._lock:
            records = self._read_records()
            record = records.get(key)

            if record is None or record.get("status") != "PENDING":
                return None

            expires_at = record.get("expires_at")

            if not isinstance(expires_at, int) or expires_at <= int(time.time()):
                records.pop(key, None)
                self._write_records(records)
                return None

            return dict(record)

    def claim(
        self,
        workflow_id: str,
        repair_id: str,
        claim_id: str,
    ) -> dict[str, Any] | None:
        """Atomically claim a pending token for one callback request."""
        key = self._record_key(workflow_id, repair_id)
        claim_id = self._validate_identifier(claim_id, "claim_id")

        with self._lock:
            records = self._read_records()
            record = records.get(key)

            if record is None or record.get("status") != "PENDING":
                return None

            expires_at = record.get("expires_at")

            if not isinstance(expires_at, int) or expires_at <= int(time.time()):
                records.pop(key, None)
                self._write_records(records)
                return None

            record["status"] = "PROCESSING"
            record["claim_id"] = claim_id
            record["claimed_at"] = int(time.time())

            self._write_records(records)

            return dict(record)

    def release(
        self,
        workflow_id: str,
        repair_id: str,
        claim_id: str,
    ) -> bool:
        """Release a failed callback claim so it can be retried."""
        key = self._record_key(workflow_id, repair_id)
        claim_id = self._validate_identifier(claim_id, "claim_id")

        with self._lock:
            records = self._read_records()
            record = records.get(key)

            if (
                record is None
                or record.get("status") != "PROCESSING"
                or record.get("claim_id") != claim_id
            ):
                return False

            record["status"] = "PENDING"
            record.pop("claim_id", None)
            record.pop("claimed_at", None)

            self._write_records(records)
            return True

    def complete(
        self,
        workflow_id: str,
        repair_id: str,
        claim_id: str,
    ) -> bool:
        """Remove a token after its claimed callback has been accepted."""
        key = self._record_key(workflow_id, repair_id)
        claim_id = self._validate_identifier(claim_id, "claim_id")

        with self._lock:
            records = self._read_records()
            record = records.get(key)

            if (
                record is None
                or record.get("status") != "PROCESSING"
                or record.get("claim_id") != claim_id
            ):
                return False

            del records[key]
            self._write_records(records)
            return True

    def delete(
        self,
        workflow_id: str,
        repair_id: str,
    ) -> bool:
        """Remove a token directly for cleanup and local testing."""
        key = self._record_key(workflow_id, repair_id)

        with self._lock:
            records = self._read_records()

            if key not in records:
                return False

            del records[key]
            self._write_records(records)
            return True
