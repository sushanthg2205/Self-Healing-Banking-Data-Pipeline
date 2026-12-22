"""Tests for repair repository optimistic version checks."""

import json

import pytest

from src.code_repair.models import RepairProposal, RepairStatus
from src.code_repair.repair_repository import (
    RepairConcurrencyError,
    RepairRepository,
    RepairRepositoryError,
)


def build_proposal(repair_id="REP-VERSION-001"):
    return RepairProposal(
        incident_id="INC-001",
        rule_id="CU004",
        dataset_name="customers",
        repair_type="validation",
        title="Validate customer data",
        root_cause="Invalid data detected.",
        proposed_change="Add validation.",
        target_files=["src/generators/customer_generator.py"],
        risk_level="HIGH",
        rationale="Prevent invalid data.",
        repair_id=repair_id,
    )


def test_new_proposal_starts_at_version_one(tmp_path):
    repository = RepairRepository(tmp_path / "repairs.json")
    proposal = build_proposal()

    record = repository.save(proposal)

    assert record["version"] == 1
    assert proposal.version == 1


def test_updated_proposal_increments_version(tmp_path):
    repository = RepairRepository(tmp_path / "repairs.json")
    proposal = build_proposal()

    repository.save(proposal)
    proposal.status = RepairStatus.VALIDATED
    record = repository.save(proposal)

    assert record["version"] == 2
    assert proposal.version == 2


def test_stale_proposal_update_is_rejected(tmp_path):
    repository = RepairRepository(tmp_path / "repairs.json")
    proposal = build_proposal()

    repository.save(proposal)

    stale_copy = build_proposal()
    stale_copy.version = 0

    with pytest.raises(RepairConcurrencyError, match="Stale repair"):
        repository.save(stale_copy)


def test_legacy_record_defaults_to_version_zero(tmp_path):
    path = tmp_path / "repairs.json"
    path.write_text(
        json.dumps([{"repair_id": "REP-LEGACY", "status": "DRAFT"}]),
        encoding="utf-8",
    )

    repository = RepairRepository(path)

    assert repository.get("REP-LEGACY")["version"] == 0


@pytest.mark.parametrize("version", [-1, True, 1.5, "1"])
def test_invalid_version_is_rejected(tmp_path, version):
    path = tmp_path / "repairs.json"
    path.write_text(
        json.dumps([{"repair_id": "REP-INVALID", "version": version}]),
        encoding="utf-8",
    )

    repository = RepairRepository(path)

    with pytest.raises(RepairRepositoryError, match="version"):
        repository.count()


def test_new_proposal_rejects_nonzero_initial_version(tmp_path):
    repository = RepairRepository(tmp_path / "repairs.json")
    proposal = build_proposal()
    proposal.version = 2

    with pytest.raises(RepairConcurrencyError, match="does not exist"):
        repository.save(proposal)
