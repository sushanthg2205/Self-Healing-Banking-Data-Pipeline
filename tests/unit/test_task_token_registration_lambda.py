"""Tests for the Step Functions task-token registration Lambda adapter."""

import json
from unittest.mock import MagicMock

import pytest

from src.recovery.task_token_registration_lambda import (
    TaskTokenRegistrationLambda,
    TaskTokenRegistrationLambdaError,
)


@pytest.fixture
def registration_handler():
    handler = MagicMock()
    handler.handle.return_value = {
        "statusCode": 200,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(
            {
                "status": "REGISTERED",
                "workflow_id": "WF-100",
                "repair_id": "RP-100",
                "expires_at": 1797921682,
            }
        ),
    }
    return handler


def test_successful_registration_returns_metadata(registration_handler):
    adapter = TaskTokenRegistrationLambda(registration_handler=registration_handler)

    event = {
        "workflow_id": "WF-100",
        "repair_id": "RP-100",
        "task_token": "secret-task-token",
    }

    result = adapter.handle(event)

    assert result["status"] == "REGISTERED"
    assert result["workflow_id"] == "WF-100"
    assert result["repair_id"] == "RP-100"
    assert "task_token" not in result
    assert "secret-task-token" not in json.dumps(result)

    registration_handler.handle.assert_called_once_with(event)


@pytest.mark.parametrize("status_code", [400, 409, 500])
def test_non_success_status_raises_error(registration_handler, status_code):
    registration_handler.handle.return_value = {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps({"status": "ERROR"}),
    }

    adapter = TaskTokenRegistrationLambda(registration_handler=registration_handler)

    with pytest.raises(
        TaskTokenRegistrationLambdaError,
        match="registration failed",
    ):
        adapter.handle(
            {
                "workflow_id": "WF-100",
                "repair_id": "RP-100",
                "task_token": "secret-task-token",
            }
        )


def test_invalid_json_response_raises_error(registration_handler):
    registration_handler.handle.return_value = {
        "statusCode": 200,
        "body": "not-json",
    }

    adapter = TaskTokenRegistrationLambda(registration_handler=registration_handler)

    with pytest.raises(
        TaskTokenRegistrationLambdaError,
        match="invalid response",
    ):
        adapter.handle({})


def test_missing_body_raises_error(registration_handler):
    registration_handler.handle.return_value = {
        "statusCode": 200,
    }

    adapter = TaskTokenRegistrationLambda(registration_handler=registration_handler)

    with pytest.raises(
        TaskTokenRegistrationLambdaError,
        match="invalid response",
    ):
        adapter.handle({})


def test_unexpected_registration_status_raises_error(registration_handler):
    registration_handler.handle.return_value = {
        "statusCode": 200,
        "body": json.dumps({"status": "PENDING"}),
    }

    adapter = TaskTokenRegistrationLambda(registration_handler=registration_handler)

    with pytest.raises(
        TaskTokenRegistrationLambdaError,
        match="did not confirm",
    ):
        adapter.handle({})


def test_registration_handler_exception_is_propagated(registration_handler):
    registration_handler.handle.side_effect = RuntimeError("Storage unavailable")

    adapter = TaskTokenRegistrationLambda(registration_handler=registration_handler)

    with pytest.raises(RuntimeError, match="Storage unavailable"):
        adapter.handle({})


def test_token_store_is_used_to_build_registration_handler():
    token_store = MagicMock()

    adapter = TaskTokenRegistrationLambda(token_store=token_store)

    assert adapter.registration_handler.token_store is token_store
