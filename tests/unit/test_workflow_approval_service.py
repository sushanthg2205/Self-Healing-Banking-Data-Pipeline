from types import SimpleNamespace

import pytest

from src.code_repair.models import RepairStatus
from src.code_repair.repair_repository import RepairRepository
from src.orchestration.approval_service import (
    WorkflowApprovalError,
    WorkflowApprovalService,
)
from src.orchestration.models import WorkflowRun, WorkflowStatus
from src.orchestration.workflow_repository import WorkflowRepository


class FakeRecoveryService:
    """Simulate repair lifecycle operations without modifying source files."""

    def __init__(self, proposals):
        self.proposals = proposals
        self.calls = []

    def get_proposal(self, repair_id):
        if repair_id not in self.proposals:
            raise KeyError(repair_id)
        return self.proposals[repair_id]

    def approve(self, repair_id, actor, reason):
        proposal = self.get_proposal(repair_id)
        self.calls.append(("approve", repair_id))
        proposal.status = RepairStatus.APPROVED
        proposal.approved_by = actor
        proposal.approval_reason = reason
        proposal.approved_at = "2026-12-21T10:00:00+00:00"
        return proposal

    def apply(self, repair_id, actor):
        proposal = self.get_proposal(repair_id)
        self.calls.append(("apply", repair_id))
        proposal.status = RepairStatus.APPLIED
        proposal.applied_by = actor
        proposal.applied_at = "2026-12-21T10:01:00+00:00"
        return proposal

    def verify(self, repair_id, actor, test_paths=None):
        proposal = self.get_proposal(repair_id)
        self.calls.append(("verify", repair_id))

        verification = SimpleNamespace(
            status=proposal.verification_status,
            rollback_attempted=proposal.verification_status != "PASSED",
            rollback_succeeded=proposal.verification_status != "PASSED",
            to_dict=lambda: {
                "status": proposal.verification_status,
                "rollback_attempted": proposal.verification_status != "PASSED",
                "rollback_succeeded": proposal.verification_status != "PASSED",
            },
        )

        proposal.verification = verification
        return verification


def make_proposal(repair_id, status=RepairStatus.VALIDATED):
    return SimpleNamespace(
        repair_id=repair_id,
        status=status,
        approved_by=None,
        approval_reason=None,
        approved_at=None,
        applied_by=None,
        applied_at=None,
        verification_status="PASSED",
        verification=None,
    )


@pytest.fixture
def approval_environment(tmp_path):
    workflow_repository = WorkflowRepository(tmp_path / "workflow_runs.json")
    repair_repository = RepairRepository(tmp_path / "repair_repository.json")

    proposals = {
        "REP-TEST-001": make_proposal("REP-TEST-001"),
        "REP-TEST-002": make_proposal("REP-TEST-002"),
    }

    recovery_service = FakeRecoveryService(proposals)

    service = WorkflowApprovalService(
        project_root=tmp_path,
        workflow_repository=workflow_repository,
        repair_repository=repair_repository,
        recovery_service=recovery_service,
    )

    workflow = WorkflowRun(
        batch_id="BATCH-TEST-001",
        repair_ids=list(proposals),
        incident_ids=["INC-TEST-001"],
    )
    workflow.transition(WorkflowStatus.RUNNING)
    workflow.transition(WorkflowStatus.WAITING_FOR_APPROVAL)
    workflow.current_stage = "WAITING_FOR_APPROVAL"
    workflow_repository.save(workflow)

    return SimpleNamespace(
        service=service,
        workflow=workflow,
        workflow_repository=workflow_repository,
        recovery_service=recovery_service,
        proposals=proposals,
    )


def test_approve_validated_proposal_without_applying(approval_environment):
    environment = approval_environment

    result = environment.service.approve_proposal(
        workflow_id=environment.workflow.workflow_id,
        repair_id="REP-TEST-001",
        actor="reviewer",
        reason="Reviewed and approved for controlled execution.",
    )

    assert result.status == RepairStatus.APPROVED
    assert result.approved_by == "reviewer"
    assert environment.recovery_service.calls == [("approve", "REP-TEST-001")]

    saved = environment.service.get_workflow(environment.workflow.workflow_id)
    assert saved.status == WorkflowStatus.WAITING_FOR_APPROVAL
    assert "REP-TEST-001" in saved.stage_results["approvals"]


