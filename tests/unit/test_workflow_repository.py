"""Tests for persistent workflow repository."""

import json

import pytest

from src.orchestration.models import WorkflowRun, WorkflowStatus
from src.orchestration.workflow_repository import (
    WorkflowRepository,
    WorkflowRepositoryError,
)


@pytest.fixture
def repository(tmp_path):
    return WorkflowRepository(tmp_path / "workflow_runs.json")


def test_save_new_workflow(repository):
    workflow = WorkflowRun(batch_id="BATCH001")

    result = repository.save(workflow)

    assert result["workflow_id"] == workflow.workflow_id
    assert repository.count() == 1


def test_get_workflow_by_id(repository):
    workflow = WorkflowRun(batch_id="BATCH001")
    repository.save(workflow)

    result = repository.get(workflow.workflow_id)

    assert result is not None
    assert result["batch_id"] == "BATCH001"


def test_get_missing_workflow_returns_none(repository):
    assert repository.get("WF-NOTFOUND") is None


def test_update_existing_workflow(repository):
    workflow = WorkflowRun(batch_id="BATCH001")
    repository.save(workflow)

    workflow.transition(WorkflowStatus.RUNNING)
    workflow.current_stage = "INVESTIGATION"
    repository.save(workflow)

    result = repository.get(workflow.workflow_id)

    assert result["status"] == "RUNNING"
    assert result["current_stage"] == "INVESTIGATION"
    assert repository.count() == 1


def test_list_workflows_by_status(repository):
    first = WorkflowRun(batch_id="BATCH001")
    second = WorkflowRun(batch_id="BATCH002")
    second.transition(WorkflowStatus.RUNNING)

    repository.save(first)
    repository.save(second)

    results = repository.list_all(status="RUNNING")

    assert len(results) == 1
    assert results[0]["workflow_id"] == second.workflow_id


def test_list_workflows_by_batch(repository):
    first = WorkflowRun(batch_id="BATCH001")
    second = WorkflowRun(batch_id="BATCH002")

    repository.save(first)
    repository.save(second)

    results = repository.list_all(batch_id="BATCH001")

    assert len(results) == 1
    assert results[0]["batch_id"] == "BATCH001"


def test_repository_survives_new_instance(tmp_path):
    path = tmp_path / "workflow_runs.json"
    first_repository = WorkflowRepository(path)

    workflow = WorkflowRun(batch_id="BATCH001")
    first_repository.save(workflow)

    second_repository = WorkflowRepository(path)

    assert second_repository.get(workflow.workflow_id) is not None


def test_invalid_status_is_rejected(repository):
    workflow = WorkflowRun(batch_id="BATCH001")
    record = workflow.to_dict()
    record["status"] = "UNKNOWN"

    with pytest.raises(WorkflowRepositoryError, match="Unsupported workflow status"):
        repository.save(record)


def test_invalid_workflow_record_is_rejected(repository):
    with pytest.raises(WorkflowRepositoryError, match="missing fields"):
        repository.save({"workflow_id": "WF-INVALID"})


def test_empty_workflow_id_is_rejected(repository):
    workflow = WorkflowRun(batch_id="BATCH001")
    record = workflow.to_dict()
    record["workflow_id"] = ""

    with pytest.raises(WorkflowRepositoryError, match="Workflow ID"):
        repository.save(record)


def test_invalid_repository_json_is_rejected(tmp_path):
    path = tmp_path / "workflow_runs.json"
    path.write_text("{invalid json", encoding="utf-8")
    repository = WorkflowRepository(path)

    with pytest.raises(WorkflowRepositoryError, match="invalid JSON"):
        repository.count()


def test_repository_file_contains_valid_json(repository):
    workflow = WorkflowRun(batch_id="BATCH001")
    repository.save(workflow)

    data = json.loads(repository.repository_path.read_text(encoding="utf-8"))

    assert workflow.workflow_id in data
    assert data[workflow.workflow_id]["status"] == "PENDING"
