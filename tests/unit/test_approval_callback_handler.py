"""Tests for authenticated Step Functions approval callbacks."""

import json
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from src.code_repair.models import RepairStatus
from src.recovery.approval_callback_handler import ApprovalCallbackHandler
from src.recovery.task_token_store import TaskTokenStore


@pytest.fixture
def callback_setup(tmp_path):
    store = TaskTokenStore(tmp_path / "task_tokens.json")
    store.save(
        "WF-100",
        "RP-100",
        "secret-task-token",
        int(time.time()) + 600,
    )

    approval_service = MagicMock()
    proposal = SimpleNamespace(
        status=RepairStatus.VALIDATED,
        approved_by=None,
        approval_reason=None,
    )
    approval_service.recovery_service.get_proposal.return_value = proposal

    approved_proposal = SimpleNamespace(
        status=RepairStatus.APPROVED,
        approved_by="reviewer-123",
        approval_reason="Validated by reviewer",
    )
    approval_service.approve_proposal.return_value = approved_proposal

    stepfunctions = MagicMock()

    handler = ApprovalCallbackHandler(
        token_store=store,
        approval_service=approval_service,
        stepfunctions_client=stepfunctions,
    )

    return handler, store, approval_service, stepfunctions


def make_event(decision="APPROVED", reason="Validated by reviewer"):
    return {
        "requestContext": {
            "authorizer": {
                "jwt": {
                    "claims": {
                        "sub": "reviewer-123",
                        "cognito:groups": ["banking_recovery_approver"],
                    }
                }
            }
        },
        "body": json.dumps(
            {
                "workflow_id": "WF-100",
                "repair_id": "RP-100",
                "decision": decision,
                "reason": reason,
            }
        ),
    }


def body(response):
    return json.loads(response["body"])


def test_approved_decision_approves_and_resumes_task(callback_setup):
    handler, store, service, stepfunctions = callback_setup

    response = handler.handle(make_event())

    assert response["statusCode"] == 200
    assert body(response)["status"] == "APPROVED"
    service.approve_proposal.assert_called_once_with(
        workflow_id="WF-100",
        repair_id="RP-100",
        actor="reviewer-123",
        reason="Validated by reviewer",
    )
    stepfunctions.send_task_success.assert_called_once()
    stepfunctions.send_task_failure.assert_not_called()
    assert store.get("WF-100", "RP-100") is None


def test_rejected_decision_does_not_approve(callback_setup):
    handler, store, service, stepfunctions = callback_setup

    response = handler.handle(make_event("REJECTED", "Risk is too high"))

    assert response["statusCode"] == 200
    assert body(response)["status"] == "REJECTED"
    service.approve_proposal.assert_not_called()
    stepfunctions.send_task_failure.assert_called_once()
    stepfunctions.send_task_success.assert_not_called()
    assert store.get("WF-100", "RP-100") is None


def test_invalid_reviewer_is_rejected(callback_setup):
    handler, _, service, stepfunctions = callback_setup
    event = make_event()
    event["requestContext"]["authorizer"]["jwt"]["claims"]["cognito:groups"] = []

    response = handler.handle(event)

    assert response["statusCode"] == 400
    service.approve_proposal.assert_not_called()
    stepfunctions.send_task_success.assert_not_called()
    stepfunctions.send_task_failure.assert_not_called()


def test_missing_token_returns_not_found(callback_setup):
    handler, store, service, stepfunctions = callback_setup
    store.delete("WF-100", "RP-100")

    response = handler.handle(make_event())

    assert response["statusCode"] == 404
    service.approve_proposal.assert_not_called()
    stepfunctions.send_task_success.assert_not_called()


def test_approval_service_failure_does_not_resume_task(callback_setup):
    handler, _, service, stepfunctions = callback_setup
    service.approve_proposal.side_effect = RuntimeError("Approval failed")

    response = handler.handle(make_event())

    assert response["statusCode"] == 502
    stepfunctions.send_task_success.assert_not_called()


def test_stepfunctions_failure_keeps_token_for_retry(callback_setup):
    handler, store, _, stepfunctions = callback_setup
    stepfunctions.send_task_success.side_effect = RuntimeError("Temporary AWS error")

    response = handler.handle(make_event())

    assert response["statusCode"] == 502
    assert store.get("WF-100", "RP-100") is not None


