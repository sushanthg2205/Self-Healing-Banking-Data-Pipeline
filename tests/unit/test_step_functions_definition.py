"""Regression tests for the banking recovery Step Functions definition."""

import json
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
STATE_MACHINE_PATH = PROJECT_ROOT / "aws" / "step_functions" / "banking_recovery_state_machine.json"


@pytest.fixture
def definition():
    """Load the state machine definition."""
    with STATE_MACHINE_PATH.open("r", encoding="utf-8") as file:
        return json.load(file)


def test_state_machine_starts_with_request_validation(definition):
    assert definition["StartAt"] == "ValidateRecoveryRequest"
    assert "ValidateRecoveryRequest" in definition["States"]


def test_request_validation_requires_all_identifiers(definition):
    state = definition["States"]["ValidateRecoveryRequest"]

    assert state["Type"] == "Choice"

    required_variables = {condition["Variable"] for condition in state["Choices"][0]["And"]}

    assert required_variables == {
        "$.workflow_id",
        "$.repair_id",
        "$.execution_request_id",
    }

    assert all(condition["IsPresent"] is True for condition in state["Choices"][0]["And"])
    assert state["Choices"][0]["Next"] == "AwaitHumanApproval"
    assert state["Default"] == "InvalidRequest"


def test_human_approval_uses_step_functions_callback(definition):
    state = definition["States"]["AwaitHumanApproval"]

    assert state["Type"] == "Task"
    assert state["Resource"] == ("arn:aws:states:::lambda:invoke.waitForTaskToken")


def test_task_token_registration_receives_expected_payload(definition):
    state = definition["States"]["AwaitHumanApproval"]
    parameters = state["Parameters"]
    payload = parameters["Payload"]

    assert parameters["FunctionName"] == ("${TASK_TOKEN_REGISTRATION_LAMBDA_ARN}")
    assert payload["workflow_id.$"] == "$.workflow_id"
    assert payload["repair_id.$"] == "$.repair_id"
    assert payload["task_token.$"] == "$$.Task.Token"
    assert payload["ttl_seconds"] == 3200


def test_task_token_expires_before_step_functions_timeout(definition):
    state = definition["States"]["AwaitHumanApproval"]

    assert state["TimeoutSeconds"] == 3300
    assert state["Parameters"]["Payload"]["ttl_seconds"] == 3200
    assert state["Parameters"]["Payload"]["ttl_seconds"] < state["TimeoutSeconds"]


def test_approval_callback_handles_rejection_timeout_and_other_errors(definition):
    state = definition["States"]["AwaitHumanApproval"]

    catch_routes = {
        error: handler["Next"] for handler in state["Catch"] for error in handler["ErrorEquals"]
    }

    assert catch_routes["HumanApprovalRejected"] == "ApprovalRejected"
    assert catch_routes["States.Timeout"] == "ApprovalTimedOut"
    assert catch_routes["States.ALL"] == "WorkflowFailed"


def test_approval_result_must_match_workflow_and_repair(definition):
    state = definition["States"]["CheckApprovalResult"]

    assert state["Type"] == "Choice"

    conditions = state["Choices"][0]["And"]
    condition_map = {condition["Variable"]: condition for condition in conditions}

    assert condition_map["$.approval_result.status"]["StringEquals"] == ("APPROVED")
    assert condition_map["$.approval_result.approved_by"]["IsPresent"] is True
    assert condition_map["$.approval_result.repair_id"]["StringEqualsPath"] == "$.repair_id"
    assert condition_map["$.approval_result.workflow_id"]["StringEqualsPath"] == "$.workflow_id"

    assert state["Choices"][0]["Next"] == "ExecuteApprovedRepairs"
    assert state["Default"] == "InvalidApprovalResult"


def test_recovery_lambda_only_receives_execute_approved_repairs(definition):
    state = definition["States"]["ExecuteApprovedRepairs"]

    assert state["Type"] == "Task"
    assert state["Resource"] == "arn:aws:states:::lambda:invoke"

    parameters = state["Parameters"]
    payload = parameters["Payload"]

    assert parameters["FunctionName"] == "${RECOVERY_LAMBDA_ARN}"
    assert payload["action"] == "execute_approved_repairs"
    assert payload["request_id.$"] == "$.execution_request_id"
    assert payload["workflow_id.$"] == "$.workflow_id"
    assert payload["actor.$"] == "$.approval_result.approved_by"

    assert payload["action"] != "approve_repair"
    assert state["Next"] == "CheckExecutionResponse"


def test_execution_response_requires_http_success(definition):
    state = definition["States"]["CheckExecutionResponse"]

    assert state["Type"] == "Choice"
    assert state["Choices"][0]["Variable"] == ("$.execution_result.statusCode")
    assert state["Choices"][0]["NumericEquals"] == 200
    assert state["Choices"][0]["Next"] == "WorkflowCompleted"
    assert state["Default"] == "WorkflowFailed"


@pytest.mark.parametrize(
    ("state_name", "expected_error"),
    [
        ("ApprovalRejected", "HumanApprovalRejected"),
        ("ApprovalTimedOut", "HumanApprovalTimedOut"),
        ("InvalidApprovalResult", "InvalidApprovalResult"),
        ("InvalidRequest", "InvalidRecoveryRequest"),
        ("WorkflowFailed", "BankingRecoveryFailed"),
    ],
)
def test_failure_paths_end_without_repair_execution(
    definition,
    state_name,
    expected_error,
):
    state = definition["States"][state_name]

    assert state["Type"] == "Fail"
    assert state["Error"] == expected_error
    assert "Next" not in state


def test_success_path_ends_in_succeed_state(definition):
    state = definition["States"]["WorkflowCompleted"]

    assert state["Type"] == "Succeed"


def test_all_state_machine_transitions_reference_existing_states(definition):
    states = definition["States"]

    for state_name, state in states.items():
        if "Next" in state:
            assert state["Next"] in states, f"{state_name} references missing state {state['Next']}"

        for choice in state.get("Choices", []):
            if "Next" in choice:
                assert choice["Next"] in states, (
                    f"{state_name} choice references missing state {choice['Next']}"
                )

        for catch in state.get("Catch", []):
            assert catch["Next"] in states, (
                f"{state_name} catch references missing state {catch['Next']}"
            )
