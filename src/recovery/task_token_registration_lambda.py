"""AWS Lambda entry point for Step Functions task-token registration."""

import json
import logging
from typing import Any

from config.settings import Settings
from src.recovery.task_token_factory import create_task_token_store
from src.recovery.task_token_registration import TaskTokenRegistrationHandler

logger = logging.getLogger(__name__)


class TaskTokenRegistrationLambdaError(RuntimeError):
    """Raised when a task token cannot be registered."""


class TaskTokenRegistrationLambda:
    """Adapt the registration handler to a Step Functions Lambda task."""

    def __init__(
        self,
        registration_handler: TaskTokenRegistrationHandler | None = None,
        token_store: Any | None = None,
        settings: Settings | None = None,
    ) -> None:
        if registration_handler is not None:
            self.registration_handler = registration_handler
        else:
            resolved_store = (
                token_store
                if token_store is not None
                else create_task_token_store(settings=settings)
            )
            self.registration_handler = TaskTokenRegistrationHandler(token_store=resolved_store)

    def handle(self, event: Any) -> dict[str, Any]:
        """Register a callback token or fail the Step Functions task."""
        response = self.registration_handler.handle(event)

        status_code = response.get("statusCode")

        if status_code != 200:
            logger.error(
                "Task-token registration failed with status code %s.",
                status_code,
            )
            raise TaskTokenRegistrationLambdaError(
                f"Task-token registration failed with status code {status_code}."
            )

        try:
            body = json.loads(response["body"])
        except (KeyError, TypeError, json.JSONDecodeError) as error:
            raise TaskTokenRegistrationLambdaError(
                "Task-token registration returned an invalid response."
            ) from error

        if not isinstance(body, dict) or body.get("status") != "REGISTERED":
            raise TaskTokenRegistrationLambdaError(
                "Task-token registration did not confirm successful registration."
            )

        # The registration handler returns metadata only.
        # Never return or log the actual Step Functions task token.
        return body


_default_registration_lambda: TaskTokenRegistrationLambda | None = None


def lambda_handler(
    event: dict[str, Any],
    context: Any = None,
) -> dict[str, Any]:
    """AWS Lambda-compatible entry point."""
    del context

    global _default_registration_lambda

    if _default_registration_lambda is None:
        _default_registration_lambda = TaskTokenRegistrationLambda()

    return _default_registration_lambda.handle(event)
