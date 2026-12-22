from datetime import UTC, datetime

import pytest

from src.monitoring.models import (
    EventSeverity,
    MetricPoint,
    OperationalEvent,
)


def test_metric_point_creates_unique_id():
    first = MetricPoint(metric_name="pipeline_duration", value=12.5)
    second = MetricPoint(metric_name="pipeline_duration", value=15.0)

    assert first.metric_id.startswith("MET-")
    assert first.metric_id != second.metric_id


def test_metric_point_serializes_correctly():
    timestamp = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
    metric = MetricPoint(
        metric_name="incident_count",
        value=8,
        unit="incidents",
        dimensions={"environment": "local"},
        timestamp=timestamp,
    )

    result = metric.to_dict()

    assert result["metric_name"] == "incident_count"
    assert result["value"] == 8
    assert result["unit"] == "incidents"
    assert result["dimensions"] == {"environment": "local"}
    assert result["timestamp"] == timestamp.isoformat()


@pytest.mark.parametrize("metric_name", ["", "   ", None])
def test_metric_rejects_invalid_name(metric_name):
    with pytest.raises(ValueError, match="Metric name"):
        MetricPoint(metric_name=metric_name, value=1)


@pytest.mark.parametrize("value", [True, float("inf"), float("-inf"), float("nan")])
def test_metric_rejects_invalid_value(value):
    with pytest.raises(ValueError):
        MetricPoint(metric_name="test_metric", value=value)


def test_metric_rejects_naive_timestamp():
    with pytest.raises(ValueError, match="timezone-aware"):
        MetricPoint(
            metric_name="test_metric",
            value=1,
            timestamp=datetime(2026, 12, 21),
        )


def test_metric_rejects_invalid_dimensions():
    with pytest.raises(ValueError, match="dimension"):
        MetricPoint(
            metric_name="test_metric",
            value=1,
            dimensions={"environment": ""},
        )


def test_operational_event_serializes_correctly():
    timestamp = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
    event = OperationalEvent(
        event_type="INCIDENT_DETECTED",
        component="data_quality_monitor",
        message="Invalid transaction amounts detected.",
        severity=EventSeverity.ERROR,
        workflow_id="WF-TEST001",
        batch_id="batch_test",
        details={"incident_count": 3},
        occurred_at=timestamp,
    )

    result = event.to_dict()

    assert result["event_type"] == "INCIDENT_DETECTED"
    assert result["severity"] == "ERROR"
    assert result["workflow_id"] == "WF-TEST001"
    assert result["batch_id"] == "batch_test"
    assert result["details"]["incident_count"] == 3
    assert result["occurred_at"] == timestamp.isoformat()


def test_operational_event_defaults_to_info():
    event = OperationalEvent(
        event_type="PIPELINE_STARTED",
        component="lakehouse",
        message="Pipeline execution started.",
    )

    assert event.severity == EventSeverity.INFO
    assert event.event_id.startswith("EVT-")


def test_operational_event_rejects_invalid_severity():
    with pytest.raises(ValueError, match="Severity"):
        OperationalEvent(
            event_type="PIPELINE_FAILED",
            component="lakehouse",
            message="Pipeline failed.",
            severity="INVALID",
        )


def test_operational_event_rejects_naive_timestamp():
    with pytest.raises(ValueError, match="timezone-aware"):
        OperationalEvent(
            event_type="PIPELINE_STARTED",
            component="lakehouse",
            message="Pipeline started.",
            occurred_at=datetime(2026, 12, 21),
        )


def test_operational_event_rejects_empty_component():
    with pytest.raises(ValueError, match="component"):
        OperationalEvent(
            event_type="PIPELINE_STARTED",
            component=" ",
            message="Pipeline started.",
        )
