"""Tests for persistent data quality incident storage."""

import json

import pandas as pd
import pytest

from src.data_quality.incident_store import IncidentStore


def make_incident(
    incident_id="INC-TEST-001",
    dataset_name="payments",
    severity="HIGH",
    status="OPEN",
):
    """Build a representative incident record."""
    return {
        "incident_id": incident_id,
        "dataset_name": dataset_name,
        "rule_id": "PA004",
        "rule_type": "positive",
        "severity": severity,
        "affected_rows": 2,
        "total_rows": 1000,
        "message": "Payment amount must be positive.",
        "observed_values": [-10.0, -20.0],
        "evidence": {
            "column": "payment_amount",
            "affected_rows": 2,
        },
        "detected_at": "2026-12-21T12:00:00+00:00",
        "status": status,
    }


def test_save_incidents_creates_jsonl_and_parquet(tmp_path):
    store = IncidentStore(tmp_path)

    result = store.save_incidents([make_incident()])

    assert result == {"inserted": 1, "skipped": 0, "total": 1}
    assert store.jsonl_path.exists()
    assert store.parquet_path.exists()

    with store.jsonl_path.open(encoding="utf-8") as file:
        record = json.loads(file.readline())

    assert record["incident_id"] == "INC-TEST-001"
    assert record["severity"] == "HIGH"

    parquet = pd.read_parquet(store.parquet_path)
    assert len(parquet) == 1
    assert parquet.loc[0, "incident_id"] == "INC-TEST-001"


def test_duplicate_incident_id_is_not_inserted(tmp_path):
    store = IncidentStore(tmp_path)
    incident = make_incident()

    store.save_incidents([incident])
    result = store.save_incidents([incident])

    assert result == {"inserted": 0, "skipped": 1, "total": 1}
    assert store.count() == 1


def test_duplicate_ids_inside_same_batch_are_skipped(tmp_path):
    store = IncidentStore(tmp_path)

    result = store.save_incidents(
        [
            make_incident(),
            make_incident(),
        ]
    )

    assert result == {"inserted": 1, "skipped": 1, "total": 1}


def test_existing_status_is_preserved_when_duplicate_is_saved(tmp_path):
    store = IncidentStore(tmp_path)
    incident = make_incident()

    store.save_incidents([incident])
    store.update_status("INC-TEST-001", "INVESTIGATING")

    store.save_incidents([incident])

    saved = store.get_incidents()[0]
    assert saved["status"] == "INVESTIGATING"


def test_update_status_persists_to_both_formats(tmp_path):
    store = IncidentStore(tmp_path)
    store.save_incidents([make_incident()])

    updated = store.update_status("INC-TEST-001", "RESOLVED")

    assert updated["status"] == "RESOLVED"
    assert store.get_incidents(status="RESOLVED")[0]["incident_id"] == ("INC-TEST-001")

    parquet = pd.read_parquet(store.parquet_path)
    assert parquet.loc[0, "status"] == "RESOLVED"


def test_get_incidents_filters_by_severity_and_dataset(tmp_path):
    store = IncidentStore(tmp_path)

    store.save_incidents(
        [
            make_incident("INC-001", "payments", "CRITICAL"),
            make_incident("INC-002", "accounts", "HIGH"),
            make_incident("INC-003", "payments", "MEDIUM"),
        ]
    )

    critical = store.get_incidents(severity="critical")
    payments = store.get_incidents(dataset_name="payments")

    assert len(critical) == 1
    assert critical[0]["incident_id"] == "INC-001"
    assert len(payments) == 2


def test_update_status_rejects_unsupported_status(tmp_path):
    store = IncidentStore(tmp_path)
    store.save_incidents([make_incident()])

    with pytest.raises(ValueError, match="Unsupported status"):
        store.update_status("INC-TEST-001", "CANCELLED")


def test_update_status_rejects_unknown_incident(tmp_path):
    store = IncidentStore(tmp_path)

    with pytest.raises(KeyError, match="Incident not found"):
        store.update_status("INC-MISSING", "RESOLVED")


def test_save_rejects_incomplete_incident(tmp_path):
    store = IncidentStore(tmp_path)

    with pytest.raises(ValueError, match="missing required fields"):
        store.save_incidents([{"incident_id": "INC-INCOMPLETE"}])


def test_save_handles_numpy_values(tmp_path):
    store = IncidentStore(tmp_path)
    incident = make_incident()
    incident["affected_rows"] = pd.Series([2]).iloc[0]
    incident["observed_values"] = [pd.Series([-10.0]).iloc[0]]

    store.save_incidents([incident])

    saved = store.get_incidents()[0]
    assert saved["affected_rows"] == 2
    assert saved["observed_values"] == [-10.0]
