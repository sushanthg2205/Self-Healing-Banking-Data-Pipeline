"""Read-only reconciliation for local JSON workflow and repair repositories."""

import json
from pathlib import Path
from typing import Any

from src.code_repair.repair_repository import RepairRepository
from src.orchestration.workflow_repository import WorkflowRepository


class LocalJsonReconciler:
    """Validate local JSON repository records without modifying stored data."""

    SUPPORTED_TYPES = {"workflow", "repair"}

    def __init__(self, repository: Any, repository_type: str) -> None:
        if repository_type not in self.SUPPORTED_TYPES:
            raise ValueError("repository_type must be workflow or repair.")

        expected_type = WorkflowRepository if repository_type == "workflow" else RepairRepository

        if not isinstance(repository, expected_type):
            raise TypeError(f"{repository_type} reconciliation requires {expected_type.__name__}.")

        self.repository = repository
        self.repository_type = repository_type
        self.repository_path = Path(repository.repository_path)

    def _base_report(self) -> dict[str, Any]:
        return {
            "repository_type": self.repository_type,
            "backend": "local_json",
            "read_only": True,
            "scanned_metadata_count": 0,
            "valid_metadata_count": 0,
            "scanned_s3_object_count": 0,
            "recognized_s3_document_count": 0,
            "orphan_document_ids": [],
            "missing_document_ids": [],
            "malformed_object_keys": [],
            "duplicate_document_references": {},
            "errors": [],
            "is_clean": True,
            "consistency_note": (
                "Read-only validation of a local JSON repository file. "
                "No S3 or DynamoDB resources were accessed. "
                "The file is inspected as a best-effort snapshot; "
                "concurrent writes may affect the result."
            ),
        }

    def _read_json(self, report: dict[str, Any]) -> Any | None:
        if not self.repository_path.exists():
            return {} if self.repository_type == "workflow" else []

        try:
            return json.loads(self.repository_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
            report["errors"].append(
                f"Unable to read {self.repository_type} repository "
                f"{self.repository_path}: {type(error).__name__}: {error}"
            )
            return None

    def _reconcile_workflows(
        self,
        data: Any,
        report: dict[str, Any],
    ) -> None:
        if not isinstance(data, dict):
            report["errors"].append(
                "Workflow repository must contain a JSON object keyed by workflow ID."
            )
            return

        for workflow_id, record in data.items():
            report["scanned_metadata_count"] += 1

            try:
                if not isinstance(record, dict):
                    raise ValueError("Workflow record must be a JSON object.")

                normalized = self.repository._normalize(record)

                if normalized["workflow_id"] != workflow_id:
                    raise ValueError(
                        f"Workflow ID mismatch: key={workflow_id!r}, "
                        f"record={normalized['workflow_id']!r}."
                    )

                report["valid_metadata_count"] += 1

            except Exception as error:
                report["errors"].append(
                    f"Invalid workflow record {workflow_id!r}: {type(error).__name__}: {error}"
                )

    def _reconcile_repairs(
        self,
        data: Any,
        report: dict[str, Any],
    ) -> None:
        if not isinstance(data, list):
            report["errors"].append(
                "Repair repository must contain a JSON list of proposal records."
            )
            return

        seen_ids: set[str] = set()

        for index, record in enumerate(data):
            report["scanned_metadata_count"] += 1

            try:
                if not isinstance(record, dict):
                    raise ValueError("Repair record must be a JSON object.")

                repair_id = record.get("repair_id")

                if not isinstance(repair_id, str) or not repair_id.strip():
                    raise ValueError("Repair record has no valid repair_id.")

                if repair_id in seen_ids:
                    raise ValueError(f"Duplicate repair ID: {repair_id}")

                self.repository._validate_version(record.get("version", 0))
                seen_ids.add(repair_id)
                report["valid_metadata_count"] += 1

            except Exception as error:
                report["errors"].append(
                    f"Invalid repair record at index {index}: {type(error).__name__}: {error}"
                )

    def reconcile(self) -> dict[str, Any]:
        """Return a read-only validation report for one local repository."""
        report = self._base_report()
        data = self._read_json(report)

        if data is not None:
            if self.repository_type == "workflow":
                self._reconcile_workflows(data, report)
            else:
                self._reconcile_repairs(data, report)

        report["is_clean"] = not report["errors"]
        return report
