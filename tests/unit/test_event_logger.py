import json

import pytest

from src.monitoring.event_logger import OperationalEventLogger
from src.monitoring.models import EventSeverity, OperationalEvent


def build_event(**kwargs):
    defaults = {
        "event_type": "PIPELINE_STARTED",
        "component": "lakehouse",
        "message": "Pipeline execution started.",
        "workflow_id": "WF-TEST001",
        "batch_id": "batch_test",
    }
    defaults.update(kwargs)
    return OperationalEvent(**defaults)


def test_log_event_writes_jsonl_record(tmp_path):
    logger = OperationalEventLogger(tmp_path / "events.jsonl")

    result = logger.log_event(build_event())

    lines = logger.log_path.read_text(encoding="utf-8").splitlines()
    stored = json.loads(lines[0])

    assert len(lines) == 1
    assert stored["event_id"] == result["event_id"]
    assert stored["event_type"] == "PIPELINE_STARTED"
    assert stored["workflow_id"] == "WF-TEST001"


def test_log_creates_event_from_arguments(tmp_path):
    logger = OperationalEventLogger(tmp_path / "events.jsonl")

    result = logger.log(
        event_type="INCIDENT_DETECTED",
        component="data_quality",
        message="Quality incidents detected.",
        severity=EventSeverity.WARNING,
        details={"incident_count": 3},
    )

    assert result["event_type"] == "INCIDENT_DETECTED"
    assert result["severity"] == "WARNING"
    assert result["details"]["incident_count"] == 3


def test_logger_creates_parent_directory(tmp_path):
    path = tmp_path / "nested" / "logs" / "events.jsonl"

    OperationalEventLogger(path)

    assert path.parent.exists()


def test_read_events_returns_all_records(tmp_path):
    logger = OperationalEventLogger(tmp_path / "events.jsonl")
    logger.log_event(build_event())
    logger.log_event(
        build_event(
            event_type="PIPELINE_COMPLETED",
            message="Pipeline completed.",
        )
    )

    assert logger.count() == 2
    assert len(logger.read_events()) == 2


def test_read_events_filters_by_event_type(tmp_path):
    logger = OperationalEventLogger(tmp_path / "events.jsonl")
    logger.log_event(build_event())
    logger.log_event(
        build_event(
            event_type="INCIDENT_DETECTED",
            message="Incident detected.",
        )
    )

    results = logger.read_events(event_type="INCIDENT_DETECTED")

    assert len(results) == 1
    assert results[0]["event_type"] == "INCIDENT_DETECTED"


def test_read_events_filters_by_workflow_and_batch(tmp_path):
    logger = OperationalEventLogger(tmp_path / "events.jsonl")
    logger.log_event(build_event())
    logger.log_event(
        build_event(
            workflow_id="WF-OTHER",
            batch_id="batch_other",
        )
    )

    results = logger.read_events(
        workflow_id="WF-TEST001",
        batch_id="batch_test",
    )

    assert len(results) == 1
    assert results[0]["workflow_id"] == "WF-TEST001"


def test_read_events_filters_by_severity(tmp_path):
    logger = OperationalEventLogger(tmp_path / "events.jsonl")
    logger.log_event(build_event(severity=EventSeverity.INFO))
    logger.log_event(
        build_event(
            event_type="PIPELINE_FAILED",
            severity=EventSeverity.CRITICAL,
        )
    )

    results = logger.read_events(severity="CRITICAL")

    assert len(results) == 1
    assert results[0]["severity"] == "CRITICAL"


def test_read_events_rejects_unsupported_severity(tmp_path):
    logger = OperationalEventLogger(tmp_path / "events.jsonl")

    with pytest.raises(ValueError, match="Unsupported"):
        logger.read_events(severity="INVALID")


def test_read_events_rejects_corrupted_jsonl(tmp_path):
    path = tmp_path / "events.jsonl"
    path.write_text("{invalid json}\n", encoding="utf-8")
    logger = OperationalEventLogger(path)

    with pytest.raises(ValueError, match="line 1"):
        logger.read_events()


def test_log_event_rejects_invalid_object(tmp_path):
    logger = OperationalEventLogger(tmp_path / "events.jsonl")

    with pytest.raises(TypeError, match="OperationalEvent"):
        logger.log_event({"event_type": "INVALID"})
