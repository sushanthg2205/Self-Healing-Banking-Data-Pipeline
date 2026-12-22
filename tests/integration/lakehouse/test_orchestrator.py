"""Tests for end-to-end lakehouse orchestration."""

import pytest

from src.lakehouse import orchestrator
from src.lakehouse.orchestrator import (
    PipelineExecutionError,
    run_lakehouse_pipeline,
)


class FakeStorageProvider:
    """Simple provider instance for orchestration tests."""


def install_fake_provider(monkeypatch):
    """Install a fake provider factory and return its provider instance."""
    provider = FakeStorageProvider()
    factory_calls = []

    def fake_factory():
        factory_calls.append(True)
        return provider

    monkeypatch.setattr(
        orchestrator,
        "create_storage_provider",
        fake_factory,
    )

    return provider, factory_calls


def test_pipeline_runs_all_stages_with_same_batch_id(monkeypatch):
    provider, factory_calls = install_fake_provider(monkeypatch)
    calls = []

    def fake_bronze(batch_id, storage_provider):
        calls.append(("bronze", batch_id, storage_provider))
        return [{"row_count": 100}]

    def fake_silver(batch_id, storage_provider):
        calls.append(("silver", batch_id, storage_provider))
        return [{"silver_rows": 98}]

    def fake_gold(batch_id, storage_provider):
        calls.append(("gold", batch_id, storage_provider))
        return [{"row_count": 98}]

    monkeypatch.setattr(orchestrator, "run_bronze_ingestion", fake_bronze)
    monkeypatch.setattr(orchestrator, "run_silver_transformation", fake_silver)
    monkeypatch.setattr(orchestrator, "run_gold_analytics", fake_gold)

    summary = run_lakehouse_pipeline(batch_id="test_batch_001")

    assert summary["status"] == "success"
    assert summary["batch_id"] == "test_batch_001"
    assert [call[:2] for call in calls] == [
        ("bronze", "test_batch_001"),
        ("silver", "test_batch_001"),
        ("gold", "test_batch_001"),
    ]
    assert all(call[2] is provider for call in calls)
    assert len(factory_calls) == 1


def test_pipeline_records_stage_output_counts(monkeypatch):
    install_fake_provider(monkeypatch)

    monkeypatch.setattr(
        orchestrator,
        "run_bronze_ingestion",
        lambda batch_id, storage_provider: [{"row_count": 100}],
    )
    monkeypatch.setattr(
        orchestrator,
        "run_silver_transformation",
        lambda batch_id, storage_provider: [{"silver_rows": 95}],
    )
    monkeypatch.setattr(
        orchestrator,
        "run_gold_analytics",
        lambda batch_id, storage_provider: [{"row_count": 95}],
    )

    summary = run_lakehouse_pipeline(batch_id="test_batch_002")

    assert summary["stages"]["bronze"]["output_rows"] == 100
    assert summary["stages"]["silver"]["output_rows"] == 95
    assert summary["stages"]["gold"]["output_rows"] == 95
    assert summary["total_output_rows"] == 290


def test_pipeline_stops_when_bronze_fails(monkeypatch):
    install_fake_provider(monkeypatch)
    calls = []

    def failing_bronze(batch_id, storage_provider):
        calls.append("bronze")
        raise ValueError("Raw banking file is missing")

    monkeypatch.setattr(orchestrator, "run_bronze_ingestion", failing_bronze)
    monkeypatch.setattr(
        orchestrator,
        "run_silver_transformation",
        lambda batch_id, storage_provider: calls.append("silver"),
    )
    monkeypatch.setattr(
        orchestrator,
        "run_gold_analytics",
        lambda batch_id, storage_provider: calls.append("gold"),
    )

    with pytest.raises(PipelineExecutionError) as error:
        run_lakehouse_pipeline(batch_id="test_batch_003")

    assert calls == ["bronze"]
    assert error.value.summary["status"] == "failed"
    assert error.value.summary["stages"]["bronze"]["status"] == "failed"
    assert "Raw banking file is missing" in error.value.summary["error"]


