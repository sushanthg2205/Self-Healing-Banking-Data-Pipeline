"""Register Step Functions callback tokens for human approval."""

import json
import logging
import time
from typing import Any

from src.recovery.task_token_store import (
    DuplicateTaskTokenError,
    TaskTokenStore,
    TaskTokenStoreError,
)

logger = logging.getLogger(__name__)


class TaskTokenRegistrationHandler:
    """Store callback tokens without exposing them in responses or logs."""

    DEFAULT_TTL_SECONDS = 3600
    MIN_TTL_SECONDS = 60
    MAX_TTL_SECONDS = 86400

    def __init__(self, token_store: TaskTokenStore) -> None:
        self.token_store = token_store

    @staticmethod
    def _response(status_code: int, body: dict[str, Any]) -> dict[str, Any]:
        return {
            "statusCode": status_code,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps(body, allow_nan=False),
        }

    def handle(self, event: Any) -> dict[str, Any]:
        """Validate and persist a Step Functions task token."""
        if not isinstance(event, dict):
            return self._response(400, {"status": "REJECTED"})

        workflow_id = event.get("workflow_id")
        repair_id = event.get("repair_id")
        task_token = event.get("task_token")
        ttl_seconds = event.get("ttl_seconds", self.DEFAULT_TTL_SECONDS)

        for field, value in (
            ("workflow_id", workflow_id),
            ("repair_id", repair_id),
            ("task_token", task_token),
        ):
            if not isinstance(value, str) or not value.strip():
                return self._response(
                    400,
                    {
                        "status": "REJECTED",
                        "error": f"{field} must be a non-empty string.",
                    },
                )

            if len(value) > 10000 if field == "task_token" else len(value) > 500:
                return self._response(
                    400,
                    {
                        "status": "REJECTED",
                        "error": f"{field} exceeds the permitted length.",
                    },
                )

        if (
            not isinstance(ttl_seconds, int)
            or isinstance(ttl_seconds, bool)
            or not self.MIN_TTL_SECONDS <= ttl_seconds <= self.MAX_TTL_SECONDS
        ):
            return self._response(
                400,
                {
                    "status": "REJECTED",
                    "error": (
                        f"ttl_seconds must be between {self.MIN_TTL_SECONDS} "
                        f"and {self.MAX_TTL_SECONDS}."
                    ),
                },
            )

        try:
            metadata = self.token_store.save(
                workflow_id=workflow_id,
                repair_id=repair_id,
                task_token=task_token,
                expires_at=int(time.time()) + ttl_seconds,
            )

            return self._response(
                200,
                {
                    "status": "REGISTERED",
                    "workflow_id": metadata["workflow_id"],
                    "repair_id": metadata["repair_id"],
                    "expires_at": metadata["expires_at"],
                },
            )

        except DuplicateTaskTokenError:
            return self._response(
                409,
                {
                    "status": "CONFLICT",
                    "error": "An active approval token already exists.",
                },
            )

        except (ValueError, TaskTokenStoreError) as error:
            logger.warning(
                "Task-token registration failed: %s",
                type(error).__name__,
            )
            return self._response(
                400 if isinstance(error, ValueError) else 500,
                {
                    "status": "ERROR",
                    "error": "Task-token registration failed.",
                },
            )
