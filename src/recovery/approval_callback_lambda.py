"""AWS Lambda adapter for authenticated Step Functions approval callbacks."""

import logging
from pathlib import Path
from typing import Any

import boto3

from config.settings import PROJECT_ROOT, Settings, get_settings
from src.orchestration.approval_service import WorkflowApprovalService
from src.recovery.approval_callback_handler import ApprovalCallbackHandler
from src.recovery.task_token_factory import create_task_token_store

logger = logging.getLogger(__name__)


class ApprovalCallbackLambdaError(RuntimeError):
    """Raised when the approval callback Lambda cannot be initialized."""


class ApprovalCallbackLambda:
    """Build and invoke the authenticated approval callback handler."""

    def __init__(
        self,
        callback_handler: ApprovalCallbackHandler | None = None,
        token_store: Any | None = None,
        approval_service: WorkflowApprovalService | None = None,
        stepfunctions_client: Any | None = None,
        settings: Settings | None = None,
        project_root: Path | str | None = None,
    ) -> None:
        if callback_handler is not None:
            self.callback_handler = callback_handler
            return

        resolved_settings = settings or get_settings()

        resolved_token_store = (
            token_store
            if token_store is not None
            else create_task_token_store(settings=resolved_settings)
        )

        resolved_approval_service = approval_service or WorkflowApprovalService(
            project_root=project_root or PROJECT_ROOT
        )

        resolved_stepfunctions_client = stepfunctions_client

        if resolved_stepfunctions_client is None:
            if resolved_settings.app_env != "aws":
                raise ApprovalCallbackLambdaError(
                    "A Step Functions client must be injected in local mode."
                )

            try:
                session = boto3.Session(
                    profile_name=resolved_settings.aws_profile,
                    region_name=resolved_settings.aws_region,
                )
                resolved_stepfunctions_client = session.client("stepfunctions")
            except Exception as error:
                raise ApprovalCallbackLambdaError(
                    "Unable to create the AWS Step Functions client."
                ) from error

        self.callback_handler = ApprovalCallbackHandler(
            token_store=resolved_token_store,
            approval_service=resolved_approval_service,
            stepfunctions_client=resolved_stepfunctions_client,
        )

    def handle(self, event: Any) -> dict[str, Any]:
        """Process an API Gateway approval callback."""
        if not isinstance(event, dict):
            return {
                "statusCode": 400,
                "headers": {"Content-Type": "application/json"},
                "body": '{"status":"REJECTED","error":"Event must be a JSON object."}',
            }

        try:
            return self.callback_handler.handle(event)
        except Exception:
            logger.exception("Unexpected approval callback Lambda failure.")
            return {
                "statusCode": 500,
                "headers": {"Content-Type": "application/json"},
                "body": (
                    '{"status":"ERROR","error":"The approval callback could not be processed."}'
                ),
            }


_default_approval_callback_lambda: ApprovalCallbackLambda | None = None


def lambda_handler(
    event: dict[str, Any],
    context: Any = None,
) -> dict[str, Any]:
    """AWS Lambda-compatible entry point."""
    del context

    global _default_approval_callback_lambda

    if _default_approval_callback_lambda is None:
        _default_approval_callback_lambda = ApprovalCallbackLambda()

    return _default_approval_callback_lambda.handle(event)
