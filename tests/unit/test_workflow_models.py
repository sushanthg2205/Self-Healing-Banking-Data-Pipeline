"""Tests for workflow lifecycle models."""

import pytest

from src.orchestration.models import WorkflowRun, WorkflowStatus


def test_workflow_starts_in_pending_state():
    workflow = WorkflowRun(batch_id="BATCH001")

    assert workflow.status == WorkflowStatus.PENDING
    assert workflow.current_stage == "INITIALIZED"
    assert workflow.started_at is None
    assert workflow.completed_at is None


def test_workflow_can_transition_to_running():
    workflow = WorkflowRun(batch_id="BATCH001")

    workflow.transition(WorkflowStatus.RUNNING)

    assert workflow.status == WorkflowStatus.RUNNING
    assert workflow.started_at is not None


def test_workflow_can_wait_for_human_approval():
    workflow = WorkflowRun(batch_id="BATCH001")
    workflow.transition(WorkflowStatus.RUNNING)

    workflow.transition(WorkflowStatus.WAITING_FOR_APPROVAL)

    assert workflow.status == WorkflowStatus.WAITING_FOR_APPROVAL


def test_workflow_can_resume_after_approval():
    workflow = WorkflowRun(batch_id="BATCH001")
    workflow.transition(WorkflowStatus.RUNNING)
    workflow.transition(WorkflowStatus.WAITING_FOR_APPROVAL)

    workflow.transition(WorkflowStatus.RUNNING)

    assert workflow.status == WorkflowStatus.RUNNING


def test_completed_workflow_records_completion_time():
    workflow = WorkflowRun(batch_id="BATCH001")
    workflow.transition(WorkflowStatus.RUNNING)

    workflow.transition(WorkflowStatus.COMPLETED)

    assert workflow.status == WorkflowStatus.COMPLETED
    assert workflow.completed_at is not None


def test_failed_workflow_records_completion_time():
    workflow = WorkflowRun(batch_id="BATCH001")
    workflow.transition(WorkflowStatus.RUNNING)

    workflow.transition(WorkflowStatus.FAILED)

    assert workflow.status == WorkflowStatus.FAILED
    assert workflow.completed_at is not None


def test_invalid_transition_is_rejected():
    workflow = WorkflowRun(batch_id="BATCH001")

    with pytest.raises(ValueError, match="Invalid workflow transition"):
        workflow.transition(WorkflowStatus.COMPLETED)


def test_completed_workflow_cannot_restart():
    workflow = WorkflowRun(batch_id="BATCH001")
    workflow.transition(WorkflowStatus.RUNNING)
    workflow.transition(WorkflowStatus.COMPLETED)

    with pytest.raises(ValueError, match="Invalid workflow transition"):
        workflow.transition(WorkflowStatus.RUNNING)


def test_workflow_serialization():
    workflow = WorkflowRun(batch_id="BATCH001")
    result = workflow.to_dict()

    assert result["batch_id"] == "BATCH001"
    assert result["status"] == "PENDING"
    assert result["workflow_id"].startswith("WF-")
    assert isinstance(result["incident_ids"], list)


def test_workflow_requires_valid_status_type():
    workflow = WorkflowRun(batch_id="BATCH001")

    with pytest.raises(TypeError, match="WorkflowStatus"):
        workflow.transition("RUNNING")
