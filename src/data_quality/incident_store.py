"""Persistent local storage for banking data quality incidents."""

import json
import os
from collections.abc import Iterable
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any
from uuid import uuid4

import pandas as pd

from config.settings import RECOVERY_DATA_DIR

VALID_STATUSES = {"OPEN", "INVESTIGATING", "RESOLVED"}

PARQUET_COLUMNS = [
    "incident_id",
    "dataset_name",
    "rule_id",
    "rule_type",
    "severity",
    "affected_rows",
    "total_rows",
    "message",
    "observed_values_json",
    "evidence_json",
    "detected_at",
    "status",
]


def _json_safe(value: Any) -> Any:
    """Convert common Python and NumPy values into JSON-compatible values."""
    if isinstance(value, Enum):
        return value.value

    if isinstance(value, (datetime, pd.Timestamp)):
        return value.isoformat()

    if hasattr(value, "item") and callable(value.item):
        return _json_safe(value.item())

    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}

    if isinstance(value, (list, tuple, set)):
        return [_json_safe(item) for item in value]

    if pd.isna(value) if not isinstance(value, (dict, list, tuple, set)) else False:
        return None

    return value


class IncidentStore:
    """Store and retrieve incidents using JSONL and Parquet files.

    JSONL is the canonical current-state store. Parquet is regenerated from
    the same records for analytical use. This implementation is intended
    for local, single-writer execution.
    """

    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root) if root is not None else RECOVERY_DATA_DIR / "incidents"
        self.root.mkdir(parents=True, exist_ok=True)

        self.jsonl_path = self.root / "incidents.jsonl"
        self.parquet_path = self.root / "incidents.parquet"

    def _read_records(self) -> list[dict[str, Any]]:
        """Read all canonical incident records from JSONL."""
        if not self.jsonl_path.exists():
            return []

        records = []
        with self.jsonl_path.open("r", encoding="utf-8") as file:
            for line_number, line in enumerate(file, start=1):
                if not line.strip():
                    continue

                try:
                    record = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ValueError(
                        f"Invalid JSON in incident store at line {line_number}."
                    ) from exc

                records.append(record)

        return records

    @staticmethod
    def _normalize_incident(incident: Any) -> dict[str, Any]:
        """Convert an incident object or dictionary into a validated record."""
        if hasattr(incident, "to_dict"):
            record = incident.to_dict()
        elif isinstance(incident, dict):
            record = dict(incident)
        else:
            raise TypeError("Each incident must be a QualityIncident or dictionary.")

        record = _json_safe(record)

        required_fields = {
            "incident_id",
            "dataset_name",
            "rule_id",
            "rule_type",
            "severity",
            "affected_rows",
            "total_rows",
            "message",
            "observed_values",
            "evidence",
            "detected_at",
            "status",
        }

        missing = required_fields - record.keys()
        if missing:
            raise ValueError(f"Incident is missing required fields: {sorted(missing)}")

        if not record["incident_id"]:
            raise ValueError("Incident ID cannot be empty.")

        record["status"] = str(record["status"]).upper()
        record["severity"] = str(record["severity"]).upper()

        if record["status"] not in VALID_STATUSES:
            raise ValueError(f"Unsupported incident status: {record['status']}")

        return record

    def _write_records(self, records: list[dict[str, Any]]) -> None:
        """Write JSONL and Parquet snapshots using temporary files."""
        jsonl_temp = self.root / f".incidents-{uuid4().hex}.jsonl.tmp"
        parquet_temp = self.root / f".incidents-{uuid4().hex}.parquet.tmp"

        try:
            with jsonl_temp.open("w", encoding="utf-8", newline="\n") as file:
                for record in records:
                    file.write(
                        json.dumps(
                            _json_safe(record),
                            ensure_ascii=False,
                            allow_nan=False,
                        )
                        + "\n"
                    )

            parquet_records = []
            for record in records:
                parquet_record = {
                    key: value
                    for key, value in record.items()
                    if key not in {"observed_values", "evidence"}
                }
                parquet_record["observed_values_json"] = json.dumps(
                    record["observed_values"],
                    ensure_ascii=False,
                    allow_nan=False,
                )
                parquet_record["evidence_json"] = json.dumps(
                    record["evidence"],
                    ensure_ascii=False,
                    allow_nan=False,
                )
                parquet_records.append(parquet_record)

            dataframe = pd.DataFrame(
                parquet_records,
                columns=PARQUET_COLUMNS,
            )
            dataframe.to_parquet(
                parquet_temp,
                index=False,
                engine="pyarrow",
                compression="zstd",
            )

            os.replace(jsonl_temp, self.jsonl_path)
            os.replace(parquet_temp, self.parquet_path)

        finally:
            jsonl_temp.unlink(missing_ok=True)
            parquet_temp.unlink(missing_ok=True)

    def save_incidents(self, incidents: Iterable[Any]) -> dict[str, int]:
        """Insert new incidents and skip incident IDs already in the store."""
        records = self._read_records()
        existing_ids = {record["incident_id"] for record in records}

        inserted = 0
        skipped = 0

        for incident in incidents:
            record = self._normalize_incident(incident)
            incident_id = record["incident_id"]

            if incident_id in existing_ids:
                skipped += 1
                continue

            records.append(record)
            existing_ids.add(incident_id)
            inserted += 1

        if inserted:
            self._write_records(records)

        return {
            "inserted": inserted,
            "skipped": skipped,
            "total": len(records),
        }

    def get_incidents(
        self,
        status: str | None = None,
        severity: str | None = None,
        dataset_name: str | None = None,
    ) -> list[dict[str, Any]]:
        """Retrieve incidents, optionally filtering by status, severity or dataset."""
        records = self._read_records()

        if status is not None:
            status = status.upper()
            records = [record for record in records if record["status"] == status]

        if severity is not None:
            severity = severity.upper()
            records = [record for record in records if record["severity"] == severity]

        if dataset_name is not None:
            records = [record for record in records if record["dataset_name"] == dataset_name]

        return records

    def update_status(
        self,
        incident_id: str,
        new_status: str,
    ) -> dict[str, Any]:
        """Update the lifecycle status of an existing incident."""
        new_status = new_status.upper()

        if new_status not in VALID_STATUSES:
            raise ValueError(
                f"Unsupported status '{new_status}'. Choose one of: {sorted(VALID_STATUSES)}"
            )

        records = self._read_records()

        for record in records:
            if record["incident_id"] == incident_id:
                record["status"] = new_status
                self._write_records(records)
                return record

        raise KeyError(f"Incident not found: {incident_id}")

    def count(self) -> int:
        """Return the total number of stored incidents."""
        return len(self._read_records())
