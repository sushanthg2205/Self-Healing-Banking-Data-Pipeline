"""Tests for notification integration with banking recovery workflows."""

from pathlib import Path
from types import SimpleNamespace

from src.orchestration.models import WorkflowStatus
from src.orchestration.workflow_engine import (
    BankingRecoveryWorkflow,
    WorkflowExecutionError,
)
from src.orchestration.workflow_repository import WorkflowRepository


class FakeIncidentStore:
    """Provide isolated incident storage for workflow tests."""

    def __init__(self, incidents=None):
        self.incidents = list(incidents or [])
        self.updated = []

    def get_incidents(self):
        return self.incidents

    def update_status(self, incident_id, new_status):
        self.updated.append((incident_id, new_status))


class FakeInvestigator:
    """Return simple investigation results."""

    def investigate_many(self, incidents):
        return [SimpleNamespace(incident_id=incident["incident_id"]) for incident in incidents]


class FakeReportWriter:
    """Return a predictable investigation report path."""

    def write_report(self, investigations, batch_id):
        return Path("investigation_report.json")


class FakeProposalGenerator:
    """Return configured repair proposals."""

    def __init__(self, proposals=None):
        self.proposals = proposals or []

    def generate_from_report(self, report_path):
        return self.proposals, Path("proposals_report.json")


class FakeNotificationService:
    """Record notification requests without external delivery."""

    def __init__(self, failing_methods=None):
        self.calls = []
        self.failing_methods = set(failing_methods or [])

    def _send(self, method, item):
        self.calls.append((method, item))

        if method in self.failing_methods:
            raise ConnectionError(f"{method} provider unavailable")

        return {
            "notification_id": f"NOT-{len(self.calls):03d}",
            "provider": "test",
            "status": "ACCEPTED",
            "accepted": True,
            "delivered": False,
        }

    def notify_incident(self, incident):
        return self._send("notify_incident", incident)

    def notify_repair_approval_required(self, proposal):
        return self._send("notify_repair_approval_required", proposal)

    def notify_workflow_completed(self, workflow):
        return self._send("notify_workflow_completed", workflow)

    def notify_workflow_failed(self, workflow):
        return self._send("notify_workflow_failed", workflow)


def make_incident(incident_id="INC-NOTIFY-001"):
    """Create a representative incident."""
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
        "detected_at": "2026-12-22T10:00:00+00:00",
        "status": "OPEN",
    }


def make_engine(
    tmp_path,
    notification_service,
    new_incidents=None,
    proposals=None,
    monitor_failure=None,
):
    """Build a workflow with isolated dependencies."""

    incident_store = FakeIncidentStore()

    def monitor_runner(**kwargs):
        if monitor_failure:
            raise RuntimeError(monitor_failure)

        incident_store.incidents.extend(new_incidents or [])

        return {
            "batch_id": "BATCH-NOTIFY-001",
            "quality_summary": {
                "total_incidents": len(new_incidents or []),
            },
        }

    engine = BankingRecoveryWorkflow(
        monitor_runner=monitor_runner,
        incident_store=incident_store,
        investigator=FakeInvestigator(),
        report_writer=FakeReportWriter(),
        proposal_generator=FakeProposalGenerator(proposals),
        workflow_repository=WorkflowRepository(tmp_path / "workflow_runs.json"),
        notification_service=notification_service,
    )

    return engine, incident_store


def make_proposal(repair_id="REP-NOTIFY-001"):
    """Create a representative draft repair proposal."""
    return SimpleNamespace(
        repair_id=repair_id,
        status=SimpleNamespace(value="DRAFT"),
    )


