"""Tests for banking recovery workflow orchestration."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from src.orchestration.models import WorkflowStatus
from src.orchestration.workflow_engine import (
    BankingRecoveryWorkflow,
    WorkflowExecutionError,
)
from src.orchestration.workflow_repository import WorkflowRepository


class FakeIncidentStore:
    def __init__(self, incidents=None):
        self.incidents = list(incidents or [])
        self.updated = []

    def get_incidents(self):
        return self.incidents

    def update_status(self, incident_id, new_status):
        self.updated.append((incident_id, new_status))


class FakeInvestigator:
    def investigate_many(self, incidents):
        return [SimpleNamespace(incident_id=item["incident_id"]) for item in incidents]


class FakeReportWriter:
    def write_report(self, investigations, batch_id):
        return Path("investigation_report.json")


class FakeProposalGenerator:
    def __init__(self, proposals=None):
        self.proposals = proposals or []

    def generate_from_report(self, report_path):
        return self.proposals, Path("proposals_report.json")


def make_incident(incident_id):
    return {
        "incident_id": incident_id,
        "dataset_name": "customers",
        "rule_id": "CU004",
        "rule_type": "foreign_key",
        "severity": "HIGH",
        "affected_rows": 2,
        "total_rows": 100,
        "message": "Invalid branch references.",
        "observed_values": ["INVALID_BRANCH"],
        "evidence": {"invalid_count": 2},
        "detected_at": "2026-12-21T10:00:00+00:00",
        "status": "OPEN",
    }


def make_workflow(
    tmp_path,
    monitor_runner,
    incidents=None,
    new_incidents=None,
    proposals=None,
):
    store = FakeIncidentStore(incidents)

    def runner_with_new_incidents(**kwargs):
        result = monitor_runner(**kwargs)

        # Simulate incidents inserted by this monitoring execution.
        store.incidents.extend(new_incidents or [])

        return result

    workflow = BankingRecoveryWorkflow(
        monitor_runner=runner_with_new_incidents,
        incident_store=store,
        investigator=FakeInvestigator(),
        report_writer=FakeReportWriter(),
        proposal_generator=FakeProposalGenerator(proposals),
        workflow_repository=WorkflowRepository(tmp_path / "workflow_runs.json"),
    )

    return workflow, store


def test_workflow_completes_when_no_new_incidents(tmp_path):
    def runner(**kwargs):
        return {
            "batch_id": "BATCH001",
            "quality_summary": {"total_incidents": 0},
        }

    workflow_engine, _ = make_workflow(tmp_path, runner)

    result = workflow_engine.run()

    assert result.status == WorkflowStatus.COMPLETED
    assert result.incident_ids == []
    assert result.current_stage == "COMPLETED"


def test_workflow_waits_for_approval_after_proposal_generation(tmp_path):
    incident = make_incident("INC001")
    proposal = SimpleNamespace(
        repair_id="REP001",
        status=SimpleNamespace(value="DRAFT"),
    )

    def runner(**kwargs):
        return {
            "batch_id": "BATCH001",
            "quality_summary": {"total_incidents": 1},
        }

    workflow_engine, store = make_workflow(
        tmp_path,
        runner,
        new_incidents=[incident],
        proposals=[proposal],
    )

    result = workflow_engine.run(simulate_failures=True)

    assert result.status == WorkflowStatus.WAITING_FOR_APPROVAL
    assert result.incident_ids == ["INC001"]
    assert result.repair_ids == ["REP001"]
    assert result.stage_results["repair_proposals"]["status_counts"] == {"DRAFT": 1}
    assert result.stage_results["repair_proposals"]["automatic_approval"] is False
    assert store.updated == [("INC001", "INVESTIGATING")]


def test_workflow_does_not_reprocess_existing_incidents(tmp_path):
    old_incident = make_incident("INC001")

    def runner(**kwargs):
        return {
            "batch_id": "BATCH001",
            "quality_summary": {"total_incidents": 0},
        }

    workflow_engine, _ = make_workflow(
        tmp_path,
        runner,
        incidents=[old_incident],
    )

    result = workflow_engine.run()

    assert result.status == WorkflowStatus.COMPLETED
    assert result.incident_ids == []


def test_workflow_persists_its_final_state(tmp_path):
    def runner(**kwargs):
        return {
            "batch_id": "BATCH001",
            "quality_summary": {"total_incidents": 0},
        }

    workflow_engine, _ = make_workflow(tmp_path, runner)

    result = workflow_engine.run()

    saved = workflow_engine.workflow_repository.get(result.workflow_id)

    assert saved is not None
    assert saved["status"] == "COMPLETED"
    assert saved["batch_id"] == "BATCH001"


def test_workflow_records_monitoring_failure(tmp_path):
    def failing_runner(**kwargs):
        raise RuntimeError("Monitoring service unavailable")

    workflow_engine, _ = make_workflow(tmp_path, failing_runner)

    with pytest.raises(WorkflowExecutionError) as error:
        workflow_engine.run()

    failed_workflow = error.value.workflow

    assert failed_workflow.status == WorkflowStatus.FAILED
    assert "Monitoring service unavailable" in failed_workflow.error

    saved = workflow_engine.workflow_repository.get(failed_workflow.workflow_id)

    assert saved["status"] == "FAILED"


def test_workflow_passes_batch_and_simulation_arguments(tmp_path):
    received = {}

    def runner(**kwargs):
        received.update(kwargs)
        return {
            "batch_id": kwargs["batch_id"],
            "quality_summary": {"total_incidents": 0},
        }

    workflow_engine, _ = make_workflow(tmp_path, runner)

    workflow_engine.run(
        batch_id="BATCH123",
        simulate_failures=True,
    )

    assert received == {
        "batch_id": "BATCH123",
        "simulate_failures": True,
    }


def test_workflow_stores_report_paths(tmp_path):
    incident = make_incident("INC002")
    proposal = SimpleNamespace(
        repair_id="REP002",
        status=SimpleNamespace(value="DRAFT"),
    )

    def runner(**kwargs):
        return {
            "batch_id": "BATCH002",
            "quality_summary": {"total_incidents": 1},
        }

    workflow_engine, _ = make_workflow(
        tmp_path,
        runner,
        new_incidents=[incident],
        proposals=[proposal],
    )

    result = workflow_engine.run()

    assert result.investigation_report == "investigation_report.json"
    assert result.proposals_report == "proposals_report.json"
