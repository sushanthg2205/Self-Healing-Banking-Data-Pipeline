"""Persistent repository for banking recovery workflow executions."""

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from config.settings import RECOVERY_DATA_DIR
from src.orchestration.models import WorkflowRun, WorkflowStatus


class WorkflowRepositoryError(RuntimeError):
    """Raised when workflow repository data is invalid."""


class WorkflowConcurrencyError(WorkflowRepositoryError):
    """Raised when a workflow update uses a stale version."""


class WorkflowRepository:
    """Persist workflow executions in an atomic JSON document."""

    def __init__(self, repository_path: Path | str | None = None) -> None:
        self.repository_path = (
            Path(repository_path)
            if repository_path is not None
            else RECOVERY_DATA_DIR / "workflows" / "workflow_runs.json"
        )
        self.repository_path.parent.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _normalize(workflow: WorkflowRun | dict[str, Any]) -> dict[str, Any]:
        """Convert a workflow object or dictionary into a validated record."""
        if isinstance(workflow, WorkflowRun):
            record = workflow.to_dict()
        elif isinstance(workflow, dict):
            record = dict(workflow)
        else:
            raise TypeError("Workflow must be a WorkflowRun or dictionary.")

        required_fields = {
            "workflow_id",
            "batch_id",
            "status",
            "current_stage",
            "incident_ids",
            "investigation_report",
            "proposals_report",
            "repair_ids",
            "stage_results",
            "error",
            "created_at",
            "started_at",
            "completed_at",
            "updated_at",
        }

        missing = required_fields - record.keys()

        if missing:
            raise WorkflowRepositoryError(f"Workflow record is missing fields: {sorted(missing)}")

        if not isinstance(record["workflow_id"], str) or not record["workflow_id"].strip():
            raise WorkflowRepositoryError("Workflow ID must be a non-empty string.")

        if not isinstance(record["batch_id"], str) or not record["batch_id"].strip():
            raise WorkflowRepositoryError("Batch ID must be a non-empty string.")

        try:
            record["status"] = WorkflowStatus(record["status"]).value
        except ValueError as error:
            raise WorkflowRepositoryError(
                f"Unsupported workflow status: {record['status']}"
            ) from error

        if not isinstance(record["incident_ids"], list):
            raise WorkflowRepositoryError("incident_ids must be a list.")

        if not isinstance(record["repair_ids"], list):
            raise WorkflowRepositoryError("repair_ids must be a list.")

        if not isinstance(record["stage_results"], dict):
            raise WorkflowRepositoryError("stage_results must be a dictionary.")

        # Older workflow JSON records did not contain a version.
        record.setdefault("version", 0)

        if (
            isinstance(record["version"], bool)
            or not isinstance(record["version"], int)
            or record["version"] < 0
        ):
            raise WorkflowRepositoryError("Workflow version must be a non-negative integer.")

        return record

    def _read_records(self) -> dict[str, dict[str, Any]]:
        """Read workflow records indexed by workflow ID."""
        if not self.repository_path.exists():
            return {}

        try:
            data = json.loads(self.repository_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as error:
            raise WorkflowRepositoryError(
                f"Workflow repository contains invalid JSON: {self.repository_path}"
            ) from error

        if not isinstance(data, dict):
            raise WorkflowRepositoryError("Workflow repository must contain a JSON object.")

        records = {}

        for workflow_id, record in data.items():
            if not isinstance(record, dict):
                raise WorkflowRepositoryError(f"Invalid workflow record: {workflow_id}")

            normalized = self._normalize(record)

            if normalized["workflow_id"] != workflow_id:
                raise WorkflowRepositoryError(f"Workflow ID mismatch for record: {workflow_id}")

            records[workflow_id] = normalized

        return records

    def _write_records(self, records: dict[str, dict[str, Any]]) -> None:
        """Write all records through a temporary file and atomic replacement."""
        temporary_path: Path | None = None

        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                suffix=".tmp",
                prefix=".workflow_runs_",
                dir=self.repository_path.parent,
                delete=False,
            ) as temporary_file:
                json.dump(
                    records,
                    temporary_file,
                    indent=2,
                    ensure_ascii=False,
                    allow_nan=False,
                )
                temporary_file.flush()
                os.fsync(temporary_file.fileno())
                temporary_path = Path(temporary_file.name)

            os.replace(temporary_path, self.repository_path)
            temporary_path = None

        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)

    def save(self, workflow: WorkflowRun | dict[str, Any]) -> dict[str, Any]:
        """Insert or update a workflow using optimistic version checking."""
        record = self._normalize(workflow)
        records = self._read_records()

        workflow_id = record["workflow_id"]
        existing = records.get(workflow_id)
        expected_version = record["version"]

        if existing is None:
            if expected_version != 0:
                raise WorkflowConcurrencyError(
                    f"Workflow {workflow_id} does not exist; expected version 0."
                )

            new_version = 1
        else:
            current_version = existing["version"]

            if expected_version != current_version:
                raise WorkflowConcurrencyError(
                    f"Stale workflow update for {workflow_id}: "
                    f"expected version {expected_version}, current version {current_version}."
                )

            new_version = current_version + 1

        record["version"] = new_version
        records[workflow_id] = record
        self._write_records(records)

        # Keep the in-memory model's version synchronized with persisted state.
        if isinstance(workflow, WorkflowRun):
            workflow.version = new_version

        return record

    def get(self, workflow_id: str) -> dict[str, Any] | None:
        """Retrieve one workflow by ID."""
        if not isinstance(workflow_id, str) or not workflow_id.strip():
            raise ValueError("Workflow ID is required.")

        return self._read_records().get(workflow_id)

    def list_all(
        self,
        status: str | None = None,
        batch_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """List workflows with optional status and batch filters."""
        records = list(self._read_records().values())

        if status is not None:
            try:
                normalized_status = WorkflowStatus(status.upper()).value
            except ValueError as error:
                raise ValueError(f"Unsupported workflow status: {status}") from error

            records = [record for record in records if record["status"] == normalized_status]

        if batch_id is not None:
            records = [record for record in records if record["batch_id"] == batch_id]

        return sorted(records, key=lambda item: item["created_at"], reverse=True)

    def count(self) -> int:
        """Return the total number of persisted workflow executions."""
        return len(self._read_records())
