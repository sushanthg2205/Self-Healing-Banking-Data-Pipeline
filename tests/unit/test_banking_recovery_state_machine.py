"""Tests for the banking recovery Step Functions definition."""

import json
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
STATE_MACHINE_PATH = PROJECT_ROOT / "aws" / "step_functions" / "banking_recovery_state_machine.json"


@pytest.fixture
def definition():
    """Load the Step Functions definition."""
    with STATE_MACHINE_PATH.open(encoding="utf-8") as file:
        return json.load(file)


@pytest.fixture
def states(definition):
    """Return the state machine states."""
    return definition["States"]


def test_state_machine_definition_is_valid_json(definition):
    assert isinstance(definition, dict)
    assert "States" in definition


def test_state_machine_starts_with_request_validation(definition):
    assert definition["StartAt"] == "ValidateRecoveryRequest"


def test_recovery_request_requires_all_identifiers(states):
    state = states["ValidateRecoveryRequest"]

    assert state["Type"] == "Choice"

    required_variables = {condition["Variable"] for condition in state["Choices"][0]["And"]}

    assert required_variables == {
        "$.workflow_id",
        "$.repair_id",
        "$.execution_request_id",
    }

    assert state["Default"] == "InvalidRequest"


def test_human_approval_uses_step_functions_callback(states):
    state = states["AwaitHumanApproval"]

    assert state["Type"] == "Task"
    assert state["Resource"] == "arn:aws:states:::lambda:invoke.waitForTaskToken"

    payload = state["Parameters"]["Payload"]

    assert payload["workflow_id.$"] == "$.workflow_id"
    assert payload["repair_id.$"] == "$.repair_id"
    assert payload["task_token.$"] == "$$.Task.Token"


def test_approval_timeout_and_token_ttl_are_consistent(states):
    state = states["AwaitHumanApproval"]

    assert state["TimeoutSeconds"] == 3300
    assert state["Parameters"]["Payload"]["ttl_seconds"] == 3200

    assert state["Parameters"]["Payload"]["ttl_seconds"] < state["TimeoutSeconds"]


def test_approval_callback_handles_rejection_and_timeout(states):
    state = states["AwaitHumanApproval"]

    catch_routes = {
        error: route["Next"] for route in state["Catch"] for error in route["ErrorEquals"]
    }

    assert catch_routes["HumanApprovalRejected"] == "ApprovalRejected"
    assert catch_routes["States.Timeout"] == "ApprovalTimedOut"
    assert catch_routes["States.ALL"] == "WorkflowFailed"


def test_approval_result_must_match_original_request(states):
    state = states["CheckApprovalResult"]

    assert state["Type"] == "Choice"

    conditions = state["Choices"][0]["And"]

    checks = {condition["Variable"]: condition for condition in conditions}

    assert checks["$.approval_result.status"]["StringEquals"] == "APPROVED"
    assert checks["$.approval_result.approved_by"]["IsPresent"] is True

    assert checks["$.approval_result.repair_id"]["StringEqualsPath"] == "$.repair_id"

    assert checks["$.approval_result.workflow_id"]["StringEqualsPath"] == "$.workflow_id"

    assert state["Default"] == "InvalidApprovalResult"


def test_repair_execution_only_uses_approved_repair_action(states):
    state = states["ExecuteApprovedRepairs"]

    assert state["Type"] == "Task"
    assert state["Resource"] == "arn:aws:states:::lambda:invoke"

    payload = state["Parameters"]["Payload"]

    assert payload["action"] == "execute_approved_repairs"
    assert payload["request_id.$"] == "$.execution_request_id"
    assert payload["workflow_id.$"] == "$.workflow_id"
    assert payload["actor.$"] == "$.approval_result.approved_by"

    assert "approve_repair" not in payload["action"]


def test_repair_execution_has_transient_error_retry(states):
    state = states["ExecuteApprovedRepairs"]

    assert len(state["Retry"]) == 1

    retry = state["Retry"][0]

    assert retry["MaxAttempts"] == 2
    assert retry["IntervalSeconds"] == 2
    assert retry["BackoffRate"] == 2


def test_execution_response_controls_workflow_completion(states):
    state = states["CheckExecutionResponse"]

    assert state["Type"] == "Choice"

    success_condition = state["Choices"][0]

    assert success_condition["Variable"] == "$.execution_result.statusCode"
    assert success_condition["NumericEquals"] == 200
    assert success_condition["Next"] == "WorkflowCompleted"
    assert state["Default"] == "WorkflowFailed"


@pytest.mark.parametrize(
    ("state_name", "expected_type"),
    [
        ("ApprovalRejected", "Fail"),
        ("ApprovalTimedOut", "Fail"),
        ("InvalidApprovalResult", "Fail"),
        ("InvalidRequest", "Fail"),
        ("WorkflowFailed", "Fail"),
        ("WorkflowCompleted", "Succeed"),
    ],
)
def test_terminal_states_have_expected_types(states, state_name, expected_type):
    assert states[state_name]["Type"] == expected_type


def test_rejection_does_not_start_repair_execution(states):
    rejection = states["ApprovalRejected"]

    assert rejection["Type"] == "Fail"
    assert "No repair execution was started" in rejection["Cause"]


def test_approval_timeout_does_not_start_repair_execution(states):
    timeout = states["ApprovalTimedOut"]

    assert timeout["Type"] == "Fail"
    assert "No repair execution was started" in timeout["Cause"]
