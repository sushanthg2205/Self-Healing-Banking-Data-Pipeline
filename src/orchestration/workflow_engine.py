"""Coordinate incident monitoring, investigation, and repair proposal generation."""

from collections.abc import Callable
from typing import Any

from config.settings import RECOVERY_DATA_DIR, Settings
from scripts.run_data_quality_monitor import run_monitoring
from src.ai_investigator.factory import create_banking_incident_investigator
from src.ai_investigator.investigator import BankingIncidentInvestigator
from src.ai_investigator.report_writer import InvestigationReportWriter
from src.code_repair.patch_generator import RepairProposalGenerator
from src.code_repair.repair_repository import RepairRepository
from src.code_repair.repair_repository_factory import create_repair_repository
from src.data_quality.incident_store import IncidentStore
from src.monitoring.notification_service import NotificationService
from src.orchestration.models import WorkflowRun, WorkflowStatus
from src.orchestration.workflow_repository import WorkflowRepository
from src.orchestration.workflow_repository_factory import create_workflow_repository


class WorkflowExecutionError(RuntimeError):
    """Raised when a recovery workflow stage fails."""

    def __init__(self, message: str, workflow: WorkflowRun) -> None:
        super().__init__(message)
        self.workflow = workflow


class BankingRecoveryWorkflow:
    """Coordinate the banking incident recovery workflow."""

    def __init__(
        self,
        monitor_runner: Callable[..., dict[str, Any]] | None = None,
        incident_store: IncidentStore | None = None,
        investigator: BankingIncidentInvestigator | None = None,
        report_writer: InvestigationReportWriter | None = None,
        proposal_generator: RepairProposalGenerator | None = None,
        workflow_repository: WorkflowRepository | None = None,
        repair_repository: RepairRepository | None = None,
        notification_service: NotificationService | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or Settings.from_env()

        self.monitor_runner = monitor_runner or run_monitoring
        self.incident_store = incident_store or IncidentStore()

        # Preserve dependency injection while selecting the configured
        # investigation provider when no investigator is supplied.
        self.investigator = (
            investigator if investigator is not None else create_banking_incident_investigator()
        )

        self.report_writer = report_writer or InvestigationReportWriter()

        # Reuse the repository already owned by an injected proposal generator.
        generator_repository = (
            getattr(proposal_generator, "repository", None)
            if proposal_generator is not None
            else None
        )

        if (
            repair_repository is not None
            and generator_repository is not None
            and repair_repository is not generator_repository
        ):
            raise ValueError(
                "The proposal generator and workflow must share the same repair repository."
            )

        self.repair_repository = (
            repair_repository
            or generator_repository
            or create_repair_repository(
                settings=self.settings,
                repository_path=RECOVERY_DATA_DIR / "repairs" / "repair_repository.json",
            )
        )

        if proposal_generator is None:
            self.proposal_generator = RepairProposalGenerator(
                output_dir=RECOVERY_DATA_DIR / "repairs",
                repository=self.repair_repository,
            )
        else:
            self.proposal_generator = proposal_generator

            # Attach the selected repository when the injected generator
            # exposes a repository attribute but has not been configured.
            if (
                hasattr(self.proposal_generator, "repository")
                and self.proposal_generator.repository is None
            ):
                self.proposal_generator.repository = self.repair_repository

        self.workflow_repository = (
            workflow_repository
            if workflow_repository is not None
            else create_workflow_repository(settings=self.settings)
        )

        self.notification_service = notification_service

    @property
    def investigation_method(self) -> str:
        """Return the configured investigation provider name."""
        provider = getattr(self.investigator, "provider", None)

        if provider is None:
            return "custom"

        method = getattr(provider, "method", None)

        if isinstance(method, str) and method.strip():
            return method

        return "custom"

    def _save(self, workflow: WorkflowRun) -> None:
        """Persist the latest workflow state."""
        self.workflow_repository.save(workflow)

    def _send_notification(
        self,
        workflow: WorkflowRun,
        method_name: str,
        *args: Any,
    ) -> None:
        """Submit a notification without interrupting workflow execution."""
        if self.notification_service is None:
            return

        notification_results = workflow.stage_results.setdefault(
            "notifications",
            {
                "attempted": 0,
                "submitted": 0,
                "failed": 0,
                "results": [],
                "errors": [],
            },
        )

        notification_results["attempted"] += 1

        try:
            notification_method = getattr(self.notification_service, method_name)
            result = notification_method(*args)

            if not isinstance(result, dict):
                raise TypeError(
                    f"{method_name} must return a dictionary; received {type(result).__name__}."
                )

            notification_results["submitted"] += 1
            notification_results["results"].append(
                {
                    "method": method_name,
                    "notification_id": result.get("notification_id"),
                    "provider": result.get("provider"),
                    "status": result.get("status"),
                    "accepted": result.get("accepted"),
                    "delivered": result.get("delivered"),
                    "message_id": result.get("message_id"),
                }
            )

        except Exception as error:
            notification_results["failed"] += 1
            notification_results["errors"].append(
                {
                    "method": method_name,
                    "error": f"{type(error).__name__}: {error}",
                }
            )

    def run(
        self,
        batch_id: str | None = None,
        simulate_failures: bool = False,
    ) -> WorkflowRun:
        """Execute monitoring, investigation, and proposal generation."""
        workflow = WorkflowRun(batch_id=batch_id or "LATEST")
        self._save(workflow)

        try:
            workflow.transition(WorkflowStatus.RUNNING)
            workflow.current_stage = "DATA_QUALITY_MONITORING"
            self._save(workflow)

            # Capture existing IDs to avoid investigating historical incidents.
            existing_incident_ids = {
                incident["incident_id"] for incident in self.incident_store.get_incidents()
            }

            monitoring_result = self.monitor_runner(
                batch_id=batch_id,
                simulate_failures=simulate_failures,
            )

            actual_batch_id = monitoring_result["batch_id"]
            workflow.batch_id = actual_batch_id
            workflow.stage_results["monitoring"] = monitoring_result
            self._save(workflow)

            # Retrieve only incidents inserted by this monitoring execution.
            all_incidents = self.incident_store.get_incidents()
            new_incidents = [
                incident
                for incident in all_incidents
                if incident["incident_id"] not in existing_incident_ids
            ]

            workflow.incident_ids = [incident["incident_id"] for incident in new_incidents]

            workflow.stage_results["incident_detection"] = {
                "new_incidents": len(new_incidents),
                "incident_ids": workflow.incident_ids,
            }

            # Notify about each newly detected incident.
            for incident in new_incidents:
                self._send_notification(
                    workflow,
                    "notify_incident",
                    incident,
                )

            if not new_incidents:
                workflow.current_stage = "NO_NEW_INCIDENTS"
                workflow.stage_results["investigation"] = {
                    "investigations": 0,
                    "investigation_method": self.investigation_method,
                }
                workflow.stage_results["repair_proposals"] = {
                    "proposals": 0,
                }
                workflow.transition(WorkflowStatus.COMPLETED)
                workflow.current_stage = "COMPLETED"

                self._send_notification(
                    workflow,
                    "notify_workflow_completed",
                    workflow.to_dict(),
                )

                self._save(workflow)
                return workflow

            # Mark incidents as under investigation.
            for incident in new_incidents:
                self.incident_store.update_status(
                    incident["incident_id"],
                    "INVESTIGATING",
                )

            workflow.current_stage = "INCIDENT_INVESTIGATION"
            self._save(workflow)

            investigations = self.investigator.investigate_many(new_incidents)

            investigation_report = self.report_writer.write_report(
                investigations,
                actual_batch_id,
            )

            workflow.investigation_report = str(investigation_report)
            workflow.stage_results["investigation"] = {
                "investigations": len(investigations),
                "investigation_method": self.investigation_method,
                "report": str(investigation_report),
            }
            self._save(workflow)

            workflow.current_stage = "REPAIR_PROPOSAL_GENERATION"
            self._save(workflow)

            proposals, proposals_report = self.proposal_generator.generate_from_report(
                investigation_report
            )

            workflow.proposals_report = str(proposals_report)
            workflow.repair_ids = [proposal.repair_id for proposal in proposals]

            status_counts: dict[str, int] = {}

            for proposal in proposals:
                status = proposal.status.value
                status_counts[status] = status_counts.get(status, 0) + 1

            workflow.stage_results["repair_proposals"] = {
                "total_proposals": len(proposals),
                "status_counts": status_counts,
                "report": str(proposals_report),
                "automatic_approval": False,
                "automatic_application": False,
            }

            # Notify reviewers that each proposal requires approval.
            for proposal in proposals:
                self._send_notification(
                    workflow,
                    "notify_repair_approval_required",
                    proposal,
                )

            if proposals:
                workflow.transition(WorkflowStatus.WAITING_FOR_APPROVAL)
                workflow.current_stage = "WAITING_FOR_APPROVAL"
            else:
                workflow.transition(WorkflowStatus.COMPLETED)
                workflow.current_stage = "COMPLETED"

                self._send_notification(
                    workflow,
                    "notify_workflow_completed",
                    workflow.to_dict(),
                )

            self._save(workflow)
            return workflow

        except Exception as error:
            workflow.error = f"{type(error).__name__}: {error}"
            workflow.current_stage = "FAILED"

            if workflow.status in {
                WorkflowStatus.PENDING,
                WorkflowStatus.RUNNING,
            }:
                workflow.transition(WorkflowStatus.FAILED)

            self._save(workflow)

            # A notification failure must never replace the original workflow error.
            self._send_notification(
                workflow,
                "notify_workflow_failed",
                workflow.to_dict(),
            )
            self._save(workflow)

            raise WorkflowExecutionError(
                f"Recovery workflow {workflow.workflow_id} failed: {error}",
                workflow,
            ) from error
