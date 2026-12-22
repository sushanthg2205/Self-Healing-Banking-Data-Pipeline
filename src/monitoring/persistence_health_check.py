"""Orchestrate read-only persistence health checks."""

from typing import Any

from config.settings import Settings
from src.storage.persistence_reconciliation_factory import (
    create_persistence_reconciler,
)
from src.storage.persistence_reconciliation_report import (
    PersistenceReconciliationReportBuilder,
)


class PersistenceHealthCheckError(RuntimeError):
    """Raised when persistence health-check orchestration fails."""


class PersistenceHealthCheckService:
    """Coordinate workflow and repair persistence reconciliation."""

    def __init__(
        self,
        settings: Settings | None = None,
        workflow_repository: Any | None = None,
        repair_repository: Any | None = None,
        report_builder: PersistenceReconciliationReportBuilder | None = None,
    ) -> None:
        self.settings = settings
        self.workflow_repository = workflow_repository
        self.repair_repository = repair_repository
        self.report_builder = (
            report_builder
            if report_builder is not None
            else PersistenceReconciliationReportBuilder()
        )

    def run(self) -> dict[str, Any]:
        """Run both reconciliation checks and return a combined health report."""
        try:
            workflow_reconciler = create_persistence_reconciler(
                repository_type="workflow",
                settings=self.settings,
                repository=self.workflow_repository,
            )

            repair_reconciler = create_persistence_reconciler(
                repository_type="repair",
                settings=self.settings,
                repository=self.repair_repository,
            )

            workflow_report = workflow_reconciler.reconcile()
            repair_report = repair_reconciler.reconcile()

            return self.report_builder.build_report(
                workflow_report,
                repair_report,
            )

        except Exception as error:
            raise PersistenceHealthCheckError(
                f"Persistence health check failed: {type(error).__name__}: {error}"
            ) from error
