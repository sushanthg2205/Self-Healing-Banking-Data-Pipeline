"""DynamoDB-backed Step Functions task-token store."""

import time
from typing import Any

from botocore.exceptions import ClientError

from src.recovery.task_token_store import (
    DuplicateTaskTokenError,
    TaskTokenStore,
    TaskTokenStoreError,
)


class DynamoDBTaskTokenStore:
    """Persist Step Functions task tokens with atomic DynamoDB operations."""

    ACTIVE_STATUSES = {"PENDING", "PROCESSING"}

    def __init__(self, table: Any) -> None:
        required_methods = ("put_item", "get_item", "update_item", "delete_item")

        for method_name in required_methods:
            if not callable(getattr(table, method_name, None)):
                raise ValueError(f"DynamoDB table must support {method_name}.")

        self.table = table

    @staticmethod
    def _validate_identifier(value: str, field: str) -> str:
        return TaskTokenStore._validate_identifier(value, field)

    @classmethod
    def _record_key(cls, workflow_id: str, repair_id: str) -> dict[str, str]:
        workflow_id = cls._validate_identifier(workflow_id, "workflow_id")
        repair_id = cls._validate_identifier(repair_id, "repair_id")

        return {"token_id": f"{workflow_id}::{repair_id}"}

    @staticmethod
    def _is_conditional_failure(error: ClientError) -> bool:
        return error.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException"

    @staticmethod
    def _raise_store_error(message: str, error: Exception) -> None:
        raise TaskTokenStoreError(message) from error

    def save(
        self,
        workflow_id: str,
        repair_id: str,
        task_token: str,
        expires_at: int,
    ) -> dict[str, Any]:
        """Register a token unless an unexpired active token already exists."""
        key = self._record_key(workflow_id, repair_id)

        if not isinstance(task_token, str) or not task_token.strip():
            raise ValueError("task_token must be a non-empty string.")

        if not isinstance(expires_at, int) or isinstance(expires_at, bool):
            raise ValueError("expires_at must be an integer Unix timestamp.")

        now = int(time.time())

        if expires_at <= now:
            raise ValueError("Task-token expiration must be in the future.")

        record = {
            **key,
            "workflow_id": workflow_id.strip(),
            "repair_id": repair_id.strip(),
            "task_token": task_token,
            "status": "PENDING",
            "expires_at": expires_at,
            "created_at": now,
        }

        try:
            self.table.put_item(
                Item=record,
                ConditionExpression=("attribute_not_exists(#token_id) OR #expires_at <= :now"),
                ExpressionAttributeNames={
                    "#token_id": "token_id",
                    "#expires_at": "expires_at",
                },
                ExpressionAttributeValues={":now": now},
            )
        except ClientError as error:
            if self._is_conditional_failure(error):
                raise DuplicateTaskTokenError(
                    "An active approval token already exists for this repair."
                ) from error

            self._raise_store_error(
                "DynamoDB could not save the approval task token.",
                error,
            )
        except Exception as error:
            self._raise_store_error(
                "DynamoDB could not save the approval task token.",
                error,
            )

        return {
            "workflow_id": record["workflow_id"],
            "repair_id": record["repair_id"],
            "status": record["status"],
            "expires_at": record["expires_at"],
        }

    def _read_record(
        self,
        workflow_id: str,
        repair_id: str,
    ) -> dict[str, Any] | None:
        """Read a token record with strongly consistent reads."""
        key = self._record_key(workflow_id, repair_id)

        try:
            response = self.table.get_item(Key=key, ConsistentRead=True)
        except Exception as error:
            self._raise_store_error(
                "DynamoDB could not retrieve the approval task token.",
                error,
            )

        record = response.get("Item")

        if record is None:
            return None

        if not isinstance(record, dict):
            raise TaskTokenStoreError("DynamoDB returned an invalid token record.")

        if record.get("status") not in self.ACTIVE_STATUSES:
            raise TaskTokenStoreError("DynamoDB returned an invalid token status.")

        expires_at = record.get("expires_at")

        if not isinstance(expires_at, int) or isinstance(expires_at, bool):
            raise TaskTokenStoreError("DynamoDB returned an invalid token expiration.")

        return dict(record)

    def get_status(self, workflow_id: str, repair_id: str) -> str | None:
        """Return token status without exposing the task token."""
        record = self._read_record(workflow_id, repair_id)

        if record is None or record["expires_at"] <= int(time.time()):
            return None

        return record["status"]

    def get(self, workflow_id: str, repair_id: str) -> dict[str, Any] | None:
        """Retrieve an unexpired pending token."""
        record = self._read_record(workflow_id, repair_id)

        if record is None:
            return None

        if record["status"] != "PENDING":
            return None

        if record["expires_at"] <= int(time.time()):
            return None

        return record

    def claim(
        self,
        workflow_id: str,
        repair_id: str,
        claim_id: str,
    ) -> dict[str, Any] | None:
        """Atomically claim a pending, unexpired token."""
        key = self._record_key(workflow_id, repair_id)
        claim_id = self._validate_identifier(claim_id, "claim_id")
        now = int(time.time())

        try:
            response = self.table.update_item(
                Key=key,
                UpdateExpression=(
                    "SET #status = :processing, #claim_id = :claim_id, #claimed_at = :claimed_at"
                ),
                ConditionExpression="#status = :pending AND #expires_at > :now",
                ExpressionAttributeNames={
                    "#status": "status",
                    "#claim_id": "claim_id",
                    "#claimed_at": "claimed_at",
                    "#expires_at": "expires_at",
                },
                ExpressionAttributeValues={
                    ":processing": "PROCESSING",
                    ":pending": "PENDING",
                    ":claim_id": claim_id,
                    ":claimed_at": now,
                    ":now": now,
                },
                ReturnValues="ALL_NEW",
            )
        except ClientError as error:
            if self._is_conditional_failure(error):
                return None

            self._raise_store_error(
                "DynamoDB could not claim the approval task token.",
                error,
            )
        except Exception as error:
            self._raise_store_error(
                "DynamoDB could not claim the approval task token.",
                error,
            )

        record = response.get("Attributes")

        if not isinstance(record, dict):
            raise TaskTokenStoreError("DynamoDB did not return the claimed token.")

        return dict(record)

    def release(
        self,
        workflow_id: str,
        repair_id: str,
        claim_id: str,
    ) -> bool:
        """Release a claim only when the caller still owns it."""
        key = self._record_key(workflow_id, repair_id)
        claim_id = self._validate_identifier(claim_id, "claim_id")

        try:
            self.table.update_item(
                Key=key,
                UpdateExpression=("SET #status = :pending REMOVE #claim_id, #claimed_at"),
                ConditionExpression=("#status = :processing AND #claim_id = :claim_id"),
                ExpressionAttributeNames={
                    "#status": "status",
                    "#claim_id": "claim_id",
                    "#claimed_at": "claimed_at",
                },
                ExpressionAttributeValues={
                    ":pending": "PENDING",
                    ":processing": "PROCESSING",
                    ":claim_id": claim_id,
                },
            )
        except ClientError as error:
            if self._is_conditional_failure(error):
                return False

            self._raise_store_error(
                "DynamoDB could not release the approval token claim.",
                error,
            )
        except Exception as error:
            self._raise_store_error(
                "DynamoDB could not release the approval token claim.",
                error,
            )

        return True

    def complete(
        self,
        workflow_id: str,
        repair_id: str,
        claim_id: str,
    ) -> bool:
        """Delete a token only when the caller owns its processing claim."""
        key = self._record_key(workflow_id, repair_id)
        claim_id = self._validate_identifier(claim_id, "claim_id")

        try:
            self.table.delete_item(
                Key=key,
                ConditionExpression=("#status = :processing AND #claim_id = :claim_id"),
                ExpressionAttributeNames={
                    "#status": "status",
                    "#claim_id": "claim_id",
                },
                ExpressionAttributeValues={
                    ":processing": "PROCESSING",
                    ":claim_id": claim_id,
                },
            )
        except ClientError as error:
            if self._is_conditional_failure(error):
                return False

            self._raise_store_error(
                "DynamoDB could not complete the approval token claim.",
                error,
            )
        except Exception as error:
            self._raise_store_error(
                "DynamoDB could not complete the approval token claim.",
                error,
            )

        return True

    def delete(self, workflow_id: str, repair_id: str) -> bool:
        """Delete a token record for administrative cleanup."""
        key = self._record_key(workflow_id, repair_id)

        try:
            response = self.table.delete_item(
                Key=key,
                ReturnValues="ALL_OLD",
            )
        except Exception as error:
            self._raise_store_error(
                "DynamoDB could not delete the approval task token.",
                error,
            )

        return isinstance(response.get("Attributes"), dict)
