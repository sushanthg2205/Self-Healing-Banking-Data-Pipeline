"""Tests for the DynamoDB-backed Step Functions task-token store."""

import time
from unittest.mock import MagicMock

import pytest
from botocore.exceptions import ClientError

from src.recovery.dynamodb_task_token_store import DynamoDBTaskTokenStore
from src.recovery.task_token_store import (
    DuplicateTaskTokenError,
    TaskTokenStoreError,
)


@pytest.fixture
def table():
    return MagicMock()


@pytest.fixture
def store(table):
    return DynamoDBTaskTokenStore(table)


@pytest.fixture
def token_record():
    return {
        "token_id": "WF-100::RP-100",
        "workflow_id": "WF-100",
        "repair_id": "RP-100",
        "task_token": "secret-task-token",
        "status": "PENDING",
        "expires_at": int(time.time()) + 3600,
        "created_at": int(time.time()),
    }


def conditional_error():
    return ClientError(
        {
            "Error": {
                "Code": "ConditionalCheckFailedException",
                "Message": "Condition failed",
            }
        },
        "DynamoDB operation",
    )


def test_constructor_requires_dynamodb_methods():
    with pytest.raises(ValueError):
        DynamoDBTaskTokenStore(object())


def test_save_registers_pending_token(store, table):
    result = store.save(
        "WF-100",
        "RP-100",
        "secret-task-token",
        int(time.time()) + 300,
    )

    assert result["status"] == "PENDING"
    assert result["workflow_id"] == "WF-100"
    assert result["repair_id"] == "RP-100"
    assert "task_token" not in result

    kwargs = table.put_item.call_args.kwargs
    assert kwargs["Item"]["task_token"] == "secret-task-token"
    assert kwargs["Item"]["token_id"] == "WF-100::RP-100"
    assert "attribute_not_exists" in kwargs["ConditionExpression"]


def test_save_rejects_duplicate_active_token(store, table):
    table.put_item.side_effect = conditional_error()

    with pytest.raises(DuplicateTaskTokenError):
        store.save(
            "WF-100",
            "RP-100",
            "secret-task-token",
            int(time.time()) + 300,
        )


@pytest.mark.parametrize(
    "workflow_id,repair_id,task_token,expires_at",
    [
        ("", "RP-100", "token", int(time.time()) + 300),
        ("WF-100", "", "token", int(time.time()) + 300),
        ("WF-100", "RP-100", "", int(time.time()) + 300),
        ("WF-100", "RP-100", "token", int(time.time()) - 1),
        ("WF-100", "RP-100", "token", True),
    ],
)
def test_save_rejects_invalid_values(
    store,
    workflow_id,
    repair_id,
    task_token,
    expires_at,
):
    with pytest.raises(ValueError):
        store.save(workflow_id, repair_id, task_token, expires_at)


def test_get_returns_pending_token(store, table, token_record):
    table.get_item.return_value = {"Item": token_record}

    result = store.get("WF-100", "RP-100")

    assert result["task_token"] == "secret-task-token"
    assert result["status"] == "PENDING"
    table.get_item.assert_called_once_with(
        Key={"token_id": "WF-100::RP-100"},
        ConsistentRead=True,
    )


def test_get_returns_none_for_processing_token(store, table, token_record):
    token_record["status"] = "PROCESSING"
    table.get_item.return_value = {"Item": token_record}

    assert store.get("WF-100", "RP-100") is None


def test_get_returns_none_for_missing_token(store, table):
    table.get_item.return_value = {}

    assert store.get("WF-100", "RP-100") is None


def test_get_returns_none_for_expired_token(store, table, token_record):
    token_record["expires_at"] = int(time.time()) - 1
    table.get_item.return_value = {"Item": token_record}

    assert store.get("WF-100", "RP-100") is None


def test_get_status_does_not_expose_task_token(store, table, token_record):
    table.get_item.return_value = {"Item": token_record}

    assert store.get_status("WF-100", "RP-100") == "PENDING"


def test_get_status_returns_processing(store, table, token_record):
    token_record["status"] = "PROCESSING"
    table.get_item.return_value = {"Item": token_record}

    assert store.get_status("WF-100", "RP-100") == "PROCESSING"


def test_get_status_returns_none_for_missing_token(store, table):
    table.get_item.return_value = {}

    assert store.get_status("WF-100", "RP-100") is None


def test_claim_updates_pending_token(store, table, token_record):
    claimed_record = {
        **token_record,
        "status": "PROCESSING",
        "claim_id": "callback-001",
    }
    table.update_item.return_value = {"Attributes": claimed_record}

    result = store.claim("WF-100", "RP-100", "callback-001")

    assert result["status"] == "PROCESSING"
    assert result["claim_id"] == "callback-001"

    kwargs = table.update_item.call_args.kwargs
    assert kwargs["ConditionExpression"] == ("#status = :pending AND #expires_at > :now")
    assert kwargs["ReturnValues"] == "ALL_NEW"


def test_second_claim_is_rejected(store, table):
    table.update_item.side_effect = conditional_error()

    result = store.claim("WF-100", "RP-100", "callback-002")

    assert result is None


def test_claim_requires_valid_claim_id(store):
    with pytest.raises(ValueError):
        store.claim("WF-100", "RP-100", "")


def test_release_uses_claim_condition(store, table):
    result = store.release("WF-100", "RP-100", "callback-001")

    assert result is True

    kwargs = table.update_item.call_args.kwargs
    assert "#claim_id = :claim_id" in kwargs["ConditionExpression"]
    assert "REMOVE #claim_id, #claimed_at" in kwargs["UpdateExpression"]


def test_wrong_claim_cannot_release(store, table):
    table.update_item.side_effect = conditional_error()

    assert store.release("WF-100", "RP-100", "wrong-claim") is False


def test_complete_deletes_claimed_token(store, table):
    result = store.complete("WF-100", "RP-100", "callback-001")

    assert result is True

    kwargs = table.delete_item.call_args.kwargs
    assert kwargs["Key"] == {"token_id": "WF-100::RP-100"}
    assert "#claim_id = :claim_id" in kwargs["ConditionExpression"]


def test_wrong_claim_cannot_complete(store, table):
    table.delete_item.side_effect = conditional_error()

    assert store.complete("WF-100", "RP-100", "wrong-claim") is False


def test_delete_returns_true_when_record_existed(store, table):
    table.delete_item.return_value = {"Attributes": {"token_id": "WF-100::RP-100"}}

    assert store.delete("WF-100", "RP-100") is True


def test_delete_returns_false_when_record_did_not_exist(store, table):
    table.delete_item.return_value = {}

    assert store.delete("WF-100", "RP-100") is False


def test_dynamodb_read_failure_is_wrapped(store, table):
    table.get_item.side_effect = RuntimeError("connection failure")

    with pytest.raises(TaskTokenStoreError):
        store.get_status("WF-100", "RP-100")


def test_dynamodb_claim_failure_is_wrapped(store, table):
    table.update_item.side_effect = RuntimeError("connection failure")

    with pytest.raises(TaskTokenStoreError):
        store.claim("WF-100", "RP-100", "callback-001")