def test_pipeline_stops_when_silver_fails(monkeypatch):
    install_fake_provider(monkeypatch)
    calls = []

    def fake_bronze(batch_id, storage_provider):
        calls.append("bronze")
        return [{"row_count": 100}]

    def failing_silver(batch_id, storage_provider):
        calls.append("silver")
        raise RuntimeError("Foreign key validation failed")

    monkeypatch.setattr(orchestrator, "run_bronze_ingestion", fake_bronze)
    monkeypatch.setattr(orchestrator, "run_silver_transformation", failing_silver)
    monkeypatch.setattr(
        orchestrator,
        "run_gold_analytics",
        lambda batch_id, storage_provider: calls.append("gold"),
    )

    with pytest.raises(PipelineExecutionError) as error:
        run_lakehouse_pipeline(batch_id="test_batch_004")

    assert calls == ["bronze", "silver"]
    assert error.value.summary["stages"]["bronze"]["status"] == "success"
    assert error.value.summary["stages"]["silver"]["status"] == "failed"
    assert "Foreign key validation failed" in error.value.summary["error"]


def test_pipeline_stops_when_gold_fails(monkeypatch):
    install_fake_provider(monkeypatch)
    calls = []

    def fake_bronze(batch_id, storage_provider):
        calls.append("bronze")
        return [{"row_count": 100}]

    def fake_silver(batch_id, storage_provider):
        calls.append("silver")
        return [{"silver_rows": 95}]

    def failing_gold(batch_id, storage_provider):
        calls.append("gold")
        raise RuntimeError("Gold analytics write failed")

    monkeypatch.setattr(orchestrator, "run_bronze_ingestion", fake_bronze)
    monkeypatch.setattr(orchestrator, "run_silver_transformation", fake_silver)
    monkeypatch.setattr(orchestrator, "run_gold_analytics", failing_gold)

    with pytest.raises(PipelineExecutionError) as error:
        run_lakehouse_pipeline(batch_id="test_batch_005")

    assert calls == ["bronze", "silver", "gold"]
    assert error.value.summary["stages"]["gold"]["status"] == "failed"
    assert "Gold analytics write failed" in error.value.summary["error"]


def test_pipeline_generates_batch_id_when_not_provided(monkeypatch):
    install_fake_provider(monkeypatch)
    monkeypatch.setattr(
        orchestrator,
        "create_batch_id",
        lambda: "generated_batch_001",
    )

    for function_name in (
        "run_bronze_ingestion",
        "run_silver_transformation",
        "run_gold_analytics",
    ):
        monkeypatch.setattr(
            orchestrator,
            function_name,
            lambda batch_id, storage_provider: [],
        )

    summary = run_lakehouse_pipeline()

    assert summary["batch_id"] == "generated_batch_001"
    assert summary["status"] == "success"


def test_pipeline_records_timestamps_and_duration(monkeypatch):
    install_fake_provider(monkeypatch)

    for function_name in (
        "run_bronze_ingestion",
        "run_silver_transformation",
        "run_gold_analytics",
    ):
        monkeypatch.setattr(
            orchestrator,
            function_name,
            lambda batch_id, storage_provider: [],
        )

    summary = run_lakehouse_pipeline(batch_id="test_batch_006")

    assert summary["started_at"]
    assert summary["completed_at"]
    assert summary["duration_seconds"] >= 0

    for stage in summary["stages"].values():
        assert stage["started_at"]
        assert stage["completed_at"]
        assert stage["duration_seconds"] >= 0


def test_pipeline_accepts_explicit_storage_provider(monkeypatch):
    provider = FakeStorageProvider()

    def unexpected_factory():
        pytest.fail("The factory should not run when a provider is injected.")

    monkeypatch.setattr(
        orchestrator,
        "create_storage_provider",
        unexpected_factory,
    )

    received_providers = []

    def fake_stage(batch_id, storage_provider):
        received_providers.append(storage_provider)
        return []

    monkeypatch.setattr(orchestrator, "run_bronze_ingestion", fake_stage)
    monkeypatch.setattr(orchestrator, "run_silver_transformation", fake_stage)
    monkeypatch.setattr(orchestrator, "run_gold_analytics", fake_stage)

    summary = run_lakehouse_pipeline(
        batch_id="test_batch_007",
        storage_provider=provider,
    )

    assert summary["status"] == "success"
    assert len(received_providers) == 3
    assert all(received is provider for received in received_providers)
