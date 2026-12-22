"""Tests for the authenticated approval callback Lambda adapter."""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from src.recovery.approval_callback_lambda import (
    ApprovalCallbackLambda,
    ApprovalCallbackLambdaError,
    lambda_handler,
)


@pytest.fixture
def local_settings():
    """Return local application settings."""
    return SimpleNamespace(
        app_env="local",
        aws_profile=None,
        aws_region="ap-south-1",
    )


@pytest.fixture
def callback_handler():
    """Return a mocked callback handler."""
    handler = MagicMock()
    handler.handle.return_value = {
        "statusCode": 200,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(
            {
                "status": "APPROVED",
                "workflow_id": "WF-100",
                "repair_id": "RP-100",
            }
        ),
    }
    return handler


def test_injected_callback_handler_is_used(callback_handler):
    """An injected handler should bypass dependency construction."""
    adapter = ApprovalCallbackLambda(callback_handler=callback_handler)

    event = {"requestContext": {"authorizer": {"jwt": {"claims": {}}}}}
    result = adapter.handle(event)

    assert result["statusCode"] == 200
    callback_handler.handle.assert_called_once_with(event)


def test_local_mode_requires_injected_stepfunctions_client(local_settings):
    """Local mode must not silently create a real AWS client."""
    with pytest.raises(
        ApprovalCallbackLambdaError,
        match="must be injected in local mode",
    ):
        ApprovalCallbackLambda(
            settings=local_settings,
            token_store=MagicMock(),
            approval_service=MagicMock(),
        )


def test_local_mode_builds_callback_handler_with_injected_dependencies(
    local_settings,
):
    """The adapter should connect the supplied local dependencies."""
    token_store = MagicMock()
    approval_service = MagicMock()
    stepfunctions_client = MagicMock()

    adapter = ApprovalCallbackLambda(
        token_store=token_store,
        approval_service=approval_service,
        stepfunctions_client=stepfunctions_client,
        settings=local_settings,
    )

    assert adapter.callback_handler.token_store is token_store
    assert adapter.callback_handler.approval_service is approval_service
    assert adapter.callback_handler.stepfunctions_client is stepfunctions_client


def test_local_mode_creates_token_store_when_not_injected(local_settings):
    """The local token-store factory should be used by default."""
    token_store = MagicMock()
    stepfunctions_client = MagicMock()

    with patch(
        "src.recovery.approval_callback_lambda.create_task_token_store",
        return_value=token_store,
    ) as store_factory:
        adapter = ApprovalCallbackLambda(
            stepfunctions_client=stepfunctions_client,
            settings=local_settings,
        )

    store_factory.assert_called_once_with(settings=local_settings)
    assert adapter.callback_handler.token_store is token_store


def test_local_mode_creates_approval_service_when_not_injected(
    local_settings,
    tmp_path: Path,
):
    """The adapter should construct the existing approval service."""
    token_store = MagicMock()
    stepfunctions_client = MagicMock()

    with patch("src.recovery.approval_callback_lambda.WorkflowApprovalService") as service_factory:
        service = service_factory.return_value

        adapter = ApprovalCallbackLambda(
            token_store=token_store,
            stepfunctions_client=stepfunctions_client,
            settings=local_settings,
            project_root=tmp_path,
        )

    service_factory.assert_called_once_with(project_root=tmp_path)
    assert adapter.callback_handler.approval_service is service


def test_aws_mode_creates_stepfunctions_client():
    """AWS mode should create a regional Step Functions client."""
    settings = SimpleNamespace(
        app_env="aws",
        aws_profile=None,
        aws_region="ap-south-1",
    )
    token_store = MagicMock()
    approval_service = MagicMock()
    session = MagicMock()
    stepfunctions_client = MagicMock()
    session.client.return_value = stepfunctions_client

    with patch(
        "src.recovery.approval_callback_lambda.boto3.Session",
        return_value=session,
    ) as session_factory:
        adapter = ApprovalCallbackLambda(
            token_store=token_store,
            approval_service=approval_service,
            settings=settings,
        )

    session_factory.assert_called_once_with(
        profile_name=None,
        region_name="ap-south-1",
    )
    session.client.assert_called_once_with("stepfunctions")
    assert adapter.callback_handler.stepfunctions_client is stepfunctions_client


def test_aws_client_creation_error_is_wrapped():
    """AWS client initialization errors should have a safe message."""
    settings = SimpleNamespace(
        app_env="aws",
        aws_profile=None,
        aws_region="ap-south-1",
    )

    with (
        patch(
            "src.recovery.approval_callback_lambda.boto3.Session",
            side_effect=RuntimeError("credentials failure"),
        ),
        pytest.raises(
            ApprovalCallbackLambdaError,
            match="Unable to create the AWS Step Functions client",
        ),
    ):
        ApprovalCallbackLambda(
            token_store=MagicMock(),
            approval_service=MagicMock(),
            settings=settings,
        )


def test_non_dictionary_event_returns_bad_request(callback_handler):
    """Invalid event types should return HTTP 400."""
    adapter = ApprovalCallbackLambda(callback_handler=callback_handler)

    result = adapter.handle("invalid")

    assert result["statusCode"] == 400
    assert json.loads(result["body"])["status"] == "REJECTED"
    callback_handler.handle.assert_not_called()


def test_unexpected_handler_error_returns_safe_server_error(callback_handler):
    """Unexpected exceptions should not expose internal details."""
    callback_handler.handle.side_effect = RuntimeError("private internal detail")
    adapter = ApprovalCallbackLambda(callback_handler=callback_handler)

    result = adapter.handle({"body": "{}"})

    assert result["statusCode"] == 500
    assert "private internal detail" not in result["body"]


def test_lambda_entry_point_uses_cached_adapter(callback_handler):
    """The Lambda entry point should reuse its initialized adapter."""
    import src.recovery.approval_callback_lambda as callback_module

    previous_adapter = callback_module._default_approval_callback_lambda

    try:
        callback_module._default_approval_callback_lambda = ApprovalCallbackLambda(
            callback_handler=callback_handler
        )

        event = {"body": "{}"}
        result = lambda_handler(event, context=object())

        assert result["statusCode"] == 200
        callback_handler.handle.assert_called_once_with(event)
    finally:
        callback_module._default_approval_callback_lambda = previous_adapter
