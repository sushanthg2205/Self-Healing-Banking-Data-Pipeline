"""Build operational reports from workflow and repair persistence reconciliation."""

import uuid
from datetime import UTC, datetime
from typing import Any


class PersistenceReconciliationReportError(ValueError):
    """Raised when reconciliation report input is invalid."""


class PersistenceReconciliationReportBuilder:
    """Build a combined, read-only report for workflow and repair reconciliation."""

    ISSUE_FIELDS = (
        "orphan_document_ids",
        "missing_document_ids",
        "malformed_object_keys",
        "duplicate_document_references",
    )

    COUNT_FIELDS = (
        "scanned_metadata_count",
        "valid_metadata_count",
        "scanned_s3_object_count",
        "recognized_s3_document_count",
    )

    REPOSITORY_TYPES = ("workflow", "repair")
    SUPPORTED_BACKENDS = {"local_json", "aws_s3_dynamodb"}

    @classmethod
    def _validate_report(
        cls,
        report: dict[str, Any],
        expected_type: str,
    ) -> dict[str, Any]:
        """Validate and normalize one reconciliation result."""
        if not isinstance(report, dict):
            raise PersistenceReconciliationReportError(
                f"The {expected_type} reconciliation report must be a dictionary."
            )

        if report.get("repository_type") != expected_type:
            raise PersistenceReconciliationReportError(
                f"Expected a {expected_type} reconciliation report."
            )

        if report.get("read_only") is not True:
            raise PersistenceReconciliationReportError(
                f"The {expected_type} reconciliation report must be read-only."
            )

        # Preserve compatibility with reports created before backend
        # identification was introduced.
        backend = report.get("backend", "aws_s3_dynamodb")

        if backend not in cls.SUPPORTED_BACKENDS:
            raise PersistenceReconciliationReportError(
                f"The {expected_type} report has an unsupported backend."
            )

        normalized = {
            "repository_type": expected_type,
            "backend": backend,
            "read_only": True,
        }

        for field in cls.COUNT_FIELDS:
            value = report.get(field)

            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise PersistenceReconciliationReportError(
                    f"The {expected_type} report has an invalid {field}."
                )

            normalized[field] = value

        for field in cls.ISSUE_FIELDS:
            value = report.get(field)

            if field == "duplicate_document_references":
                if not isinstance(value, dict):
                    raise PersistenceReconciliationReportError(
                        f"The {expected_type} report has invalid {field}."
                    )

                for document_id, count in value.items():
                    if (
                        not isinstance(document_id, str)
                        or not document_id.strip()
                        or isinstance(count, bool)
                        or not isinstance(count, int)
                        or count < 2
                    ):
                        raise PersistenceReconciliationReportError(
                            f"The {expected_type} report has invalid {field}."
                        )

                normalized[field] = dict(value)
            else:
                if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
                    raise PersistenceReconciliationReportError(
                        f"The {expected_type} report has invalid {field}."
                    )

                normalized[field] = list(value)

        errors = report.get("errors")

        if not isinstance(errors, list) or not all(isinstance(error, str) for error in errors):
            raise PersistenceReconciliationReportError(
                f"The {expected_type} report has invalid errors."
            )

        normalized["errors"] = list(errors)
        normalized["consistency_note"] = str(report.get("consistency_note", ""))

        issue_count = (
            len(normalized["orphan_document_ids"])
            + len(normalized["missing_document_ids"])
            + len(normalized["malformed_object_keys"])
            + len(normalized["duplicate_document_references"])
        )

        normalized["issue_count"] = issue_count
        normalized["error_count"] = len(normalized["errors"])

        if normalized["errors"]:
            status = "RECONCILIATION_ERROR"
        elif issue_count or report.get("is_clean") is not True:
            status = "ISSUES_FOUND"
        else:
            status = "CLEAN"

        normalized["status"] = status
        return normalized

    def build_report(
        self,
        workflow_report: dict[str, Any],
        repair_report: dict[str, Any],
    ) -> dict[str, Any]:
        """Build a combined report without modifying either persistence system."""
        repositories = {
            "workflow": self._validate_report(workflow_report, "workflow"),
            "repair": self._validate_report(repair_report, "repair"),
        }

        backends = {item["backend"] for item in repositories.values()}

        if len(backends) != 1:
            raise PersistenceReconciliationReportError(
                "Workflow and repair reports must use the same persistence backend."
            )

        backend = backends.pop()

        total_orphans = sum(len(item["orphan_document_ids"]) for item in repositories.values())
        total_missing = sum(len(item["missing_document_ids"]) for item in repositories.values())
        total_malformed = sum(len(item["malformed_object_keys"]) for item in repositories.values())
        total_duplicates = sum(
            len(item["duplicate_document_references"]) for item in repositories.values()
        )
        total_errors = sum(item["error_count"] for item in repositories.values())

        total_issues = total_orphans + total_missing + total_malformed + total_duplicates

        if total_errors:
            overall_status = "RECONCILIATION_ERROR"
        elif total_issues or any(item["status"] != "CLEAN" for item in repositories.values()):
            overall_status = "ISSUES_FOUND"
        else:
            overall_status = "CLEAN"

        summary = {
            "repository_count": len(repositories),
            "scanned_metadata_count": sum(
                item["scanned_metadata_count"] for item in repositories.values()
            ),
            "valid_metadata_count": sum(
                item["valid_metadata_count"] for item in repositories.values()
            ),
            "scanned_s3_object_count": sum(
                item["scanned_s3_object_count"] for item in repositories.values()
            ),
            "recognized_s3_document_count": sum(
                item["recognized_s3_document_count"] for item in repositories.values()
            ),
            "orphan_document_count": total_orphans,
            "missing_document_count": total_missing,
            "malformed_object_key_count": total_malformed,
            "duplicate_document_reference_count": total_duplicates,
            "error_count": total_errors,
            "issue_count": total_issues,
        }

        if backend == "local_json":
            consistency_note = (
                "Read-only validation of local JSON workflow and repair "
                "repositories. No AWS S3 or DynamoDB resources were accessed. "
                "The files are inspected as best-effort snapshots; concurrent "
                "writes may affect the results."
            )
        else:
            consistency_note = (
                "Best-effort reconciliation. DynamoDB scan pages and S3 listings "
                "are not one cross-service transactional snapshot. Concurrent "
                "writes can affect the report."
            )

        return {
            "report_id": f"PRR-{uuid.uuid4().hex[:12].upper()}",
            "generated_at": datetime.now(UTC).isoformat(),
            "report_type": "PERSISTENCE_RECONCILIATION",
            "backend": backend,
            "status": overall_status,
            "read_only": True,
            "summary": summary,
            "repositories": repositories,
            "details": {
                "workflow": workflow_report,
                "repair": repair_report,
            },
            "consistency_note": consistency_note,
        }
