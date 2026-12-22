"""Manage human approval and controlled execution of workflow repairs."""

from pathlib import Path
from typing import Any

from config.settings import Settings
from src.code_repair.models import RepairStatus
from src.code_repair.recovery_service import RepairRecoveryService
from src.code_repair.repair_repository import RepairRepository
from src.code_repair.repair_repository_factory import create_repair_repository
from src.orchestration.models import WorkflowRun, WorkflowStatus
from src.orchestration.workflow_repository import WorkflowRepository
from src.orchestration.workflow_repository_factory import create_workflow_repository


class WorkflowApprovalError(RuntimeError):
    """Raised when workflow approval or execution cannot proceed."""

    def __init__(self, message: str, workflow: WorkflowRun | None = None) -> None:
        super().__init__(message)
        self.workflow = workflow


class WorkflowApprovalService:
    """Coordinate human approval and verified repair execution."""

    def __init__(
        self,
        project_root: Path | str | None = None,
        workflow_repository: WorkflowRepository | None = None,
        repair_repository: RepairRepository | None = None,
        recovery_service: RepairRecoveryService | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or Settings.from_env()

        self.project_root = (
            Path(project_root).resolve() if project_root is not None else Path.cwd().resolve()
        )

        self.workflow_repository = (
            workflow_repository
            if workflow_repository is not None
            else create_workflow_repository(settings=self.settings)
        )

        # Prefer the repository already used by an injected recovery service.
        recovery_repository = (
            getattr(recovery_service, "repository", None) if recovery_service is not None else None
        )

        if (
            repair_repository is not None
            and recovery_repository is not None
            and repair_repository is not recovery_repository
        ):
            raise ValueError(
                "The approval service and recovery service must share the same repair repository."
            )

        self.repair_repository = (
            repair_repository
            or recovery_repository
            or create_repair_repository(settings=self.settings)
        )

        self.recovery_service = (
            recovery_service
            if recovery_service is not None
            else RepairRecoveryService(
                project_root=self.project_root,
                repository=self.repair_repository,
                settings=self.settings,
            )
        )

    def _save(self, workflow: WorkflowRun) -> None:
        """Persist the latest workflow state."""
        self.workflow_repository.save(workflow)

    def get_workflow(self, workflow_id: str) -> WorkflowRun:
        """Load and reconstruct a persisted workflow."""
        record = self.workflow_repository.get(workflow_id)

        if record is None:
            raise KeyError(f"Workflow not found: {workflow_id}")

        payload = dict(record)
        payload["status"] = WorkflowStatus(payload["status"])

        try:
            return WorkflowRun(**payload)
        except (TypeError, ValueError) as error:
            raise WorkflowApprovalError(
                f"Unable to reconstruct workflow {workflow_id}: {error}"
            ) from error

    def list_waiting_workflows(self) -> list[dict[str, Any]]:
        """List workflows currently waiting for human approval."""
        return self.workflow_repository.list_all(status=WorkflowStatus.WAITING_FOR_APPROVAL.value)

    def _require_waiting_workflow(self, workflow_id: str) -> WorkflowRun:
        """Load a workflow and require its approval-waiting state."""
        workflow = self.get_workflow(workflow_id)

        if workflow.status != WorkflowStatus.WAITING_FOR_APPROVAL:
            raise WorkflowApprovalError(
                f"Workflow {workflow_id} must be WAITING_FOR_APPROVAL; "
                f"current status is {workflow.status.value}.",
                workflow,
            )

        return workflow

    @staticmethod
    def _require_workflow_membership(
        workflow: WorkflowRun,
        repair_id: str,
    ) -> None:
        """Ensure the repair belongs to the specified workflow."""
        if repair_id not in workflow.repair_ids:
            raise WorkflowApprovalError(
                f"Repair {repair_id} does not belong to workflow {workflow.workflow_id}.",
                workflow,
            )

    def approve_proposal(
        self,
        workflow_id: str,
        repair_id: str,
        actor: str,
        reason: str,
    ):
        """Approve one validated repair without applying its source-code patch."""
        workflow = self._require_waiting_workflow(workflow_id)

        self._require_workflow_membership(workflow, repair_id)

        proposal = self.recovery_service.get_proposal(repair_id)

        if proposal.status != RepairStatus.VALIDATED:
            raise WorkflowApprovalError(
                f"Only VALIDATED proposals can be approved; "
                f"{repair_id} is {proposal.status.value}.",
                workflow,
            )

        approved_proposal = self.recovery_service.approve(
            repair_id=repair_id,
            actor=actor,
            reason=reason,
        )

        approval_results = workflow.stage_results.setdefault("approvals", {})
        approval_results[repair_id] = {
            "status": approved_proposal.status.value,
            "approved_by": approved_proposal.approved_by,
            "approved_at": approved_proposal.approved_at,
            "reason": approved_proposal.approval_reason,
        }

        workflow.current_stage = "WAITING_FOR_APPROVAL"
        self._save(workflow)

        return approved_proposal

    def execute_approved_repairs(
        self,
        workflow_id: str,
        actor: str,
        test_paths: list[str] | None = None,
    ) -> WorkflowRun:
        """Apply approved repairs, verify them, and update workflow state."""
        workflow = self._require_waiting_workflow(workflow_id)

        approved_repairs = []

        for repair_id in workflow.repair_ids:
            proposal = self.recovery_service.get_proposal(repair_id)

            if proposal.status == RepairStatus.APPROVED:
                approved_repairs.append(repair_id)

        if not approved_repairs:
            raise WorkflowApprovalError(
                "No approved repairs are available for execution.",
                workflow,
            )

        workflow.transition(WorkflowStatus.RUNNING)
        workflow.current_stage = "APPLYING_APPROVED_REPAIRS"

        execution_results = workflow.stage_results.setdefault(
            "repair_execution",
            {},
        )
        self._save(workflow)

        for repair_id in approved_repairs:
            try:
                applied_proposal = self.recovery_service.apply(
                    repair_id=repair_id,
                    actor=actor,
                )

                execution_results[repair_id] = {
                    "apply_status": applied_proposal.status.value,
                    "applied_by": applied_proposal.applied_by,
                    "applied_at": applied_proposal.applied_at,
                }

                workflow.current_stage = "POST_REPAIR_VERIFICATION"
                self._save(workflow)

                verification = self.recovery_service.verify(
                    repair_id=repair_id,
                    actor=actor,
                    test_paths=test_paths,
                )

                execution_results[repair_id]["verification"] = verification.to_dict()
                self._save(workflow)

                if verification.status != "PASSED":
                    workflow.error = (
                        f"Repair {repair_id} failed verification: "
                        f"{verification.status}. "
                        f"Rollback attempted: {verification.rollback_attempted}. "
                        f"Rollback succeeded: {verification.rollback_succeeded}."
                    )
                    workflow.current_stage = "REPAIR_VERIFICATION_FAILED"
                    workflow.transition(WorkflowStatus.FAILED)
                    self._save(workflow)
                    return workflow

            except Exception as error:
                workflow.error = f"{type(error).__name__}: {error}"
                workflow.current_stage = "REPAIR_EXECUTION_FAILED"
                workflow.transition(WorkflowStatus.FAILED)
                self._save(workflow)

                raise WorkflowApprovalError(
                    f"Repair execution failed for {repair_id}: {error}",
                    workflow,
                ) from error

        # Reload every proposal to evaluate the complete workflow.
        all_proposals = [
            self.recovery_service.get_proposal(repair_id) for repair_id in workflow.repair_ids
        ]

        rolled_back = [
            proposal.repair_id
            for proposal in all_proposals
            if proposal.status == RepairStatus.ROLLED_BACK
        ]

        if rolled_back:
            workflow.error = "One or more repairs were rolled back: " + ", ".join(rolled_back)
            workflow.current_stage = "REPAIR_ROLLED_BACK"
            workflow.transition(WorkflowStatus.FAILED)
            self._save(workflow)
            return workflow

        all_verified = all(
            proposal.status == RepairStatus.APPLIED
            and proposal.verification is not None
            and proposal.verification.status == "PASSED"
            for proposal in all_proposals
        )

        if all_verified:
            workflow.transition(WorkflowStatus.COMPLETED)
            workflow.current_stage = "COMPLETED"
        else:
            # Proposals that have not yet been approved remain pending.
            workflow.transition(WorkflowStatus.WAITING_FOR_APPROVAL)
            workflow.current_stage = "WAITING_FOR_APPROVAL"

        self._save(workflow)
        return workflow
