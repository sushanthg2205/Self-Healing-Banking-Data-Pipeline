"""Tests for workflow repository optimistic versioning."""

import json

import pytest

from src.orchestration.models import WorkflowRun, WorkflowStatus
from src.orchestration.workflow_repository import (
    WorkflowConcurrencyError,
    WorkflowRepository,
    WorkflowRepositoryError,
)


def test_new_workflow_starts_at_persisted_version_one(tmp_path):
    repository = WorkflowRepository(tmp_path / "workflows.json")
    workflow = WorkflowRun(batch_id="BATCH001")

    result = repository.save(workflow)

    assert result["version"] == 1
    assert workflow.version == 1


def test_successful_update_increments_version(tmp_path):
    repository = WorkflowRepository(tmp_path / "workflows.json")
    workflow = WorkflowRun(batch_id="BATCH001")

    repository.save(workflow)
    workflow.transition(WorkflowStatus.RUNNING)
    repository.save(workflow)

    result = repository.get(workflow.workflow_id)

    assert result["version"] == 2
    assert workflow.version == 2


def test_stale_workflow_update_is_rejected(tmp_path):
    repository = WorkflowRepository(tmp_path / "workflows.json")
    workflow = WorkflowRun(batch_id="BATCH001")
    repository.save(workflow)

    stale_record = repository.get(workflow.workflow_id)

    workflow.transition(WorkflowStatus.RUNNING)
    repository.save(workflow)

    stale_record["current_stage"] = "STALE_UPDATE"

    with pytest.raises(WorkflowConcurrencyError, match="Stale workflow update"):
        repository.save(stale_record)

    current = repository.get(workflow.workflow_id)
    assert current["current_stage"] != "STALE_UPDATE"
    assert current["version"] == 2


def test_legacy_record_without_version_is_supported(tmp_path):
    path = tmp_path / "workflows.json"
    workflow = WorkflowRun(batch_id="BATCH001")
    legacy_record = workflow.to_dict()
    legacy_record.pop("version")

    path.write_text(
        json.dumps({workflow.workflow_id: legacy_record}),
        encoding="utf-8",
    )

    repository = WorkflowRepository(path)

    loaded = repository.get(workflow.workflow_id)
    assert loaded["version"] == 0

    result = repository.save(loaded)
    assert result["version"] == 1


@pytest.mark.parametrize("version", [-1, 1.5, True, "2"])
def test_invalid_workflow_version_is_rejected(tmp_path, version):
    repository = WorkflowRepository(tmp_path / "workflows.json")
    workflow = WorkflowRun(batch_id="BATCH001")
    record = workflow.to_dict()
    record["version"] = version

    with pytest.raises(WorkflowRepositoryError, match="version"):
        repository.save(record)
