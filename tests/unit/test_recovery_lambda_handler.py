"""Tests for the banking recovery Lambda handler."""

import json

import pytest

from src.orchestration.approval_service import WorkflowApprovalError
from src.recovery.idempotency_store import IdempotencyStore
from src.recovery.lambda_handler import RecoveryLambdaHandler


class FakeApprovalService:
    """Mock approval service that never modifies project files."""

    def __init__(self):
        self.approval_calls = []
        self.execution_calls = []
        self.approval_result = {
            "repair_id": "REP-001",
            "status": "APPROVED",
        }
        self.execution_result = {
            "workflow_id": "WF-001",
            "status": "COMPLETED",
        }
        self.error = None

    def approve_proposal(
        self,
        workflow_id,
        repair_id,
        actor,
        reason,
    ):
        self.approval_calls.append(
            {
                "workflow_id": workflow_id,
                "repair_id": repair_id,
                "actor": actor,
                "reason": reason,
            }
        )

        if self.error:
            raise self.error

        return self.approval_result

    def execute_approved_repairs(self, workflow_id, actor):
        self.execution_calls.append(
            {
                "workflow_id": workflow_id,
                "actor": actor,
            }
        )

        if self.error:
            raise self.error

        return self.execution_result


def approval_event():
    return {
        "request_id": "REQ-001",
        "action": "approve_repair",
        "workflow_id": "WF-001",
        "repair_id": "REP-001",
        "actor": "operations-admin",
        "reason": "Approved after manual review.",
    }


def execution_event():
    return {
        "request_id": "REQ-002",
        "action": "execute_approved_repairs",
        "workflow_id": "WF-001",
        "actor": "operations-admin",
    }


@pytest.fixture
def handler(tmp_path):
    service = FakeApprovalService()
    store = IdempotencyStore(tmp_path / "idempotency.json")

    return (
        RecoveryLambdaHandler(
            approval_service=service,
            idempotency_store=store,
        ),
        service,
        store,
    )


def response_body(response):
    return json.loads(response["body"])


def test_approve_repair_success(handler):
    recovery_handler, service, store = handler

    response = recovery_handler.handle(approval_event())
    body = response_body(response)

    assert response["statusCode"] == 200
    assert body["status"] == "COMPLETED"
    assert body["result"]["repair_id"] == "REP-001"
    assert len(service.approval_calls) == 1
    assert store.get("REQ-001")["status"] == "COMPLETED"


def test_execute_approved_repairs_success(handler):
    recovery_handler, service, store = handler

    response = recovery_handler.handle(execution_event())
    body = response_body(response)

    assert response["statusCode"] == 200
    assert body["status"] == "COMPLETED"
    assert body["result"]["result"]["status"] == "COMPLETED"
    assert len(service.execution_calls) == 1
    assert store.get("REQ-002")["status"] == "COMPLETED"


def test_duplicate_completed_request_returns_cached_result(handler):
    recovery_handler, service, store = handler
    event = approval_event()

    first_response = recovery_handler.handle(event)
    second_response = recovery_handler.handle(event)

    assert first_response["statusCode"] == 200
    assert second_response["statusCode"] == 200
    assert response_body(second_response)["duplicate"] is True
    assert len(service.approval_calls) == 1


def test_duplicate_in_progress_request_is_rejected(handler):
    recovery_handler, service, store = handler
    event = approval_event()

    store.register(event["request_id"], event["action"])

    response = recovery_handler.handle(event)
    body = response_body(response)

    assert response["statusCode"] == 409
    assert body["status"] == "IN_PROGRESS"
    assert service.approval_calls == []


def test_duplicate_failed_request_is_not_retried(handler):
    recovery_handler, service, store = handler
    event = approval_event()

    store.register(event["request_id"], event["action"])
    store.update(
        event["request_id"],
        "FAILED",
        error="Previous execution failed.",
    )

    response = recovery_handler.handle(event)
    body = response_body(response)

    assert response["statusCode"] == 409
    assert body["status"] == "FAILED"
    assert service.approval_calls == []


def test_invalid_event_returns_bad_request(handler):
    recovery_handler, service, store = handler
    event = approval_event()
    del event["repair_id"]

    response = recovery_handler.handle(event)

    assert response["statusCode"] == 400
    assert service.approval_calls == []


def test_approval_service_error_marks_request_failed(handler):
    recovery_handler, service, store = handler
    service.error = WorkflowApprovalError("Approval is not allowed.")

    response = recovery_handler.handle(approval_event())

    assert response["statusCode"] == 409
    assert store.get("REQ-001")["status"] == "FAILED"


def test_unexpected_error_marks_request_failed(handler):
    recovery_handler, service, store = handler
    service.error = RuntimeError("Unexpected failure.")

    response = recovery_handler.handle(approval_event())

    assert response["statusCode"] == 500
    assert store.get("REQ-001")["status"] == "FAILED"


def test_approval_uses_supplied_human_review_details(handler):
    recovery_handler, service, store = handler
    event = approval_event()

    recovery_handler.handle(event)

    assert service.approval_calls == [
        {
            "workflow_id": "WF-001",
            "repair_id": "REP-001",
            "actor": "operations-admin",
            "reason": "Approved after manual review.",
        }
    ]


def test_response_has_json_content_type(handler):
    recovery_handler, service, store = handler

    response = recovery_handler.handle(approval_event())

    assert response["headers"]["Content-Type"] == "application/json"
    assert isinstance(response["body"], str)
    json.loads(response["body"])
