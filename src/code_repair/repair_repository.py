"""Persistent repository for repair proposal lifecycle records."""

import json
import os
import tempfile
from dataclasses import asdict, is_dataclass
from datetime import date, datetime
from enum import Enum
from pathlib import Path
from typing import Any

from config.settings import RECOVERY_DATA_DIR


class RepairRepositoryError(RuntimeError):
    """Raised when repair repository operations fail."""


class RepairConcurrencyError(RepairRepositoryError):
    """Raised when a repair proposal has a stale version."""


class RepairRepository:
    """Store and retrieve repair proposals using an atomic JSON file."""

    def __init__(self, repository_path: Path | None = None) -> None:
        self.repository_path = (
            Path(repository_path)
            if repository_path is not None
            else RECOVERY_DATA_DIR / "repairs" / "repair_repository.json"
        )
        self.repository_path.parent.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _serialize(value: Any) -> Any:
        """Convert supported Python values into JSON-compatible values."""
        if isinstance(value, Enum):
            return value.value

        if isinstance(value, (datetime, date)):
            return value.isoformat()

        if isinstance(value, Path):
            return str(value)

        if is_dataclass(value) and not isinstance(value, type):
            return RepairRepository._serialize(asdict(value))

        if isinstance(value, dict):
            return {str(key): RepairRepository._serialize(item) for key, item in value.items()}

        if isinstance(value, (list, tuple, set)):
            return [RepairRepository._serialize(item) for item in value]

        if value is None or isinstance(value, (str, int, float, bool)):
            return value

        raise RepairRepositoryError(f"Unsupported value in repair record: {type(value).__name__}")

    @staticmethod
    def _validate_version(value: Any) -> int:
        """Validate a proposal version, excluding booleans."""
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise RepairRepositoryError("Repair proposal version must be a non-negative integer.")
        return value

    def _read_records(self) -> dict[str, dict[str, Any]]:
        """Load all records, indexed by repair ID."""
        if not self.repository_path.exists():
            return {}

        try:
            with self.repository_path.open("r", encoding="utf-8") as file:
                records = json.load(file)
        except (OSError, json.JSONDecodeError) as exc:
            raise RepairRepositoryError(f"Unable to read repair repository: {exc}") from exc

        if not isinstance(records, list):
            raise RepairRepositoryError("Repair repository must contain a JSON list.")

        indexed_records = {}

        for record in records:
            if not isinstance(record, dict):
                raise RepairRepositoryError("Repair repository contains an invalid record.")

            repair_id = record.get("repair_id")

            if not isinstance(repair_id, str) or not repair_id.strip():
                raise RepairRepositoryError("A repository record has no valid repair_id.")

            if repair_id in indexed_records:
                raise RepairRepositoryError(f"Duplicate repair ID in repository: {repair_id}")

            record.setdefault("version", 0)
            self._validate_version(record["version"])
            indexed_records[repair_id] = record

        return indexed_records

    def _write_records(self, records: dict[str, dict[str, Any]]) -> None:
        """Atomically replace the repository file."""
        self.repository_path.parent.mkdir(parents=True, exist_ok=True)

        ordered_records = [records[repair_id] for repair_id in sorted(records)]

        temporary_path = None

        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline="\n",
                dir=self.repository_path.parent,
                suffix=".tmp",
                delete=False,
            ) as temporary_file:
                temporary_path = Path(temporary_file.name)

                json.dump(
                    ordered_records,
                    temporary_file,
                    indent=2,
                    ensure_ascii=False,
                    allow_nan=False,
                )
                temporary_file.write("\n")
                temporary_file.flush()
                os.fsync(temporary_file.fileno())

            os.replace(temporary_path, self.repository_path)

        except (OSError, TypeError, ValueError) as exc:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)

            raise RepairRepositoryError(f"Unable to write repair repository: {exc}") from exc

    def save(self, proposal: Any) -> dict[str, Any]:
        """Insert or update one proposal using sequential version checks."""
        record = self._serialize(proposal)

        if not isinstance(record, dict):
            raise RepairRepositoryError("A repair proposal must serialize to a dictionary.")

        repair_id = record.get("repair_id")

        if not isinstance(repair_id, str) or not repair_id.strip():
            raise RepairRepositoryError("A repair proposal must have a valid repair_id.")

        expected_version = self._validate_version(record.get("version", 0))
        records = self._read_records()
        existing = records.get(repair_id)

        if existing is None:
            if expected_version != 0:
                raise RepairConcurrencyError(
                    f"Repair {repair_id} does not exist, "
                    f"but version {expected_version} was supplied."
                )
            new_version = 1
        else:
            current_version = self._validate_version(existing.get("version", 0))

            if expected_version != current_version:
                raise RepairConcurrencyError(
                    f"Stale repair {repair_id}: expected version {expected_version}, "
                    f"current version is {current_version}."
                )

            new_version = current_version + 1

        record["version"] = new_version
        records[repair_id] = record
        self._write_records(records)

        if hasattr(proposal, "version"):
            proposal.version = new_version

        return record

    def save_many(self, proposals: list[Any]) -> int:
        """Insert or update multiple proposals with individual version checks."""
        saved_count = 0

        for proposal in proposals:
            self.save(proposal)
            saved_count += 1

        return saved_count

    def get(self, repair_id: str) -> dict[str, Any] | None:
        """Retrieve a proposal using its repair ID."""
        if not isinstance(repair_id, str) or not repair_id.strip():
            raise ValueError("repair_id must be a non-empty string.")

        return self._read_records().get(repair_id)

    def list_all(
        self,
        status: str | None = None,
        incident_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return proposals, optionally filtered by status or incident."""
        records = list(self._read_records().values())

        if status is not None:
            records = [record for record in records if record.get("status") == status]

        if incident_id is not None:
            records = [record for record in records if record.get("incident_id") == incident_id]

        return sorted(
            records,
            key=lambda record: record["repair_id"],
        )

    def count(self) -> int:
        """Return the number of stored proposals."""
        return len(self._read_records())
