"""Tests for approval-gated repair application and persistent lifecycle storage."""

import json

import pytest

from src.code_repair.models import RepairStatus
from src.code_repair.patch_generator import RepairProposalGenerator
from src.code_repair.repair_engine import RepairEngine
from src.code_repair.repair_repository import RepairRepository

INVESTIGATION = {
    "incident_id": "INC-ENGINE001",
    "dataset_name": "customers",
    "rule_id": "CU004",
    "root_cause": "Customer branch reference requires hardening.",
    "explanation": "Validate branch identifiers before customer generation.",
    "evidence": {"invalid_input_cases": 4},
}

VALID_PATCH = '''"""Customer transformation."""

def validate_branch(branch_id: str) -> str:
    return branch_id.strip()
'''


def build_validated_proposal(tmp_path):
    """Create a validated proposal with one shared lifecycle repository."""
    project_root = tmp_path / "project"
    target = project_root / "src" / "generators" / "customer_generator.py"
    target.parent.mkdir(parents=True)
    target.write_text("def original_value():\n    return 1\n", encoding="utf-8")

    repository = RepairRepository(tmp_path / "repairs" / "repository.json")

    generator = RepairProposalGenerator(
        output_dir=tmp_path / "reports",
        project_root=project_root,
        repository=repository,
    )

    proposal = generator.generate_proposal(INVESTIGATION)

    generator.validate_proposal(
        proposal,
        "src/generators/customer_generator.py",
        VALID_PATCH,
    )

    engine = RepairEngine(
        project_root=project_root,
        backup_dir=tmp_path / "backups",
        audit_file=tmp_path / "audit" / "repair_audit.jsonl",
        repository=repository,
    )

    return proposal, engine, target


def test_approval_requires_validated_proposal(tmp_path):
    proposal, engine, _ = build_validated_proposal(tmp_path)
    proposal.status = RepairStatus.DRAFT

    with pytest.raises(ValueError, match="Only VALIDATED"):
        engine.approve(proposal, "reviewer", "Reviewed change")


def test_approval_requires_actor_and_reason(tmp_path):
    proposal, engine, _ = build_validated_proposal(tmp_path)

    with pytest.raises(ValueError, match="actor is required"):
        engine.approve(proposal, "", "Reviewed change")

    with pytest.raises(ValueError, match="reason is required"):
        engine.approve(proposal, "reviewer", "")


def test_approval_records_metadata_without_modifying_source(tmp_path):
    proposal, engine, target = build_validated_proposal(tmp_path)
    original_content = target.read_text(encoding="utf-8")

    engine.approve(proposal, "reviewer", "Approved after code review")

    assert proposal.status == RepairStatus.APPROVED
    assert proposal.approved_by == "reviewer"
    assert proposal.approval_reason == "Approved after code review"
    assert proposal.original_sha256
    assert proposal.patch_sha256
    assert target.read_text(encoding="utf-8") == original_content


def test_approval_persists_proposal(tmp_path):
    proposal, engine, _ = build_validated_proposal(tmp_path)

    engine.approve(proposal, "reviewer", "Approved after review")

    stored = engine.repository.get(proposal.repair_id)

    assert stored is not None
    assert stored["status"] == "APPROVED"
    assert stored["approved_by"] == "reviewer"
    assert stored["approval_reason"] == "Approved after review"


def test_apply_requires_approval(tmp_path):
    proposal, engine, _ = build_validated_proposal(tmp_path)

    with pytest.raises(ValueError, match="Only APPROVED"):
        engine.apply(proposal, "operator")


def test_apply_creates_backup_and_updates_source(tmp_path):
    proposal, engine, target = build_validated_proposal(tmp_path)
    original_content = target.read_text(encoding="utf-8")

    engine.approve(proposal, "reviewer", "Approved after review")
    engine.apply(proposal, "operator")

    assert proposal.status == RepairStatus.APPLIED
    assert target.read_text(encoding="utf-8") == VALID_PATCH
    assert proposal.backup_file is not None

    backup = engine.backup_dir / f"{proposal.repair_id}_{target.name}.bak"

    assert backup.exists()
    assert backup.read_text(encoding="utf-8") == original_content
    assert proposal.applied_sha256


def test_apply_persists_applied_status(tmp_path):
    proposal, engine, _ = build_validated_proposal(tmp_path)

    engine.approve(proposal, "reviewer", "Approved after review")
    engine.apply(proposal, "operator")

    stored = engine.repository.get(proposal.repair_id)

    assert stored is not None
    assert stored["status"] == "APPLIED"
    assert stored["applied_by"] == "operator"
    assert stored["applied_sha256"] == proposal.applied_sha256
    assert stored["backup_file"] == proposal.backup_file


def test_apply_rejects_source_changed_after_approval(tmp_path):
    proposal, engine, target = build_validated_proposal(tmp_path)

    engine.approve(proposal, "reviewer", "Approved after review")
    target.write_text("def changed_value():\n    return 99\n", encoding="utf-8")

    with pytest.raises(RuntimeError, match="changed after approval"):
        engine.apply(proposal, "operator")


