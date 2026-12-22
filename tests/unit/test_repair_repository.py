"""Tests for persistent repair proposal storage."""

import json
from datetime import UTC, datetime
from enum import StrEnum

import pytest

from src.code_repair.models import RepairProposal, RepairStatus
from src.code_repair.repair_repository import (
    RepairRepository,
    RepairRepositoryError,
)


class ExampleStatus(StrEnum):
    OPEN = "OPEN"


def build_proposal(
    repair_id: str = "REP-TEST-001",
    status: RepairStatus = RepairStatus.DRAFT,
) -> RepairProposal:
    """Build a representative repair proposal."""
    return RepairProposal(
        incident_id="INC-TEST-001",
        rule_id="CU004",
        dataset_name="customers",
        repair_type="foreign_key_validation",
        title="Validate customer branch references",
        root_cause="Invalid branch references were detected.",
        proposed_change="Validate branch references before processing.",
        target_files=["src/generators/customer_generator.py"],
        risk_level="HIGH",
        rationale="Prevent invalid branch references.",
        manual_review_steps=["Review the proposed change."],
        prohibited_actions=["Do not delete customer records."],
        evidence={"invalid_references": 5},
        repair_id=repair_id,
        status=status,
        created_at=datetime.now(UTC),
    )


def test_save_creates_repository_file(tmp_path):
    repository = RepairRepository(tmp_path / "repairs.json")

    record = repository.save(build_proposal())

    assert repository.repository_path.exists()
    assert record["repair_id"] == "REP-TEST-001"
    assert repository.count() == 1


def test_save_persists_enum_and_datetime_values(tmp_path):
    repository = RepairRepository(tmp_path / "repairs.json")
    proposal = build_proposal(status=RepairStatus.DRAFT)

    repository.save(proposal)

    stored = repository.get(proposal.repair_id)

    assert stored["status"] == "DRAFT"
    assert isinstance(stored["created_at"], str)


def test_save_updates_existing_repair_record(tmp_path):
    repository = RepairRepository(tmp_path / "repairs.json")
    proposal = build_proposal()

    repository.save(proposal)
    proposal.status = RepairStatus.VALIDATED
    repository.save(proposal)

    assert repository.count() == 1
    assert repository.get(proposal.repair_id)["status"] == "VALIDATED"


def test_save_many_persists_multiple_proposals(tmp_path):
    repository = RepairRepository(tmp_path / "repairs.json")

    count = repository.save_many(
        [
            build_proposal("REP-TEST-001"),
            build_proposal("REP-TEST-002"),
            build_proposal("REP-TEST-003"),
        ]
    )

    assert count == 3
    assert repository.count() == 3


def test_get_returns_none_for_unknown_repair(tmp_path):
    repository = RepairRepository(tmp_path / "repairs.json")

    assert repository.get("REP-UNKNOWN") is None


def test_list_all_filters_by_status(tmp_path):
    repository = RepairRepository(tmp_path / "repairs.json")
    repository.save_many(
        [
            build_proposal("REP-TEST-001", RepairStatus.DRAFT),
            build_proposal("REP-TEST-002", RepairStatus.VALIDATED),
            build_proposal("REP-TEST-003", RepairStatus.DRAFT),
        ]
    )

    results = repository.list_all(status="DRAFT")

    assert len(results) == 2
    assert all(record["status"] == "DRAFT" for record in results)


def test_list_all_filters_by_incident_id(tmp_path):
    repository = RepairRepository(tmp_path / "repairs.json")

    first = build_proposal("REP-TEST-001")
    second = build_proposal("REP-TEST-002")
    second.incident_id = "INC-OTHER"

    repository.save_many([first, second])

    results = repository.list_all(incident_id="INC-OTHER")

    assert len(results) == 1
    assert results[0]["repair_id"] == "REP-TEST-002"


def test_repository_survives_new_instance(tmp_path):
    repository_path = tmp_path / "repairs.json"

    first_repository = RepairRepository(repository_path)
    first_repository.save(build_proposal())

    second_repository = RepairRepository(repository_path)

    assert second_repository.count() == 1
    assert second_repository.get("REP-TEST-001") is not None


def test_repository_json_is_valid(tmp_path):
    repository = RepairRepository(tmp_path / "repairs.json")
    repository.save(build_proposal())

    with repository.repository_path.open(
        "r",
        encoding="utf-8",
    ) as file:
        records = json.load(file)

    assert isinstance(records, list)
    assert records[0]["repair_id"] == "REP-TEST-001"


def test_invalid_repair_id_is_rejected(tmp_path):
    repository = RepairRepository(tmp_path / "repairs.json")

    with pytest.raises(ValueError, match="repair_id"):
        repository.get("")


def test_corrupted_repository_is_rejected(tmp_path):
    repository_path = tmp_path / "repairs.json"
    repository_path.write_text("{invalid json", encoding="utf-8")

    repository = RepairRepository(repository_path)

    with pytest.raises(RepairRepositoryError, match="Unable to read"):
        repository.count()


def test_repository_rejects_duplicate_ids_in_file(tmp_path):
    repository_path = tmp_path / "repairs.json"
    repository_path.write_text(
        json.dumps(
            [
                {"repair_id": "REP-001"},
                {"repair_id": "REP-001"},
            ]
        ),
        encoding="utf-8",
    )

    repository = RepairRepository(repository_path)

    with pytest.raises(RepairRepositoryError, match="Duplicate repair ID"):
        repository.count()


def test_save_rejects_invalid_record(tmp_path):
    repository = RepairRepository(tmp_path / "repairs.json")

    with pytest.raises(RepairRepositoryError, match="repair_id"):
        repository.save({"title": "Missing repair ID"})


def test_list_all_returns_empty_for_new_repository(tmp_path):
    repository = RepairRepository(tmp_path / "repairs.json")

    assert repository.list_all() == []
    assert repository.count() == 0
