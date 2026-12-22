"""Tests for recovery Lambda event validation."""

import pytest

from src.recovery.event_validator import (
    RecoveryEventValidationError,
    RecoveryEventValidator,
)


def approval_event():
    return {
        "request_id": "REQ-10001",
        "action": "approve_repair",
        "workflow_id": "WF-EXAMPLE",
        "repair_id": "REP-EXAMPLE",
        "actor": "banking-operations-admin",
        "reason": "Approved after human review.",
    }


def execution_event():
    return {
        "request_id": "REQ-10002",
        "action": "execute_approved_repairs",
        "workflow_id": "WF-EXAMPLE",
        "actor": "banking-operations-admin",
    }


def test_validate_approval_event():
    result = RecoveryEventValidator.validate(approval_event())

    assert result["action"] == "approve_repair"
    assert result["repair_id"] == "REP-EXAMPLE"


def test_validate_execution_event():
    result = RecoveryEventValidator.validate(execution_event())

    assert result["action"] == "execute_approved_repairs"
    assert result["workflow_id"] == "WF-EXAMPLE"


def test_reject_non_dictionary_event():
    with pytest.raises(RecoveryEventValidationError):
        RecoveryEventValidator.validate("invalid")


def test_reject_unsupported_action():
    event = approval_event()
    event["action"] = "delete_repair"

    with pytest.raises(RecoveryEventValidationError):
        RecoveryEventValidator.validate(event)


def test_reject_missing_required_field():
    event = approval_event()
    del event["repair_id"]

    with pytest.raises(RecoveryEventValidationError):
        RecoveryEventValidator.validate(event)


def test_reject_empty_required_field():
    event = approval_event()
    event["actor"] = "   "

    with pytest.raises(RecoveryEventValidationError):
        RecoveryEventValidator.validate(event)


def test_reject_non_string_field():
    event = approval_event()
    event["request_id"] = 123

    with pytest.raises(RecoveryEventValidationError):
        RecoveryEventValidator.validate(event)


def test_reject_oversized_field():
    event = approval_event()
    event["reason"] = "A" * 501

    with pytest.raises(RecoveryEventValidationError):
        RecoveryEventValidator.validate(event)


def test_normalize_whitespace():
    event = approval_event()
    event["actor"] = "  admin  "

    result = RecoveryEventValidator.validate(event)

    assert result["actor"] == "admin"


def test_ignore_unrecognized_extra_fields():
    event = approval_event()
    event["unexpected"] = "ignored"

    result = RecoveryEventValidator.validate(event)

    assert "unexpected" not in result
