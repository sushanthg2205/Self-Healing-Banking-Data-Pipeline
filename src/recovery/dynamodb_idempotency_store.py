"""DynamoDB-backed idempotency store for concurrent Lambda invocations."""

from datetime import UTC, datetime
from typing import Any

from botocore.exceptions import ClientError

from src.recovery.idempotency_store import (
    DuplicateRequestError,
    IdempotencyStore,
    IdempotencyStoreError,
)


class DynamoDBIdempotencyStore:
    """Persist recovery request states using DynamoDB conditional operations."""

    VALID_STATUSES = IdempotencyStore.VALID_STATUSES

    def __init__(self, table: Any) -> None:
        if not callable(getattr(table, "put_item", None)):
            raise ValueError("DynamoDB table must support put_item.")

        if not callable(getattr(table, "get_item", None)):
            raise ValueError("DynamoDB table must support get_item.")

        if not callable(getattr(table, "update_item", None)):
            raise ValueError("DynamoDB table must support update_item.")

        self.table = table

    @staticmethod
    def _validate_request_id(request_id: str) -> str:
        return IdempotencyStore._validate_request_id(request_id)

    @staticmethod
    def _is_conditional_failure(error: ClientError) -> bool:
        return error.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException"

    def register(self, request_id: str, action: str) -> dict[str, Any]:
        """Atomically register a request only if its ID does not exist."""
        request_id = self._validate_request_id(request_id)

        if not isinstance(action, str) or not action.strip():
            raise ValueError("action must be a non-empty string.")

        now = datetime.now(UTC).isoformat()

        record = {
            "request_id": request_id,
            "action": action.strip(),
            "status": "IN_PROGRESS",
            "created_at": now,
            "updated_at": now,
        }

        try:
            self.table.put_item(
                Item=record,
                ConditionExpression="attribute_not_exists(#request_id)",
                ExpressionAttributeNames={
                    "#request_id": "request_id",
                },
            )
        except ClientError as error:
            if self._is_conditional_failure(error):
                raise DuplicateRequestError(
                    f"Request has already been registered: {request_id}."
                ) from error

            raise IdempotencyStoreError(
                f"DynamoDB could not register request {request_id}."
            ) from error
        except Exception as error:
            raise IdempotencyStoreError(
                f"DynamoDB could not register request {request_id}."
            ) from error

        return dict(record)

    def get(self, request_id: str) -> dict[str, Any] | None:
        """Retrieve a request using a strongly consistent read."""
        request_id = self._validate_request_id(request_id)

        try:
            response = self.table.get_item(
                Key={"request_id": request_id},
                ConsistentRead=True,
            )
        except Exception as error:
            raise IdempotencyStoreError(
                f"DynamoDB could not retrieve request {request_id}."
            ) from error

        record = response.get("Item")

        if record is None:
            return None

        if not isinstance(record, dict):
            raise IdempotencyStoreError(f"DynamoDB returned an invalid record for {request_id}.")

        if record.get("status") not in self.VALID_STATUSES:
            raise IdempotencyStoreError(f"DynamoDB returned an invalid status for {request_id}.")

        return dict(record)

    def update(
        self,
        request_id: str,
        status: str,
        result: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> dict[str, Any]:
        """Update an existing request without creating a missing record."""
        request_id = self._validate_request_id(request_id)

        if status not in self.VALID_STATUSES:
            raise ValueError(f"Unsupported idempotency status: {status!r}.")

        if result is not None and not isinstance(result, dict):
            raise ValueError("result must be a dictionary or None.")

        if error is not None and not isinstance(error, str):
            raise ValueError("error must be a string or None.")

        expression_names = {
            "#status": "status",
            "#updated_at": "updated_at",
            "#request_id": "request_id",
        }
        expression_values = {
            ":status": status,
            ":updated_at": datetime.now(UTC).isoformat(),
        }

        update_parts = [
            "#status = :status",
            "#updated_at = :updated_at",
        ]

        if result is not None:
            expression_names["#result"] = "result"
            expression_values[":result"] = result
            update_parts.append("#result = :result")
        else:
            update_parts.append("REMOVE #result")
            expression_names["#result"] = "result"

        if error is not None:
            expression_names["#error"] = "error"
            expression_values[":error"] = error
            update_parts.append("#error = :error")
        else:
            update_parts.append("REMOVE #error")
            expression_names["#error"] = "error"

        update_expression = "SET " + ", ".join(
            part for part in update_parts if not part.startswith("REMOVE ")
        )

        removals = [part for part in update_parts if part.startswith("REMOVE ")]

        if removals:
            update_expression += " REMOVE " + ", ".join(
                part.replace("REMOVE ", "") for part in removals
            )

        try:
            response = self.table.update_item(
                Key={"request_id": request_id},
                UpdateExpression=update_expression,
                ConditionExpression="attribute_exists(#request_id)",
                ExpressionAttributeNames=expression_names,
                ExpressionAttributeValues=expression_values,
                ReturnValues="ALL_NEW",
            )
        except ClientError as error:
            if self._is_conditional_failure(error):
                raise KeyError(f"Request is not registered: {request_id}.") from error

            raise IdempotencyStoreError(
                f"DynamoDB could not update request {request_id}."
            ) from error
        except Exception as error:
            raise IdempotencyStoreError(
                f"DynamoDB could not update request {request_id}."
            ) from error

        record = response.get("Attributes")

        if not isinstance(record, dict):
            raise IdempotencyStoreError(
                f"DynamoDB did not return the updated request {request_id}."
            )

        return dict(record)