def test_completed_workflow_sends_completion_notification(tmp_path):
    """A workflow without new incidents sends a completion notification."""
    notifications = FakeNotificationService()

    engine, _ = make_engine(
        tmp_path,
        notification_service=notifications,
    )

    result = engine.run()

    assert result.status == WorkflowStatus.COMPLETED
    assert len(notifications.calls) == 1
    assert notifications.calls[0][0] == "notify_workflow_completed"

    notification_results = result.stage_results["notifications"]

    assert notification_results["attempted"] == 1
    assert notification_results["submitted"] == 1
    assert notification_results["failed"] == 0


def test_new_incident_and_proposal_send_notifications(tmp_path):
    """New incidents and generated proposals trigger their respective alerts."""
    incident = make_incident()
    proposal = make_proposal()
    notifications = FakeNotificationService()

    engine, _ = make_engine(
        tmp_path,
        notification_service=notifications,
        new_incidents=[incident],
        proposals=[proposal],
    )

    result = engine.run()

    assert result.status == WorkflowStatus.WAITING_FOR_APPROVAL

    methods = [method for method, _ in notifications.calls]

    assert methods == [
        "notify_incident",
        "notify_repair_approval_required",
    ]

    notification_results = result.stage_results["notifications"]

    assert notification_results["attempted"] == 2
    assert notification_results["submitted"] == 2
    assert notification_results["failed"] == 0

    # Waiting for approval is not a completed workflow.
    assert "notify_workflow_completed" not in methods


def test_notification_failure_does_not_fail_workflow(tmp_path):
    """A notification provider failure does not interrupt workflow execution."""
    notifications = FakeNotificationService(failing_methods={"notify_workflow_completed"})

    engine, _ = make_engine(
        tmp_path,
        notification_service=notifications,
    )

    result = engine.run()

    assert result.status == WorkflowStatus.COMPLETED

    notification_results = result.stage_results["notifications"]

    assert notification_results["attempted"] == 1
    assert notification_results["submitted"] == 0
    assert notification_results["failed"] == 1
    assert "ConnectionError" in notification_results["errors"][0]["error"]


def test_workflow_failure_sends_failure_notification(tmp_path):
    """A failed workflow attempts to send a failure notification."""
    notifications = FakeNotificationService()

    engine, _ = make_engine(
        tmp_path,
        notification_service=notifications,
        monitor_failure="Monitoring service unavailable",
    )

    try:
        engine.run()
        raise AssertionError("Expected WorkflowExecutionError.")
    except WorkflowExecutionError as error:
        failed_workflow = error.workflow

    assert failed_workflow.status == WorkflowStatus.FAILED
    assert "Monitoring service unavailable" in failed_workflow.error

    assert len(notifications.calls) == 1
    method, payload = notifications.calls[0]

    assert method == "notify_workflow_failed"
    assert payload["workflow_id"] == failed_workflow.workflow_id
    assert payload["status"] == "FAILED"
    assert "Monitoring service unavailable" in payload["error"]


def test_failure_notification_error_does_not_replace_workflow_error(tmp_path):
    """A failure-alert error never hides the original workflow exception."""
    notifications = FakeNotificationService(failing_methods={"notify_workflow_failed"})

    engine, _ = make_engine(
        tmp_path,
        notification_service=notifications,
        monitor_failure="Original monitoring failure",
    )

    try:
        engine.run()
        raise AssertionError("Expected WorkflowExecutionError.")
    except WorkflowExecutionError as error:
        failed_workflow = error.workflow
        original_error = str(error)

    assert failed_workflow.status == WorkflowStatus.FAILED
    assert "Original monitoring failure" in original_error

    notification_results = failed_workflow.stage_results["notifications"]

    assert notification_results["failed"] == 1
    assert "notify_workflow_failed" in notification_results["errors"][0]["method"]


def test_workflow_without_notification_service_remains_supported(tmp_path):
    """Existing workflows can still run without notification configuration."""
    engine, _ = make_engine(
        tmp_path,
        notification_service=None,
    )

    result = engine.run()

    assert result.status == WorkflowStatus.COMPLETED
    assert "notifications" not in result.stage_results
