"""Local-first AWS Lambda entry point for controlled banking recovery."""

import json
import logging
from typing import Any

from config.settings import Settings
from src.orchestration.approval_service import (
    WorkflowApprovalError,
    WorkflowApprovalService,
)
from src.recovery.event_validator import (
    RecoveryEventValidationError,
    RecoveryEventValidator,
)
from src.recovery.idempotency_factory import create_idempotency_store
from src.recovery.idempotency_store import (
    DuplicateRequestError,
    IdempotencyStoreError,
)

logger = logging.getLogger(__name__)


class RecoveryLambdaHandler:
    """Handle validated recovery requests with environment-aware idempotency."""

    def __init__(
        self,
        approval_service: WorkflowApprovalService | None = None,
        idempotency_store: Any | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.approval_service = (
            approval_service if approval_service is not None else WorkflowApprovalService()
        )

        self.idempotency_store = (
            idempotency_store
            if idempotency_store is not None
            else create_idempotency_store(settings=settings)
        )

    @staticmethod
    def _response(
        status_code: int,
        body: dict[str, Any],
    ) -> dict[str, Any]:
        """Build an API Gateway-compatible response."""
        return {
            "statusCode": status_code,
            "headers": {
                "Content-Type": "application/json",
            },
            "body": json.dumps(
                body,
                default=str,
                allow_nan=False,
            ),
        }

    @staticmethod
    def _serialize_result(result: Any) -> dict[str, Any]:
        """Convert service results into JSON-compatible dictionaries."""
        if hasattr(result, "to_dict"):
            result = result.to_dict()

        if not isinstance(result, dict):
            raise TypeError(
                "Recovery service must return a dictionary or an object with to_dict()."
            )

        serialized = json.loads(
            json.dumps(
                result,
                default=str,
                allow_nan=False,
            )
        )

        return serialized

    def _execute_action(
        self,
        event: dict[str, str],
    ) -> dict[str, Any]:
        """Execute one supported recovery action."""
        action = event["action"]
        workflow_id = event["workflow_id"]
        actor = event["actor"]

        if action == "approve_repair":
            result = self.approval_service.approve_proposal(
                workflow_id=workflow_id,
                repair_id=event["repair_id"],
                actor=actor,
                reason=event["reason"],
            )

            return {
                "action": action,
                "workflow_id": workflow_id,
                "repair_id": event["repair_id"],
                "result": self._serialize_result(result),
            }

        if action == "execute_approved_repairs":
            result = self.approval_service.execute_approved_repairs(
                workflow_id=workflow_id,
                actor=actor,
            )

            return {
                "action": action,
                "workflow_id": workflow_id,
                "result": self._serialize_result(result),
            }

        raise RecoveryEventValidationError(f"Unsupported recovery action: {action!r}.")

    def handle(self, raw_event: Any) -> dict[str, Any]:
        """Validate, register, and process a recovery request."""
        try:
            event = RecoveryEventValidator.validate(raw_event)
        except RecoveryEventValidationError as error:
            return self._response(
                400,
                {
                    "status": "REJECTED",
                    "error": str(error),
                },
            )

        request_id = event["request_id"]

        try:
            self.idempotency_store.register(
                request_id=request_id,
                action=event["action"],
            )

        except DuplicateRequestError:
            try:
                existing = self.idempotency_store.get(request_id)
            except IdempotencyStoreError:
                logger.exception(
                    "Unable to retrieve duplicate request %s.",
                    request_id,
                )
                return self._response(
                    500,
                    {
                        "status": "ERROR",
                        "request_id": request_id,
                        "error": "Unable to retrieve request history.",
                    },
                )

            if existing is None:
                return self._response(
                    409,
                    {
                        "status": "CONFLICT",
                        "request_id": request_id,
                        "error": "Request is already registered.",
                    },
                )

            status = existing["status"]

            if status == "COMPLETED":
                return self._response(
                    200,
                    {
                        "status": "COMPLETED",
                        "request_id": request_id,
                        "duplicate": True,
                        "result": existing.get("result"),
                    },
                )

            if status == "IN_PROGRESS":
                return self._response(
                    409,
                    {
                        "status": "IN_PROGRESS",
                        "request_id": request_id,
                        "duplicate": True,
                        "error": "Request is already being processed.",
                    },
                )

            return self._response(
                409,
                {
                    "status": "FAILED",
                    "request_id": request_id,
                    "duplicate": True,
                    "error": (
                        "This request previously failed. "
                        "Investigate before submitting a new request ID."
                    ),
                },
            )

        except (IdempotencyStoreError, ValueError) as error:
            logger.exception("Unable to register recovery request.")
            return self._response(
                500,
                {
                    "status": "ERROR",
                    "request_id": request_id,
                    "error": str(error),
                },
            )

        try:
            result = self._execute_action(event)

            self.idempotency_store.update(
                request_id=request_id,
                status="COMPLETED",
                result=result,
            )

            return self._response(
                200,
                {
                    "status": "COMPLETED",
                    "request_id": request_id,
                    "duplicate": False,
                    "result": result,
                },
            )

        except WorkflowApprovalError as error:
            logger.warning(
                "Recovery approval operation rejected for %s: %s",
                request_id,
                error,
            )

            self._mark_failed(request_id, str(error))

            return self._response(
                409,
                {
                    "status": "REJECTED",
                    "request_id": request_id,
                    "error": str(error),
                },
            )

        except Exception:
            logger.exception(
                "Unexpected recovery handler failure for %s.",
                request_id,
            )

            self._mark_failed(
                request_id,
                "Unexpected recovery handler failure.",
            )

            return self._response(
                500,
                {
                    "status": "FAILED",
                    "request_id": request_id,
                    "error": "Recovery operation failed. Investigate request history.",
                },
            )

    def _mark_failed(self, request_id: str, error: str) -> None:
        """Persist a failed state without automatically retrying."""
        try:
            self.idempotency_store.update(
                request_id=request_id,
                status="FAILED",
                error=error,
            )
        except (IdempotencyStoreError, KeyError):
            logger.exception(
                "Unable to persist failed request state for %s.",
                request_id,
            )


_default_handler: RecoveryLambdaHandler | None = None


def lambda_handler(
    event: dict[str, Any],
    context: Any = None,
) -> dict[str, Any]:
    """AWS Lambda-compatible entry point."""
    del context

    global _default_handler

    if _default_handler is None:
        _default_handler = RecoveryLambdaHandler()

    return _default_handler.handle(event)