def test_failed_apply_does_not_persist_applied_status(tmp_path):
    proposal, engine, target = build_validated_proposal(tmp_path)

    engine.approve(proposal, "reviewer", "Approved after review")
    target.write_text("def changed_value():\n    return 99\n", encoding="utf-8")

    with pytest.raises(RuntimeError, match="changed after approval"):
        engine.apply(proposal, "operator")

    stored = engine.repository.get(proposal.repair_id)

    assert stored is not None
    assert stored["status"] == "APPROVED"


def test_apply_rejects_patch_changed_after_approval(tmp_path):
    proposal, engine, _ = build_validated_proposal(tmp_path)

    engine.approve(proposal, "reviewer", "Approved after review")
    proposal.code_patch = "def different_value():\n    return 200\n"

    with pytest.raises(RuntimeError, match="patch changed after approval"):
        engine.apply(proposal, "operator")


def test_audit_log_records_approval_and_application(tmp_path):
    proposal, engine, _ = build_validated_proposal(tmp_path)

    engine.approve(proposal, "reviewer", "Approved after review")
    engine.apply(proposal, "operator")

    events = [
        json.loads(line) for line in engine.audit_file.read_text(encoding="utf-8").splitlines()
    ]

    assert [event["event"] for event in events] == [
        "REPAIR_APPROVED",
        "REPAIR_APPLIED",
    ]
    assert events[0]["actor"] == "reviewer"
    assert events[1]["actor"] == "operator"
    assert events[1]["source_code_executed"] is False


def test_applied_repair_cannot_be_applied_again(tmp_path):
    proposal, engine, _ = build_validated_proposal(tmp_path)

    engine.approve(proposal, "reviewer", "Approved after review")
    engine.apply(proposal, "operator")

    with pytest.raises(ValueError, match="Only APPROVED"):
        engine.apply(proposal, "operator")


def test_rollback_restores_original_file_and_records_event(tmp_path):
    proposal, engine, target = build_validated_proposal(tmp_path)
    original_content = target.read_bytes()

    engine.approve(proposal, "reviewer", "Approved after review")
    engine.apply(proposal, "operator")
    engine.rollback(proposal, "operator", "Post-deployment verification failed")

    assert proposal.status == RepairStatus.ROLLED_BACK
    assert target.read_bytes() == original_content
    assert proposal.rolled_back_by == "operator"
    assert proposal.rolled_back_at is not None

    events = [
        json.loads(line) for line in engine.audit_file.read_text(encoding="utf-8").splitlines()
    ]

    assert [event["event"] for event in events] == [
        "REPAIR_APPROVED",
        "REPAIR_APPLIED",
        "REPAIR_ROLLED_BACK",
    ]


def test_rollback_persists_rolled_back_status(tmp_path):
    proposal, engine, _ = build_validated_proposal(tmp_path)

    engine.approve(proposal, "reviewer", "Approved after review")
    engine.apply(proposal, "operator")
    engine.rollback(proposal, "operator", "Verification failed")

    stored = engine.repository.get(proposal.repair_id)

    assert stored is not None
    assert stored["status"] == "ROLLED_BACK"
    assert stored["rolled_back_by"] == "operator"
    assert stored["rolled_back_at"] == proposal.rolled_back_at


def test_repository_reload_preserves_latest_lifecycle_state(tmp_path):
    proposal, engine, _ = build_validated_proposal(tmp_path)

    engine.approve(proposal, "reviewer", "Approved after review")
    engine.apply(proposal, "operator")

    reopened_repository = RepairRepository(engine.repository.repository_path)
    stored = reopened_repository.get(proposal.repair_id)

    assert stored is not None
    assert stored["status"] == "APPLIED"
    assert stored["repair_id"] == proposal.repair_id
    assert stored["incident_id"] == proposal.incident_id


def test_rollback_rejects_modified_target_file(tmp_path):
    proposal, engine, target = build_validated_proposal(tmp_path)

    engine.approve(proposal, "reviewer", "Approved after review")
    engine.apply(proposal, "operator")

    target.write_text("def later_change():\n    return 500\n", encoding="utf-8")

    with pytest.raises(RuntimeError, match="changed after repair application"):
        engine.rollback(proposal, "operator", "Attempt rollback")


def test_rollback_rejects_modified_backup(tmp_path):
    proposal, engine, _ = build_validated_proposal(tmp_path)

    engine.approve(proposal, "reviewer", "Approved after review")
    engine.apply(proposal, "operator")

    backup = engine.backup_dir / f"{proposal.repair_id}_customer_generator.py.bak"
    backup.write_text("tampered backup\n", encoding="utf-8")

    with pytest.raises(RuntimeError, match="Backup integrity check failed"):
        engine.rollback(proposal, "operator", "Attempt rollback")


def test_rollback_requires_applied_status(tmp_path):
    proposal, engine, _ = build_validated_proposal(tmp_path)

    with pytest.raises(ValueError, match="Only APPLIED"):
        engine.rollback(proposal, "operator", "Attempt rollback")


def test_rolled_back_repair_cannot_be_applied_again(tmp_path):
    proposal, engine, target = build_validated_proposal(tmp_path)
    original_content = target.read_bytes()

    engine.approve(proposal, "reviewer", "Approved after review")
    engine.apply(proposal, "operator")
    engine.rollback(proposal, "operator", "Rollback test")

    assert target.read_bytes() == original_content

    with pytest.raises(ValueError, match="Only APPROVED"):
        engine.apply(proposal, "operator")