def test_draft_proposal_cannot_be_approved(approval_environment):
    environment = approval_environment
    environment.proposals["REP-TEST-001"].status = RepairStatus.DRAFT

    with pytest.raises(WorkflowApprovalError, match="Only VALIDATED"):
        environment.service.approve_proposal(
            environment.workflow.workflow_id,
            "REP-TEST-001",
            "reviewer",
            "Approval test",
        )

    assert environment.recovery_service.calls == []


def test_proposal_must_belong_to_workflow(approval_environment):
    environment = approval_environment

    with pytest.raises(WorkflowApprovalError, match="does not belong"):
        environment.service.approve_proposal(
            environment.workflow.workflow_id,
            "REP-UNKNOWN",
            "reviewer",
            "Approval test",
        )

    assert environment.recovery_service.calls == []


def test_approval_requires_waiting_workflow(approval_environment):
    environment = approval_environment
    workflow = environment.workflow
    workflow.transition(WorkflowStatus.RUNNING)
    environment.workflow_repository.save(workflow)

    with pytest.raises(WorkflowApprovalError, match="WAITING_FOR_APPROVAL"):
        environment.service.approve_proposal(
            workflow.workflow_id,
            "REP-TEST-001",
            "reviewer",
            "Approval test",
        )


def test_execution_completes_when_all_repairs_pass(approval_environment):
    environment = approval_environment

    for repair_id in environment.workflow.repair_ids:
        environment.service.approve_proposal(
            environment.workflow.workflow_id,
            repair_id,
            "reviewer",
            "Approved for isolated test execution.",
        )

    result = environment.service.execute_approved_repairs(
        environment.workflow.workflow_id,
        actor="operator",
        test_paths=["tests/unit"],
    )

    assert result.status == WorkflowStatus.COMPLETED
    assert result.current_stage == "COMPLETED"

    assert environment.recovery_service.calls == [
        ("approve", "REP-TEST-001"),
        ("approve", "REP-TEST-002"),
        ("apply", "REP-TEST-001"),
        ("verify", "REP-TEST-001"),
        ("apply", "REP-TEST-002"),
        ("verify", "REP-TEST-002"),
    ]


def test_execution_leaves_unapproved_repairs_waiting(approval_environment):
    environment = approval_environment

    environment.service.approve_proposal(
        environment.workflow.workflow_id,
        "REP-TEST-001",
        "reviewer",
        "Approved for isolated test execution.",
    )

    result = environment.service.execute_approved_repairs(
        environment.workflow.workflow_id,
        actor="operator",
        test_paths=["tests/unit"],
    )

    assert result.status == WorkflowStatus.WAITING_FOR_APPROVAL
    assert environment.proposals["REP-TEST-001"].status == RepairStatus.APPLIED
    assert environment.proposals["REP-TEST-002"].status == RepairStatus.VALIDATED

    assert ("apply", "REP-TEST-002") not in environment.recovery_service.calls


def test_failed_verification_fails_workflow(approval_environment):
    environment = approval_environment
    environment.proposals["REP-TEST-001"].verification_status = "FAILED"

    environment.service.approve_proposal(
        environment.workflow.workflow_id,
        "REP-TEST-001",
        "reviewer",
        "Approved for failure-path test.",
    )

    result = environment.service.execute_approved_repairs(
        environment.workflow.workflow_id,
        actor="operator",
        test_paths=["tests/unit"],
    )

    assert result.status == WorkflowStatus.FAILED
    assert result.current_stage == "REPAIR_VERIFICATION_FAILED"
    assert "failed verification" in result.error.lower()
    assert (
        result.stage_results["repair_execution"]["REP-TEST-001"]["verification"][
            "rollback_succeeded"
        ]
        is True
    )
