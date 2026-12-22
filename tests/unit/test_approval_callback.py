"""Tests for authenticated human approval event validation."""

import json

import pytest

from src.recovery.approval_event_validator import (
    ApprovalEventValidationError,
    ApprovalEventValidator,
)


def make_event(body=None, claims=None):
    """Build an API Gateway HTTP API JWT-authorized event."""
    if body is None:
        body = {
            "workflow_id": "WF-100",
            "repair_id": "RP-100",
            "decision": "APPROVED",
            "reason": "Reviewed and approved.",
        }

    if claims is None:
        claims = {
            "sub": "reviewer-001",
            "cognito:groups": ["banking_recovery_approver"],
        }

    return {
        "requestContext": {
            "authorizer": {
                "jwt": {
                    "claims": claims,
                }
            }
        },
        "body": body,
    }


def test_validate_approved_decision():
    result = ApprovalEventValidator.validate(make_event())

    assert result["decision"] == "APPROVED"
    assert result["actor"] == "reviewer-001"
    assert result["workflow_id"] == "WF-100"
    assert result["repair_id"] == "RP-100"


def test_validate_rejected_decision():
    event = make_event()
    event["body"]["decision"] = "REJECTED"

    result = ApprovalEventValidator.validate(event)

    assert result["decision"] == "REJECTED"


def test_validate_json_string_body():
    event = make_event()
    event["body"] = json.dumps(event["body"])

    result = ApprovalEventValidator.validate(event)

    assert result["workflow_id"] == "WF-100"


def test_normalize_lowercase_decision():
    event = make_event()
    event["body"]["decision"] = "approved"

    result = ApprovalEventValidator.validate(event)

    assert result["decision"] == "APPROVED"


def test_reject_non_dictionary_event():
    with pytest.raises(ApprovalEventValidationError):
        ApprovalEventValidator.validate("invalid")


def test_reject_missing_authorizer():
    event = make_event()
    del event["requestContext"]["authorizer"]

    with pytest.raises(ApprovalEventValidationError):
        ApprovalEventValidator.validate(event)


def test_reject_missing_reviewer_identity():
    event = make_event(claims={"cognito:groups": ["banking_recovery_approver"]})

    with pytest.raises(ApprovalEventValidationError):
        ApprovalEventValidator.validate(event)


def test_reject_unauthorized_reviewer():
    event = make_event(
        claims={
            "sub": "reviewer-002",
            "cognito:groups": ["ordinary_user"],
        }
    )

    with pytest.raises(ApprovalEventValidationError):
        ApprovalEventValidator.validate(event)


def test_reject_missing_required_body_field():
    event = make_event()
    del event["body"]["repair_id"]

    with pytest.raises(ApprovalEventValidationError):
        ApprovalEventValidator.validate(event)


def test_reject_invalid_decision():
    event = make_event()
    event["body"]["decision"] = "MAYBE"

    with pytest.raises(ApprovalEventValidationError):
        ApprovalEventValidator.validate(event)


def test_reject_empty_reason():
    event = make_event()
    event["body"]["reason"] = "   "

    with pytest.raises(ApprovalEventValidationError):
        ApprovalEventValidator.validate(event)


def test_reject_invalid_json_body():
    event = make_event()
    event["body"] = "{invalid json"

    with pytest.raises(ApprovalEventValidationError):
        ApprovalEventValidator.validate(event)


def test_reject_oversized_field():
    event = make_event()
    event["body"]["reason"] = "A" * 501

    with pytest.raises(ApprovalEventValidationError):
        ApprovalEventValidator.validate(event)


def test_accept_comma_separated_groups():
    event = make_event(
        claims={
            "sub": "reviewer-003",
            "cognito:groups": ("ordinary_user,banking_recovery_approver"),
        }
    )

    result = ApprovalEventValidator.validate(event)

    assert result["actor"] == "reviewer-003"
