"""Tests for controlled repair proposal generation and validation."""

import json

import pytest

from src.code_repair.models import RepairStatus
from src.code_repair.patch_generator import RepairProposalGenerator
from src.code_repair.repair_repository import RepairRepository

VALID_INVESTIGATION = {
    "incident_id": "INC-TEST001",
    "dataset_name": "customers",
    "rule_id": "CU004",
    "root_cause": "Invalid branch reference.",
    "explanation": "Customer branch does not exist.",
    "evidence": {"invalid_rows": 5},
}

VALID_PATCH = '''"""Customer transformation."""

def validate_branch(branch_id: str) -> str:
    return branch_id
'''


def create_generator(tmp_path):
    """Create a generator with an isolated persistent repository."""
    repository = RepairRepository(tmp_path / "repair_repository.json")

    return RepairProposalGenerator(
        output_dir=tmp_path / "reports",
        project_root=tmp_path,
        repository=repository,
    )


def test_generate_proposal_uses_catalogue_strategy(tmp_path):
    generator = create_generator(tmp_path)

    proposal = generator.generate_proposal(VALID_INVESTIGATION)

    assert proposal.rule_id == "CU004"
    assert proposal.repair_type
    assert proposal.status == RepairStatus.DRAFT
    assert proposal.evidence == {"invalid_rows": 5}


def test_generate_many_creates_one_proposal_per_investigation(tmp_path):
    generator = create_generator(tmp_path)

    proposals = generator.generate_many(
        [
            VALID_INVESTIGATION,
            {
                **VALID_INVESTIGATION,
                "incident_id": "INC-TEST002",
            },
        ]
    )

    assert len(proposals) == 2


def test_generate_proposal_rejects_missing_fields(tmp_path):
    generator = create_generator(tmp_path)

    with pytest.raises(ValueError, match="missing required fields"):
        generator.generate_proposal({"incident_id": "INC-TEST001"})


def test_write_proposals_creates_json_report(tmp_path):
    generator = create_generator(tmp_path)
    proposal = generator.generate_proposal(VALID_INVESTIGATION)

    output = generator.write_proposals([proposal], "INV-TEST.json")

    report = json.loads(output.read_text(encoding="utf-8"))

    assert output.exists()
    assert report["total_proposals"] == 1
    assert report["approval_required"] is True
    assert report["source_files_modified"] is False
    assert report["source_code_executed"] is False
    assert report["validation_summary"]["draft"] == 1


def test_generate_from_report_creates_proposals(tmp_path):
    generator = create_generator(tmp_path)
    report_path = tmp_path / "investigation.json"

    report_path.write_text(
        json.dumps({"investigations": [VALID_INVESTIGATION]}),
        encoding="utf-8",
    )

    proposals, output = generator.generate_from_report(report_path)

    assert len(proposals) == 1
    assert output.exists()


def test_generate_from_report_rejects_missing_report(tmp_path):
    generator = create_generator(tmp_path)

    with pytest.raises(FileNotFoundError):
        generator.generate_from_report(tmp_path / "missing.json")


def test_generate_from_report_rejects_empty_investigations(tmp_path):
    generator = create_generator(tmp_path)
    report_path = tmp_path / "empty.json"
    report_path.write_text(
        json.dumps({"investigations": []}),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="no investigations"):
        generator.generate_from_report(report_path)


def test_generate_proposal_preserves_investigation_evidence(tmp_path):
    generator = create_generator(tmp_path)

    proposal = generator.generate_proposal(VALID_INVESTIGATION)

    assert proposal.evidence == {"invalid_rows": 5}


def test_proposal_without_patch_remains_draft(tmp_path):
    generator = create_generator(tmp_path)

    proposal = generator.generate_proposal(VALID_INVESTIGATION)

    assert proposal.code_patch is None
    assert proposal.validation is None
    assert proposal.status == RepairStatus.DRAFT


def test_valid_patch_changes_status_to_validated(tmp_path):
    generator = create_generator(tmp_path)
    proposal = generator.generate_proposal(VALID_INVESTIGATION)

    generator.validate_proposal(
        proposal,
        "src/generators/customer_generator.py",
        VALID_PATCH,
    )

    assert proposal.status == RepairStatus.VALIDATED
    assert proposal.validation is not None
    assert proposal.validation.passed is True
    assert "python_syntax" in proposal.validation.checks
    assert "ruff_static_analysis" in proposal.validation.checks