def test_approved_proposal_retry_does_not_approve_again(callback_setup):
    handler, _, service, stepfunctions = callback_setup
    existing_proposal = SimpleNamespace(
        status=RepairStatus.APPROVED,
        approved_by="reviewer-123",
        approval_reason="Validated by reviewer",
    )
    service.recovery_service.get_proposal.return_value = existing_proposal

    response = handler.handle(make_event())

    assert response["statusCode"] == 200
    service.approve_proposal.assert_not_called()
    stepfunctions.send_task_success.assert_called_once()


def test_different_reviewer_cannot_reuse_existing_approval(callback_setup):
    handler, _, service, stepfunctions = callback_setup
    existing_proposal = SimpleNamespace(
        status=RepairStatus.APPROVED,
        approved_by="another-reviewer",
        approval_reason="Validated by reviewer",
    )
    service.recovery_service.get_proposal.return_value = existing_proposal

    response = handler.handle(make_event())

    assert response["statusCode"] == 502
    stepfunctions.send_task_success.assert_not_called()


def test_response_never_exposes_task_token(callback_setup):
    handler, _, _, _ = callback_setup

    response = handler.handle(make_event())

    assert "secret-task-token" not in response["body"]


def test_approved_callback_sends_structured_output(callback_setup):
    handler, _, _, stepfunctions = callback_setup

    handler.handle(make_event())

    call = stepfunctions.send_task_success.call_args
    output = json.loads(call.kwargs["output"])

    assert output["status"] == "APPROVED"
    assert output["workflow_id"] == "WF-100"
    assert output["repair_id"] == "RP-100"
    assert output["approved_by"] == "reviewer-123"


def test_rejection_sends_task_failure_with_reason(callback_setup):
    handler, _, _, stepfunctions = callback_setup

    handler.handle(make_event("REJECTED", "Insufficient evidence"))

    call = stepfunctions.send_task_failure.call_args
    cause = json.loads(call.kwargs["cause"])

    assert call.kwargs["error"] == "HumanApprovalRejected"
    assert cause["reason"] == "Insufficient evidence"


def test_callback_uses_task_token_only_for_stepfunctions(callback_setup):
    handler, _, _, stepfunctions = callback_setup

    handler.handle(make_event())

    call = stepfunctions.send_task_success.call_args

    assert call.kwargs["taskToken"] == "secret-task-token"


def test_missing_request_context_is_rejected(callback_setup):
    handler, _, service, stepfunctions = callback_setup

    response = handler.handle({"body": "{}"})

    assert response["statusCode"] == 400
    service.approve_proposal.assert_not_called()
    stepfunctions.send_task_success.assert_not_called()


def test_failed_callback_releases_claim_for_retry(callback_setup):
    handler, store, _, stepfunctions = callback_setup
    stepfunctions.send_task_success.side_effect = RuntimeError("AWS unavailable")

    response = handler.handle(make_event())

    assert response["statusCode"] == 502

    record = store.get("WF-100", "RP-100")
    assert record is not None
    assert record["status"] == "PENDING"


def test_successful_callback_completes_claim(callback_setup):
    handler, store, _, _ = callback_setup

    response = handler.handle(make_event())

    assert response["statusCode"] == 200
    assert store.get("WF-100", "RP-100") is None


def test_concurrent_claim_does_not_allow_duplicate_processing(callback_setup):
    handler, store, service, stepfunctions = callback_setup

    first_claim = store.claim(
        "WF-100",
        "RP-100",
        "another-callback",
    )

    assert first_claim is not None

    response = handler.handle(make_event())

    assert response["statusCode"] == 409
    service.approve_proposal.assert_not_called()
    stepfunctions.send_task_success.assert_not_called()
    stepfunctions.send_task_failure.assert_not_called()


def test_rejected_callback_completes_claim(callback_setup):
    handler, store, _, stepfunctions = callback_setup

    response = handler.handle(make_event("REJECTED", "Risk too high"))

    assert response["statusCode"] == 200
    assert store.get("WF-100", "RP-100") is None
    stepfunctions.send_task_failure.assert_called_once()
