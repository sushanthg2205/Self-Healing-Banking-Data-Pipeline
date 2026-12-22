from pathlib import Path

import pytest

from src.code_repair.models import (
    RepairProposal,
    RepairStatus,
    RepairValidation,
    RepairVerification,
)
from src.code_repair.recovery_service import RepairRecoveryService
from src.code_repair.repair_repository import RepairRepository


def create_service(tmp_path: Path) -> RepairRecoveryService:
    """Create an isolated recovery service for testing."""
    project_root = tmp_path / "project"
    (project_root / "src").mkdir(parents=True)

    target = project_root / "src" / "example.py"
    target.write_text('"""Original example module."""\nVALUE = 1\n', encoding="utf-8")

    repository = RepairRepository(repository_path=tmp_path / "repair_repository.json")

    return RepairRecoveryService(
        project_root=project_root,
        repository=repository,
    )


def create_proposal() -> RepairProposal:
    """Create a minimal valid repair proposal."""
    return RepairProposal(
        incident_id="INC-TEST-001",
        rule_id="CU004",
        dataset_name="customers",
        repair_type="foreign_key_validation",
        title="Correct customer branch references",
        root_cause="Invalid branch references",
        proposed_change="Validate branch references before ingestion",
        target_files=["src/example.py"],
        risk_level="MEDIUM",
        rationale="Protect referential integrity",
    )


def test_persisted_proposal_can_be_loaded(tmp_path):
    service = create_service(tmp_path)
    proposal = create_proposal()

    service.repository.save(proposal)

    loaded = service.get_proposal(proposal.repair_id)

    assert loaded.repair_id == proposal.repair_id
    assert loaded.incident_id == proposal.incident_id
    assert loaded.status == RepairStatus.DRAFT


def test_list_proposals_returns_persisted_proposals(tmp_path):
    service = create_service(tmp_path)

    first = create_proposal()
    second = create_proposal()
    second.incident_id = "INC-TEST-002"

    service.repository.save(first)
    service.repository.save(second)

    proposals = service.list_proposals()

    assert len(proposals) == 2
    assert {item.repair_id for item in proposals} == {
        first.repair_id,
        second.repair_id,
    }


def test_list_proposals_supports_status_filter(tmp_path):
    service = create_service(tmp_path)

    draft = create_proposal()
    validated = create_proposal()
    validated.status = RepairStatus.VALIDATED

    service.repository.save(draft)
    service.repository.save(validated)

    results = service.list_proposals(status="VALIDATED")

    assert len(results) == 1
    assert results[0].repair_id == validated.repair_id


def test_nested_validation_and_verification_are_reconstructed(tmp_path):
    service = create_service(tmp_path)
    proposal = create_proposal()

    proposal.validation = RepairValidation(
        passed=True,
        checks=["AST parse", "Ruff"],
        errors=[],
        command_results=[],
        validated_at="2026-12-21T12:00:00+00:00",
    )

    proposal.verification = RepairVerification(
        status="PASSED",
        command=["python", "-m", "pytest"],
        test_paths=["tests"],
        exit_code=0,
        passed_count=10,
        failed_count=0,
        duration_seconds=1.25,
        stdout="10 passed",
        stderr="",
        started_at="2026-12-21T12:01:00+00:00",
        completed_at="2026-12-21T12:01:01+00:00",
        timed_out=False,
    )

    service.repository.save(proposal)

    loaded = service.get_proposal(proposal.repair_id)

    assert isinstance(loaded.validation, RepairValidation)
    assert loaded.validation.passed is True
    assert isinstance(loaded.verification, RepairVerification)
    assert loaded.verification.status == "PASSED"
    assert loaded.verification.passed_count == 10


def test_missing_proposal_raises_key_error(tmp_path):
    service = create_service(tmp_path)

    with pytest.raises(KeyError, match="Repair proposal not found"):
        service.get_proposal("REP-DOES-NOT-EXIST")


def test_validate_patch_accepts_approved_target_without_modifying_source(
    tmp_path,
):
    service = create_service(tmp_path)
    proposal = create_proposal()
    service.repository.save(proposal)

    patch_file = tmp_path / "proposed_example.py"
    patch_file.write_text(
        '"""Updated example module."""\nVALUE = 2\n',
        encoding="utf-8",
    )

    original_file = service.project_root / "src" / "example.py"
    original_content = original_file.read_text(encoding="utf-8")

    result = service.validate_patch(
        repair_id=proposal.repair_id,
        target_file="src/example.py",
        patch_file=patch_file,
    )

    assert result.status == RepairStatus.VALIDATED
    assert result.validation is not None
    assert result.validation.passed is True
    assert original_file.read_text(encoding="utf-8") == original_content

    persisted = service.get_proposal(proposal.repair_id)
    assert persisted.status == RepairStatus.VALIDATED


def test_validate_patch_rejects_unapproved_target(tmp_path):
    service = create_service(tmp_path)
    proposal = create_proposal()
    service.repository.save(proposal)

    patch_file = tmp_path / "proposed_example.py"
    patch_file.write_text("VALUE = 2\n", encoding="utf-8")

    with pytest.raises(ValueError, match="not approved"):
        service.validate_patch(
            repair_id=proposal.repair_id,
            target_file="src/another_file.py",
            patch_file=patch_file,
        )

    persisted = service.get_proposal(proposal.repair_id)
    assert persisted.status == RepairStatus.DRAFT


def test_validate_patch_rejects_missing_patch_file(tmp_path):
    service = create_service(tmp_path)
    proposal = create_proposal()
    service.repository.save(proposal)

    with pytest.raises(FileNotFoundError, match="Proposed patch file not found"):
        service.validate_patch(
            repair_id=proposal.repair_id,
            target_file="src/example.py",
            patch_file=tmp_path / "missing.py",
        )


def test_deserialization_rejects_missing_required_fields():
    with pytest.raises(ValueError, match="missing required fields"):
        RepairRecoveryService._deserialize_proposal({"repair_id": "REP-BROKEN"})


def test_service_rejects_nonpositive_verification_timeout(tmp_path):
    project_root = tmp_path / "project"
    project_root.mkdir()

    repository = RepairRepository(repository_path=tmp_path / "repair_repository.json")

    with pytest.raises(ValueError, match="timeout"):
        RepairRecoveryService(
            project_root=project_root,
            repository=repository,
            timeout_seconds=0,
        )
