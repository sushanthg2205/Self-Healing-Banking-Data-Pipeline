import pytest

from src.code_repair.repair_repository import (
    RepairConcurrencyError,
    RepairRepository,
)
from src.orchestration.models import WorkflowRun
from src.orchestration.workflow_repository import (
    WorkflowConcurrencyError,
    WorkflowRepository,
)


def test_workflow_persists_across_repository_instances_and_rejects_stale_updates(
    tmp_path,
):
    repository_path = tmp_path / "workflows" / "workflow_runs.json"

    first_repository = WorkflowRepository(repository_path)
    second_repository = WorkflowRepository(repository_path)

    workflow = WorkflowRun(
        batch_id="BATCH-LIFECYCLE-001",
        repair_ids=["REP-LIFECYCLE-001"],
        incident_ids=["INC-LIFECYCLE-001"],
    )

    stale_record = workflow.to_dict()

    first_saved = first_repository.save(workflow)

    assert first_saved["version"] == 1
    assert workflow.version == 1

    # Simulate a service restart by using a new repository instance.
    reloaded = second_repository.get(workflow.workflow_id)

    assert reloaded is not None
    assert reloaded["workflow_id"] == workflow.workflow_id
    assert reloaded["batch_id"] == "BATCH-LIFECYCLE-001"
    assert reloaded["repair_ids"] == ["REP-LIFECYCLE-001"]
    assert reloaded["incident_ids"] == ["INC-LIFECYCLE-001"]
    assert reloaded["version"] == 1

    reloaded["current_stage"] = "RELOADED_AND_UPDATED"

    second_saved = second_repository.save(reloaded)

    assert second_saved["version"] == 2

    persisted = first_repository.get(workflow.workflow_id)

    assert persisted is not None
    assert persisted["current_stage"] == "RELOADED_AND_UPDATED"
    assert persisted["version"] == 2

    with pytest.raises(WorkflowConcurrencyError, match="Stale workflow update"):
        first_repository.save(stale_record)


def test_repair_persists_across_repository_instances_and_rejects_stale_updates(
    tmp_path,
):
    repository_path = tmp_path / "repairs" / "repair_repository.json"

    first_repository = RepairRepository(repository_path)
    second_repository = RepairRepository(repository_path)

    proposal = {
        "repair_id": "REP-LIFECYCLE-001",
        "incident_id": "INC-LIFECYCLE-001",
        "status": "DRAFT",
        "created_at": "2026-12-22T10:00:00+00:00",
        "version": 0,
    }

    stale_proposal = dict(proposal)

    first_saved = first_repository.save(proposal)

    assert first_saved["version"] == 1

    # Simulate a service restart using another repository instance.
    reloaded = second_repository.get("REP-LIFECYCLE-001")

    assert reloaded is not None
    assert reloaded["repair_id"] == "REP-LIFECYCLE-001"
    assert reloaded["incident_id"] == "INC-LIFECYCLE-001"
    assert reloaded["status"] == "DRAFT"
    assert reloaded["version"] == 1

    reloaded["status"] = "VALIDATED"

    second_saved = second_repository.save(reloaded)

    assert second_saved["version"] == 2

    persisted = first_repository.get("REP-LIFECYCLE-001")

    assert persisted is not None
    assert persisted["status"] == "VALIDATED"
    assert persisted["version"] == 2

    with pytest.raises(RepairConcurrencyError, match="Stale repair"):
        first_repository.save(stale_proposal)


def test_workflow_and_repair_repositories_keep_independent_versions(tmp_path):
    workflow_repository = WorkflowRepository(tmp_path / "workflows" / "workflow_runs.json")
    repair_repository = RepairRepository(tmp_path / "repairs" / "repair_repository.json")

    workflow = WorkflowRun(
        batch_id="BATCH-INDEPENDENT-001",
        repair_ids=["REP-INDEPENDENT-001"],
        incident_ids=["INC-INDEPENDENT-001"],
    )

    proposal = {
        "repair_id": "REP-INDEPENDENT-001",
        "incident_id": "INC-INDEPENDENT-001",
        "status": "DRAFT",
        "created_at": "2026-12-22T10:00:00+00:00",
        "version": 0,
    }

    saved_workflow = workflow_repository.save(workflow)
    saved_proposal = repair_repository.save(proposal)

    assert saved_workflow["version"] == 1
    assert saved_proposal["version"] == 1

    updated_workflow = workflow_repository.get(workflow.workflow_id)
    updated_proposal = repair_repository.get("REP-INDEPENDENT-001")

    assert updated_workflow is not None
    assert updated_proposal is not None

    updated_workflow["current_stage"] = "SECOND_UPDATE"
    updated_proposal["status"] = "APPROVED"

    workflow_repository.save(updated_workflow)
    repair_repository.save(updated_proposal)

    assert workflow_repository.get(workflow.workflow_id)["version"] == 2
    assert repair_repository.get("REP-INDEPENDENT-001")["version"] == 2


def test_persistence_lifecycle_records_are_listable_and_countable(tmp_path):
    workflow_repository = WorkflowRepository(tmp_path / "workflows" / "workflow_runs.json")
    repair_repository = RepairRepository(tmp_path / "repairs" / "repair_repository.json")

    workflow = WorkflowRun(
        batch_id="BATCH-LIST-001",
        repair_ids=["REP-LIST-001"],
        incident_ids=["INC-LIST-001"],
    )

    proposal = {
        "repair_id": "REP-LIST-001",
        "incident_id": "INC-LIST-001",
        "status": "DRAFT",
        "created_at": "2026-12-22T10:00:00+00:00",
        "version": 0,
    }

    workflow_repository.save(workflow)
    repair_repository.save(proposal)

    assert workflow_repository.count() == 1
    assert repair_repository.count() == 1

    workflows = workflow_repository.list_all(batch_id="BATCH-LIST-001")
    proposals = repair_repository.list_all(
        status="DRAFT",
        incident_id="INC-LIST-001",
    )

    assert len(workflows) == 1
    assert workflows[0]["workflow_id"] == workflow.workflow_id

    assert len(proposals) == 1
    assert proposals[0]["repair_id"] == "REP-LIST-001"
