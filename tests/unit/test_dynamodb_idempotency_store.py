"""Tests for DynamoDB-backed recovery request idempotency."""

from unittest.mock import MagicMock

import pytest
from botocore.exceptions import ClientError

from src.recovery.dynamodb_idempotency_store import (
    DynamoDBIdempotencyStore,
)
from src.recovery.idempotency_store import (
    DuplicateRequestError,
    IdempotencyStoreError,
)


@pytest.fixture
def dynamodb_table():
    return MagicMock()


@pytest.fixture
def store(dynamodb_table):
    return DynamoDBIdempotencyStore(table=dynamodb_table)


def make_client_error(code: str) -> ClientError:
    return ClientError(
        {
            "Error": {
                "Code": code,
                "Message": "Simulated DynamoDB error",
            }
        },
        "DynamoDBOperation",
    )


def test_constructor_accepts_valid_table(dynamodb_table):
    store = DynamoDBIdempotencyStore(table=dynamodb_table)

    assert store.table is dynamodb_table


def test_constructor_rejects_table_without_put_item():
    with pytest.raises(ValueError, match="put_item"):
        DynamoDBIdempotencyStore(table=object())


def test_register_creates_in_progress_request(store, dynamodb_table):
    result = store.register(
        request_id="REQ-10001",
        action="approve_repair",
    )

    assert result["request_id"] == "REQ-10001"
    assert result["action"] == "approve_repair"
    assert result["status"] == "IN_PROGRESS"
    assert result["created_at"]
    assert result["updated_at"]

    dynamodb_table.put_item.assert_called_once()

    arguments = dynamodb_table.put_item.call_args.kwargs

    assert arguments["Item"]["request_id"] == "REQ-10001"
    assert arguments["ConditionExpression"] == ("attribute_not_exists(#request_id)")


def test_register_trims_action(store):
    result = store.register(
        request_id="REQ-10002",
        action="  execute_approved_repairs  ",
    )

    assert result["action"] == "execute_approved_repairs"


def test_register_rejects_duplicate_request(store, dynamodb_table):
    dynamodb_table.put_item.side_effect = make_client_error("ConditionalCheckFailedException")

    with pytest.raises(DuplicateRequestError):
        store.register(
            request_id="REQ-10001",
            action="approve_repair",
        )


def test_register_wraps_other_dynamodb_errors(store, dynamodb_table):
    dynamodb_table.put_item.side_effect = make_client_error("AccessDeniedException")

    with pytest.raises(IdempotencyStoreError):
        store.register(
            request_id="REQ-10001",
            action="approve_repair",
        )


def test_register_rejects_empty_action(store):
    with pytest.raises(ValueError, match="action"):
        store.register(
            request_id="REQ-10001",
            action=" ",
        )


def test_register_rejects_empty_request_id(store):
    with pytest.raises(ValueError):
        store.register(
            request_id="",
            action="approve_repair",
        )


def test_get_returns_existing_request(store, dynamodb_table):
    dynamodb_table.get_item.return_value = {
        "Item": {
            "request_id": "REQ-10001",
            "action": "approve_repair",
            "status": "IN_PROGRESS",
        }
    }

    result = store.get("REQ-10001")

    assert result["request_id"] == "REQ-10001"
    assert result["status"] == "IN_PROGRESS"

    dynamodb_table.get_item.assert_called_once_with(
        Key={"request_id": "REQ-10001"},
        ConsistentRead=True,
    )


def test_get_returns_none_for_missing_request(store, dynamodb_table):
    dynamodb_table.get_item.return_value = {}

    assert store.get("REQ-MISSING") is None


def test_get_rejects_invalid_record_status(store, dynamodb_table):
    dynamodb_table.get_item.return_value = {
        "Item": {
            "request_id": "REQ-10001",
            "status": "UNKNOWN",
        }
    }

    with pytest.raises(IdempotencyStoreError, match="invalid status"):
        store.get("REQ-10001")


def test_get_wraps_dynamodb_errors(store, dynamodb_table):
    dynamodb_table.get_item.side_effect = make_client_error("AccessDeniedException")

    with pytest.raises(IdempotencyStoreError):
        store.get("REQ-10001")


def test_update_marks_request_completed(store, dynamodb_table):
    expected_record = {
        "request_id": "REQ-10001",
        "status": "COMPLETED",
        "result": {"statusCode": 200},
    }

    dynamodb_table.update_item.return_value = {"Attributes": expected_record}

    result = store.update(
        request_id="REQ-10001",
        status="COMPLETED",
        result={"statusCode": 200},
    )

    assert result == expected_record

    arguments = dynamodb_table.update_item.call_args.kwargs

    assert arguments["Key"] == {"request_id": "REQ-10001"}
    assert arguments["ConditionExpression"] == ("attribute_exists(#request_id)")
    assert arguments["ReturnValues"] == "ALL_NEW"
    assert "#result = :result" in arguments["UpdateExpression"]


def test_update_marks_request_failed(store, dynamodb_table):
    dynamodb_table.update_item.return_value = {
        "Attributes": {
            "request_id": "REQ-10001",
            "status": "FAILED",
            "error": "Simulated failure",
        }
    }

    result = store.update(
        request_id="REQ-10001",
        status="FAILED",
        error="Simulated failure",
    )

    assert result["status"] == "FAILED"
    assert result["error"] == "Simulated failure"


def test_update_rejects_unknown_status(store):
    with pytest.raises(ValueError, match="Unsupported"):
        store.update(
            request_id="REQ-10001",
            status="UNKNOWN",
        )


def test_update_rejects_non_dictionary_result(store):
    with pytest.raises(ValueError, match="result"):
        store.update(
            request_id="REQ-10001",
            status="COMPLETED",
            result="invalid",
        )


def test_update_rejects_non_string_error(store):
    with pytest.raises(ValueError, match="error"):
        store.update(
            request_id="REQ-10001",
            status="FAILED",
            error=123,
        )


def test_update_rejects_missing_request(store, dynamodb_table):
    dynamodb_table.update_item.side_effect = make_client_error("ConditionalCheckFailedException")

    with pytest.raises(KeyError, match="not registered"):
        store.update(
            request_id="REQ-MISSING",
            status="COMPLETED",
        )


def test_update_wraps_other_dynamodb_errors(store, dynamodb_table):
    dynamodb_table.update_item.side_effect = make_client_error("AccessDeniedException")

    with pytest.raises(IdempotencyStoreError):
        store.update(
            request_id="REQ-10001",
            status="COMPLETED",
        )


def test_update_requires_returned_attributes(store, dynamodb_table):
    dynamodb_table.update_item.return_value = {}

    with pytest.raises(IdempotencyStoreError, match="did not return"):
        store.update(
            request_id="REQ-10001",
            status="COMPLETED",
        )