def test_invalid_patch_changes_status_to_rejected(tmp_path):
    generator = create_generator(tmp_path)
    proposal = generator.generate_proposal(VALID_INVESTIGATION)

    generator.validate_proposal(
        proposal,
        "src/generators/customer_generator.py",
        "def invalid_function(:\n    pass",
    )

    assert proposal.status == RepairStatus.REJECTED
    assert proposal.validation is not None
    assert proposal.validation.passed is False


def test_unapproved_target_file_is_rejected_before_validation(tmp_path):
    generator = create_generator(tmp_path)
    proposal = generator.generate_proposal(VALID_INVESTIGATION)

    with pytest.raises(ValueError, match="not approved"):
        generator.validate_proposal(
            proposal,
            "src/generators/account_generator.py",
            VALID_PATCH,
        )


def test_supplied_patch_is_validated_by_repair_id(tmp_path):
    generator = create_generator(tmp_path)
    proposal = generator.generate_proposal(VALID_INVESTIGATION)

    generator.validate_supplied_patches(
        [proposal],
        {
            proposal.repair_id: {
                "target_file": "src/generators/customer_generator.py",
                "content": VALID_PATCH,
            }
        },
    )

    assert proposal.status == RepairStatus.VALIDATED


def test_validation_results_are_saved_in_report(tmp_path):
    generator = create_generator(tmp_path)
    proposal = generator.generate_proposal(VALID_INVESTIGATION)

    generator.validate_proposal(
        proposal,
        "src/generators/customer_generator.py",
        VALID_PATCH,
    )

    output = generator.write_proposals([proposal], "INV-TEST.json")
    report = json.loads(output.read_text(encoding="utf-8"))

    saved = report["proposals"][0]

    assert saved["status"] == "VALIDATED"
    assert saved["validation"]["passed"] is True
    assert report["validation_summary"]["validated"] == 1


def test_invalid_patch_is_saved_as_rejected(tmp_path):
    generator = create_generator(tmp_path)
    proposal = generator.generate_proposal(VALID_INVESTIGATION)

    generator.validate_proposal(
        proposal,
        "src/generators/customer_generator.py",
        "def invalid_function(:\n    pass",
    )

    output = generator.write_proposals([proposal], "INV-TEST.json")
    report = json.loads(output.read_text(encoding="utf-8"))

    assert report["proposals"][0]["status"] == "REJECTED"
    assert report["validation_summary"]["rejected"] == 1


def test_generated_draft_is_registered_in_repository(tmp_path):
    generator = create_generator(tmp_path)

    proposal = generator.generate_proposal(VALID_INVESTIGATION)
    saved = generator.repository.get(proposal.repair_id)

    assert saved is not None
    assert saved["status"] == "DRAFT"
    assert saved["incident_id"] == "INC-TEST001"


def test_validated_proposal_updates_repository_record(tmp_path):
    generator = create_generator(tmp_path)
    proposal = generator.generate_proposal(VALID_INVESTIGATION)

    generator.validate_proposal(
        proposal,
        "src/generators/customer_generator.py",
        VALID_PATCH,
    )

    saved = generator.repository.get(proposal.repair_id)

    assert saved is not None
    assert saved["status"] == "VALIDATED"
    assert saved["validation"]["passed"] is True
    assert saved["validated_target_file"] == "src/generators/customer_generator.py"


def test_rejected_proposal_is_registered_with_validation_errors(tmp_path):
    generator = create_generator(tmp_path)
    proposal = generator.generate_proposal(VALID_INVESTIGATION)

    generator.validate_proposal(
        proposal,
        "src/generators/customer_generator.py",
        "def invalid_function(:\n    pass",
    )

    saved = generator.repository.get(proposal.repair_id)

    assert saved is not None
    assert saved["status"] == "REJECTED"
    assert saved["validation"]["passed"] is False
    assert saved["validation"]["errors"]


def test_repository_reload_preserves_generated_proposal(tmp_path):
    generator = create_generator(tmp_path)
    proposal = generator.generate_proposal(VALID_INVESTIGATION)

    reloaded_repository = RepairRepository(tmp_path / "repair_repository.json")
    saved = reloaded_repository.get(proposal.repair_id)

    assert saved is not None
    assert saved["repair_id"] == proposal.repair_id
    assert saved["status"] == "DRAFT"


def test_multiple_generated_proposals_are_registered(tmp_path):
    generator = create_generator(tmp_path)

    proposals = generator.generate_many(
        [
            VALID_INVESTIGATION,
            {
                **VALID_INVESTIGATION,
                "incident_id": "INC-TEST002",
            },
        ]
    )

    assert generator.repository.count() == 2
    assert all(generator.repository.get(proposal.repair_id) is not None for proposal in proposals)
