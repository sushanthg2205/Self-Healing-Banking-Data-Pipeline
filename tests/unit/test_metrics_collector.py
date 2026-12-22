import json

import pytest

from src.monitoring.metrics_collector import MetricsCollector
from src.monitoring.models import MetricPoint


def test_record_metric_writes_jsonl_record(tmp_path):
    collector = MetricsCollector(tmp_path / "metrics.jsonl")
    metric = MetricPoint(
        metric_name="pipeline_duration",
        value=12.5,
        unit="seconds",
        dimensions={"pipeline": "banking"},
    )

    result = collector.record_metric(metric)
    stored = json.loads(collector.metrics_path.read_text(encoding="utf-8"))

    assert stored["metric_id"] == result["metric_id"]
    assert stored["metric_name"] == "pipeline_duration"
    assert stored["value"] == 12.5


def test_record_creates_metric_from_arguments(tmp_path):
    collector = MetricsCollector(tmp_path / "metrics.jsonl")

    result = collector.record(
        metric_name="incidents_detected",
        value=5,
        dimensions={"severity": "HIGH"},
    )

    assert result["metric_name"] == "incidents_detected"
    assert result["value"] == 5
    assert result["dimensions"]["severity"] == "HIGH"


def test_collector_creates_parent_directory(tmp_path):
    path = tmp_path / "nested" / "monitoring" / "metrics.jsonl"

    MetricsCollector(path)

    assert path.parent.exists()


def test_record_metric_rejects_invalid_object(tmp_path):
    collector = MetricsCollector(tmp_path / "metrics.jsonl")

    with pytest.raises(TypeError, match="MetricPoint"):
        collector.record_metric({"metric_name": "invalid"})


def test_read_metrics_returns_all_records(tmp_path):
    collector = MetricsCollector(tmp_path / "metrics.jsonl")
    collector.record("pipeline_runs", 1)
    collector.record("pipeline_runs", 2)

    assert collector.count() == 2
    assert len(collector.read_metrics()) == 2


def test_read_metrics_filters_by_name(tmp_path):
    collector = MetricsCollector(tmp_path / "metrics.jsonl")
    collector.record("pipeline_runs", 1)
    collector.record("incidents_detected", 3)

    results = collector.read_metrics(metric_name="incidents_detected")

    assert len(results) == 1
    assert results[0]["value"] == 3


def test_read_metrics_filters_by_dimensions(tmp_path):
    collector = MetricsCollector(tmp_path / "metrics.jsonl")
    collector.record("pipeline_runs", 1, dimensions={"environment": "local"})
    collector.record("pipeline_runs", 2, dimensions={"environment": "test"})

    results = collector.read_metrics(
        metric_name="pipeline_runs",
        dimensions={"environment": "local"},
    )

    assert len(results) == 1
    assert results[0]["value"] == 1


def test_read_metrics_returns_empty_for_missing_file(tmp_path):
    collector = MetricsCollector(tmp_path / "missing.jsonl")

    assert collector.read_metrics() == []
    assert collector.count() == 0


def test_read_metrics_rejects_invalid_metric_name(tmp_path):
    collector = MetricsCollector(tmp_path / "metrics.jsonl")

    with pytest.raises(ValueError, match="metric_name"):
        collector.read_metrics(metric_name=" ")


def test_read_metrics_rejects_invalid_dimensions(tmp_path):
    collector = MetricsCollector(tmp_path / "metrics.jsonl")

    with pytest.raises(ValueError, match="dimensions"):
        collector.read_metrics(dimensions="invalid")


def test_read_metrics_rejects_corrupted_jsonl(tmp_path):
    path = tmp_path / "metrics.jsonl"
    path.write_text("{invalid json}\n", encoding="utf-8")
    collector = MetricsCollector(path)

    with pytest.raises(ValueError, match="line 1"):
        collector.read_metrics()


def test_aggregate_metric_calculates_statistics(tmp_path):
    collector = MetricsCollector(tmp_path / "metrics.jsonl")
    collector.record("pipeline_duration", 10, unit="seconds")
    collector.record("pipeline_duration", 20, unit="seconds")
    collector.record("pipeline_duration", 30, unit="seconds")

    result = collector.aggregate_metric("pipeline_duration")

    assert result["count"] == 3
    assert result["sum"] == 60
    assert result["average"] == 20
    assert result["minimum"] == 10
    assert result["maximum"] == 30
    assert result["unit"] == "seconds"


def test_aggregate_metric_supports_dimension_filter(tmp_path):
    collector = MetricsCollector(tmp_path / "metrics.jsonl")
    collector.record(
        "pipeline_duration",
        10,
        unit="seconds",
        dimensions={"pipeline": "banking"},
    )
    collector.record(
        "pipeline_duration",
        20,
        unit="seconds",
        dimensions={"pipeline": "banking"},
    )
    collector.record(
        "pipeline_duration",
        100,
        unit="seconds",
        dimensions={"pipeline": "payments"},
    )

    result = collector.aggregate_metric(
        "pipeline_duration",
        dimensions={"pipeline": "banking"},
    )

    assert result["count"] == 2
    assert result["average"] == 15
    assert result["dimensions"] == {"pipeline": "banking"}


def test_aggregate_metric_rejects_missing_metric(tmp_path):
    collector = MetricsCollector(tmp_path / "metrics.jsonl")

    with pytest.raises(ValueError, match="No records"):
        collector.aggregate_metric("missing_metric")


def test_aggregate_metric_rejects_mixed_units(tmp_path):
    collector = MetricsCollector(tmp_path / "metrics.jsonl")
    collector.record("duration", 10, unit="seconds")
    collector.record("duration", 5, unit="minutes")

    with pytest.raises(ValueError, match="different units"):
        collector.aggregate_metric("duration")


def test_aggregate_metric_rejects_mixed_dimension_groups(tmp_path):
    collector = MetricsCollector(tmp_path / "metrics.jsonl")
    collector.record("pipeline_runs", 1, dimensions={"pipeline": "banking"})
    collector.record("pipeline_runs", 2, dimensions={"pipeline": "payments"})

    with pytest.raises(ValueError, match="dimension groups"):
        collector.aggregate_metric("pipeline_runs")
