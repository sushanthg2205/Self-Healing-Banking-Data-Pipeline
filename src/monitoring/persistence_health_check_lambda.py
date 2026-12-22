"""AWS Lambda handler for scheduled persistence health checks."""

import logging
from typing import Any

from config.settings import Settings
from src.monitoring.persistence_health_check import PersistenceHealthCheckService
from src.storage.factory import create_storage_provider
from src.storage.json_document_store import S3JsonDocumentStore
from src.storage.providers import S3StorageProvider

logger = logging.getLogger(__name__)


class PersistenceHealthCheckLambdaError(RuntimeError):
    """Raised when a scheduled persistence health check cannot complete."""


class PersistenceHealthCheckLambdaHandler:
    """Run read-only persistence reconciliation and save its report to S3."""

    VALID_STATUSES = {
        "CLEAN",
        "ISSUES_FOUND",
        "RECONCILIATION_ERROR",
    }

    def __init__(
        self,
        service: Any | None = None,
        document_store: Any | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings if settings is not None else Settings.from_env()

        if self.settings.app_env != "aws":
            raise ValueError("Scheduled persistence health checks require APP_ENV=aws.")

        if not self.settings.s3_bucket_name:
            raise ValueError("S3_BUCKET_NAME must be configured.")

        if not self.settings.dynamodb_workflow_table:
            raise ValueError("DYNAMODB_WORKFLOW_TABLE must be configured.")

        if not self.settings.dynamodb_repair_table:
            raise ValueError("DYNAMODB_REPAIR_TABLE must be configured.")

        self.service = (
            service
            if service is not None
            else PersistenceHealthCheckService(settings=self.settings)
        )

        if document_store is None:
            storage_provider = create_storage_provider(settings=self.settings)

            if not isinstance(storage_provider, S3StorageProvider):
                raise TypeError("AWS scheduled health checks require S3StorageProvider.")

            report_prefix = f"{self.settings.s3_recovery_document_prefix}/persistence-health-checks"

            document_store = S3JsonDocumentStore(
                storage_provider=storage_provider,
                prefix=report_prefix,
            )

        if not callable(getattr(document_store, "save", None)):
            raise TypeError("document_store must provide a callable save method.")

        self.document_store = document_store

    @staticmethod
    def _validate_event(event: Any) -> dict[str, Any]:
        """Validate the EventBridge or manual invocation payload."""
        if not isinstance(event, dict):
            raise ValueError("Lambda event must be a dictionary.")

        return event

    @classmethod
    def _validate_report(cls, report: Any) -> dict[str, Any]:
        """Validate the health-check report before persistence."""
        if not isinstance(report, dict):
            raise PersistenceHealthCheckLambdaError(
                "Health-check service returned an invalid report."
            )

        report_id = report.get("report_id")
        if not isinstance(report_id, str) or not report_id.strip():
            raise PersistenceHealthCheckLambdaError("Health-check report has an invalid report_id.")

        status = report.get("status")
        if status not in cls.VALID_STATUSES:
            raise PersistenceHealthCheckLambdaError(
                f"Health-check report has an unsupported status: {status!r}."
            )

        if report.get("read_only") is not True:
            raise PersistenceHealthCheckLambdaError(
                "Scheduled persistence health checks must be read-only."
            )

        summary = report.get("summary")
        if not isinstance(summary, dict):
            raise PersistenceHealthCheckLambdaError("Health-check report has an invalid summary.")

        return report

    def handle(self, event: Any) -> dict[str, Any]:
        """Run reconciliation and persist its report to S3."""
        self._validate_event(event)

        try:
            report = self._validate_report(self.service.run())
        except PersistenceHealthCheckLambdaError:
            raise
        except Exception as error:
            logger.exception("Scheduled persistence health check failed.")
            raise PersistenceHealthCheckLambdaError(
                "Unable to execute scheduled persistence health check."
            ) from error

        report_id = report["report_id"]
        status = report["status"]

        try:
            output_key = self.document_store.save(report_id, report)
        except Exception as error:
            logger.exception(
                "Unable to persist health-check report %s to S3.",
                report_id,
            )
            raise PersistenceHealthCheckLambdaError(
                f"Unable to persist health-check report {report_id}."
            ) from error

        if not isinstance(output_key, str) or not output_key.strip():
            raise PersistenceHealthCheckLambdaError(
                "Document store returned an invalid S3 object key."
            )

        result = {
            "status": status,
            "report_id": report_id,
            "output_key": output_key,
            "summary": report["summary"],
            "read_only": True,
        }

        if status == "CLEAN":
            logger.info(
                "Persistence health check completed cleanly. report_id=%s output_key=%s",
                report_id,
                output_key,
            )
        else:
            logger.warning(
                "Persistence health check completed with status %s. "
                "report_id=%s output_key=%s summary=%s",
                status,
                report_id,
                output_key,
                report["summary"],
            )

        return result


_default_handler: PersistenceHealthCheckLambdaHandler | None = None


def lambda_handler(
    event: dict[str, Any],
    context: Any = None,
) -> dict[str, Any]:
    """AWS Lambda-compatible scheduled entry point."""
    del context

    global _default_handler

    if _default_handler is None:
        _default_handler = PersistenceHealthCheckLambdaHandler()

    return _default_handler.handle(event)
