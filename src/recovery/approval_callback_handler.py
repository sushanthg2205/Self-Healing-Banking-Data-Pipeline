"""Process authenticated human decisions and resume Step Functions tasks."""

import json
import logging
from typing import Any
from uuid import uuid4

from src.code_repair.models import RepairStatus
from src.orchestration.approval_service import WorkflowApprovalService
from src.recovery.approval_event_validator import (
    ApprovalEventValidationError,
    ApprovalEventValidator,
)
from src.recovery.task_token_store import (
    TaskTokenStore,
    TaskTokenStoreError,
)

logger = logging.getLogger(__name__)


class ApprovalCallbackHandler:
    """Handle authenticated approval decisions from API Gateway."""

    def __init__(
        self,
        token_store: TaskTokenStore,
        approval_service: WorkflowApprovalService,
        stepfunctions_client: Any,
    ) -> None:
        self.token_store = token_store
        self.approval_service = approval_service
        self.stepfunctions_client = stepfunctions_client

    @staticmethod
    def _response(status_code: int, body: dict[str, Any]) -> dict[str, Any]:
        return {
            "statusCode": status_code,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps(body, allow_nan=False),
        }

    def _ensure_approved(
        self,
        workflow_id: str,
        repair_id: str,
        actor: str,
        reason: str,
    ) -> Any:
        """Approve a validated proposal or recognize the same completed approval."""
        proposal = self.approval_service.recovery_service.get_proposal(repair_id)

        if proposal.status == RepairStatus.VALIDATED:
            return self.approval_service.approve_proposal(
                workflow_id=workflow_id,
                repair_id=repair_id,
                actor=actor,
                reason=reason,
            )

        if (
            proposal.status == RepairStatus.APPROVED
            and proposal.approved_by == actor
            and proposal.approval_reason == reason
        ):
            return proposal

        raise RuntimeError(f"Repair {repair_id} is not eligible for this approval callback.")

    def handle(self, event: Any) -> dict[str, Any]:
        """Process a human decision using an exclusive token claim."""
        try:
            decision = ApprovalEventValidator.validate(event)
        except ApprovalEventValidationError as error:
            return self._response(
                400,
                {"status": "REJECTED", "error": str(error)},
            )

        workflow_id = decision["workflow_id"]
        repair_id = decision["repair_id"]
        actor = decision["actor"]
        reason = decision["reason"]
        approval_decision = decision["decision"]

        try:
            token_status = self.token_store.get_status(
                workflow_id,
                repair_id,
            )

            if token_status is None:
                return self._response(
                    404,
                    {
                        "status": "NOT_FOUND",
                        "error": "No active approval request was found.",
                    },
                )

            if token_status == "PROCESSING":
                return self._response(
                    409,
                    {
                        "status": "CONFLICT",
                        "error": "This approval request is already being processed.",
                    },
                )

            claim_id = str(uuid4())
            token_record = self.token_store.claim(
                workflow_id,
                repair_id,
                claim_id,
            )

        except (TaskTokenStoreError, ValueError):
            logger.exception("Unable to claim approval task token.")
            return self._response(
                500,
                {"status": "ERROR", "error": "Unable to claim approval request."},
            )

        if token_record is None:
            return self._response(
                409,
                {
                    "status": "CONFLICT",
                    "error": "This approval request is already being processed.",
                },
            )

        task_token = token_record["task_token"]

        try:
            if approval_decision == "APPROVED":
                proposal = self._ensure_approved(
                    workflow_id=workflow_id,
                    repair_id=repair_id,
                    actor=actor,
                    reason=reason,
                )

                output = {
                    "status": "APPROVED",
                    "workflow_id": workflow_id,
                    "repair_id": repair_id,
                    "approved_by": actor,
                    "approval_reason": reason,
                    "repair_status": proposal.status.value,
                }

                self.stepfunctions_client.send_task_success(
                    taskToken=task_token,
                    output=json.dumps(output, allow_nan=False),
                )

            else:
                self.stepfunctions_client.send_task_failure(
                    taskToken=task_token,
                    error="HumanApprovalRejected",
                    cause=json.dumps(
                        {
                            "workflow_id": workflow_id,
                            "repair_id": repair_id,
                            "rejected_by": actor,
                            "reason": reason,
                        },
                        allow_nan=False,
                    ),
                )

        except Exception as error:
            try:
                released = self.token_store.release(
                    workflow_id,
                    repair_id,
                    claim_id,
                )

                if not released:
                    logger.error("Unable to release failed approval callback claim.")

            except (TaskTokenStoreError, ValueError):
                logger.exception("Failed to release approval callback claim.")

            logger.warning(
                "Approval callback processing failed: %s",
                type(error).__name__,
            )

            return self._response(
                502,
                {
                    "status": "ERROR",
                    "error": "The approval callback could not be completed.",
                },
            )

        try:
            completed = self.token_store.complete(
                workflow_id,
                repair_id,
                claim_id,
            )

            if not completed:
                logger.error("Step Functions accepted callback but token completion failed.")

        except (TaskTokenStoreError, ValueError):
            logger.exception("Step Functions accepted callback but token cleanup failed.")

        return self._response(
            200,
            {
                "status": approval_decision,
                "workflow_id": workflow_id,
                "repair_id": repair_id,
            },
        )
