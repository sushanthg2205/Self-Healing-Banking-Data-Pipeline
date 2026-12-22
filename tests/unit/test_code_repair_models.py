"""Tests for structured banking code repair models."""

from src.code_repair.models import (
    RepairProposal,
    RepairStatus,
    RepairValidation,
)


def test_repair_proposal_has_draft_status():
    proposal = RepairProposal(
        incident_id="INC-TEST001",
        rule_id="CU004",
        dataset_name="customers",
        repair_type="REFERENTIAL_INTEGRITY",
        title="Investigate branch references",
        root_cause="Invalid branch reference.",
        proposed_change="Review branch mapping.",
        target_files=["src/lakehouse/silver/transformation.py"],
        risk_level="HIGH",
        rationale="Branch relationships may be invalid.",
    )

    assert proposal.status == RepairStatus.DRAFT
    assert proposal.requires_approval is True
    assert proposal.code_patch is None


def test_repair_proposal_serializes_to_dictionary():
    proposal = RepairProposal(
        incident_id="INC-TEST002",
        rule_id="PA002",
        dataset_name="payments",
        repair_type="PAYMENT_IDEMPOTENCY",
        title="Investigate duplicate payments",
        root_cause="Duplicate payment identifiers.",
        proposed_change="Review idempotency.",
        target_files=["src/generators/payment_generator.py"],
        risk_level="CRITICAL",
        rationale="Duplicate payments affect reconciliation.",
    )

    result = proposal.to_dict()

    assert result["incident_id"] == "INC-TEST002"
    assert result["status"] == "DRAFT"
    assert result["requires_approval"] is True
    assert result["validation"] is None


def test_repair_validation_serializes_results():
    validation = RepairValidation(
        passed=True,
        checks=["ruff", "pytest"],
        errors=[],
        command_results={"pytest": "2 passed"},
    )

    result = validation.to_dict()

    assert result["passed"] is True
    assert result["checks"] == ["ruff", "pytest"]
    assert result["errors"] == []
    assert result["command_results"]["pytest"] == "2 passed"
