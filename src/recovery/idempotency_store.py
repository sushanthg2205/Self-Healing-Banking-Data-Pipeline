"""Persistent local idempotency store for recovery requests."""

import json
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from typing import Any


class IdempotencyStoreError(RuntimeError):
    """Raised when idempotency storage operations fail."""


class DuplicateRequestError(ValueError):
    """Raised when a request ID has already been registered."""


class IdempotencyStore:
    """Persist request execution state in a local JSON document."""

    VALID_STATUSES = {"IN_PROGRESS", "COMPLETED", "FAILED"}

    def __init__(self, store_path: Path | str) -> None:
        self.store_path = Path(store_path)
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = Lock()

    @staticmethod
    def _validate_request_id(request_id: str) -> str:
        if not isinstance(request_id, str) or not request_id.strip():
            raise ValueError("request_id must be a non-empty string.")

        normalized = request_id.strip()

        if len(normalized) > 200:
            raise ValueError("request_id must not exceed 200 characters.")

        return normalized

    def _read_records(self) -> dict[str, dict[str, Any]]:
        if not self.store_path.exists():
            return {}

        try:
            data = json.loads(self.store_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise IdempotencyStoreError(f"Unable to read idempotency store: {error}") from error

        if not isinstance(data, dict):
            raise IdempotencyStoreError("Idempotency store must contain a JSON object.")

        for request_id, record in data.items():
            if not isinstance(record, dict):
                raise IdempotencyStoreError(f"Invalid idempotency record: {request_id}.")

            if record.get("status") not in self.VALID_STATUSES:
                raise IdempotencyStoreError(f"Invalid status for request: {request_id}.")

        return data

    def _write_records(self, records: dict[str, dict[str, Any]]) -> None:
        temporary_path = None

        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                suffix=".tmp",
                prefix=".idempotency_",
                dir=self.store_path.parent,
                delete=False,
            ) as temporary_file:
                json.dump(
                    records,
                    temporary_file,
                    indent=2,
                    ensure_ascii=False,
                    allow_nan=False,
                )
                temporary_file.write("\n")
                temporary_file.flush()
                os.fsync(temporary_file.fileno())
                temporary_path = Path(temporary_file.name)

            os.replace(temporary_path, self.store_path)
            temporary_path = None

        except (OSError, TypeError, ValueError) as error:
            raise IdempotencyStoreError(f"Unable to write idempotency store: {error}") from error

        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)

    def register(self, request_id: str, action: str) -> dict[str, Any]:
        """Register a new request, rejecting previously registered IDs."""
        request_id = self._validate_request_id(request_id)

        if not isinstance(action, str) or not action.strip():
            raise ValueError("action must be a non-empty string.")

        with self._lock:
            records = self._read_records()

            if request_id in records:
                raise DuplicateRequestError(f"Request has already been registered: {request_id}.")

            record = {
                "request_id": request_id,
                "action": action.strip(),
                "status": "IN_PROGRESS",
                "created_at": datetime.now(UTC).isoformat(),
                "updated_at": datetime.now(UTC).isoformat(),
                "result": None,
                "error": None,
            }

            records[request_id] = record
            self._write_records(records)

            return dict(record)

    def update(
        self,
        request_id: str,
        status: str,
        result: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> dict[str, Any]:
        """Update the status and outcome of a registered request."""
        request_id = self._validate_request_id(request_id)

        if status not in self.VALID_STATUSES:
            raise ValueError(f"Unsupported idempotency status: {status!r}.")

        if result is not None and not isinstance(result, dict):
            raise ValueError("result must be a dictionary or None.")

        if error is not None and not isinstance(error, str):
            raise ValueError("error must be a string or None.")

        with self._lock:
            records = self._read_records()

            if request_id not in records:
                raise KeyError(f"Request is not registered: {request_id}.")

            record = dict(records[request_id])
            record["status"] = status
            record["updated_at"] = datetime.now(UTC).isoformat()
            record["result"] = result
            record["error"] = error

            records[request_id] = record
            self._write_records(records)

            return dict(record)

    def get(self, request_id: str) -> dict[str, Any] | None:
        """Retrieve a request by its unique ID."""
        request_id = self._validate_request_id(request_id)

        with self._lock:
            record = self._read_records().get(request_id)

            return dict(record) if record is not None else None
