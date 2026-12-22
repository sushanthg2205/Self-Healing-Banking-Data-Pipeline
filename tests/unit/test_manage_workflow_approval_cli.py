from argparse import Namespace
from types import SimpleNamespace

import pytest

from scripts.manage_workflow_approval import build_parser, execute_command
from src.orchestration.models import WorkflowStatus


class FakeApprovalService:
    def __init__(self):
        self.calls = []

    def list_waiting_workflows(self):
        self.calls.append(("list",))
        return [
            {
                "workflow_id": "WF-TEST001",
                "batch_id": "batch_test",
                "repair_ids": ["REP-TEST001"],
            }
        ]

    def approve_proposal(self, **kwargs):
        self.calls.append(("approve", kwargs))
        return SimpleNamespace(
            repair_id=kwargs["repair_id"],
            status=SimpleNamespace(value="APPROVED"),
            approved_by=kwargs["actor"],
        )

    def execute_approved_repairs(self, **kwargs):
        self.calls.append(("execute", kwargs))
        return make_workflow(WorkflowStatus.COMPLETED)


def make_workflow(status):
    return SimpleNamespace(
        workflow_id="WF-TEST001",
        batch_id="batch_test",
        status=status,
        current_stage="repair_execution",
        incident_ids=["INC-TEST001"],
        repair_ids=["REP-TEST001"],
        error=None,
    )


def test_parser_accepts_all_commands():
    parser = build_parser()

    assert parser.parse_args(["list"]).command == "list"
    assert parser.parse_args(["show", "WF-TEST001"]).command == "show"
    assert (
        parser.parse_args(
            [
                "approve",
                "WF-TEST001",
                "REP-TEST001",
                "--actor",
                "tester",
                "--reason",
                "Validated repair",
            ]
        ).command
        == "approve"
    )
    assert (
        parser.parse_args(["execute", "WF-TEST001", "--actor", "tester", "--confirm"]).command
        == "execute"
    )


def test_parser_requires_actor_for_approval():
    parser = build_parser()

    with pytest.raises(SystemExit):
        parser.parse_args(
            [
                "approve",
                "WF-TEST001",
                "REP-TEST001",
                "--reason",
                "Validated repair",
            ]
        )


def test_list_displays_waiting_workflows(capsys):
    service = FakeApprovalService()
    args = Namespace(command="list")

    result = execute_command(args, service)

    output = capsys.readouterr().out

    assert result == 0
    assert "WF-TEST001" in output
    assert "batch_test" in output
    assert service.calls == [("list",)]


def test_approve_delegates_to_service(capsys):
    service = FakeApprovalService()
    args = Namespace(
        command="approve",
        workflow_id="WF-TEST001",
        repair_id="REP-TEST001",
        actor="tester",
        reason="Validated repair",
    )

    result = execute_command(args, service)

    output = capsys.readouterr().out

    assert result == 0
    assert "REPAIR APPROVAL RECORDED" in output
    assert service.calls[0][0] == "approve"
    assert service.calls[0][1]["repair_id"] == "REP-TEST001"


def test_execute_is_blocked_without_confirmation(capsys):
    service = FakeApprovalService()
    args = Namespace(
        command="execute",
        workflow_id="WF-TEST001",
        actor="tester",
        test_paths=None,
        confirm=False,
    )

    result = execute_command(args, service)

    output = capsys.readouterr().out

    assert result == 2
    assert "Execution blocked" in output
    assert service.calls == []


def test_execute_delegates_to_service_when_confirmed(capsys):
    service = FakeApprovalService()
    args = Namespace(
        command="execute",
        workflow_id="WF-TEST001",
        actor="tester",
        test_paths=["tests/unit"],
        confirm=True,
    )

    result = execute_command(args, service)

    output = capsys.readouterr().out

    assert result == 0
    assert "COMPLETED" in output
    assert service.calls[0][0] == "execute"
    assert service.calls[0][1]["test_paths"] == ["tests/unit"]


def test_execute_parser_requires_confirmation_only_at_execution():
    parser = build_parser()

    args = parser.parse_args(["execute", "WF-TEST001", "--actor", "tester"])

    assert args.confirm is False


def test_parser_accepts_multiple_test_paths():
    parser = build_parser()

    args = parser.parse_args(
        [
            "execute",
            "WF-TEST001",
            "--actor",
            "tester",
            "--confirm",
            "--test-paths",
            "tests/unit",
            "tests/integration",
        ]
    )

    assert args.test_paths == ["tests/unit", "tests/integration"]
