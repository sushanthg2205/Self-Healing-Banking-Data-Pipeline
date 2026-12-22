"""Tests for the banking incident investigation engine."""

import json

import pytest

from src.ai_investigator.investigator import BankingIncidentInvestigator
from src.ai_investigator.report_writer import InvestigationReportWriter


@pytest.fixture
def sample_incident():
    return {
        "incident_id": "INC-TEST001",
        "dataset_name": "customers",
        "rule_id": "CU004",
        "rule_type": "foreign_key",
        "severity": "HIGH",
        "affected_rows": 2,
        "total_rows": 1000,
        "message": "Invalid customer branch reference.",
        "observed_values": ["BR_INVALID_1", "BR_INVALID_2"],
        "evidence": {
            "column": "branch_id",
            "affected_rows": 2,
            "total_rows": 1000,
        },
        "detected_at": "2026-12-21T12:00:00+00:00",
        "status": "OPEN",
    }


def test_investigate_identifies_customer_branch_root_cause(sample_incident):
    investigator = BankingIncidentInvestigator()

    result = investigator.investigate(sample_incident)

    assert result.rule_id == "CU004"
    assert "branch" in result.root_cause.lower()
    assert result.confidence == "HIGH"


def test_investigation_preserves_incident_evidence(sample_incident):
    result = BankingIncidentInvestigator().investigate(sample_incident)

    assert result.incident_id == "INC-TEST001"
    assert result.evidence["affected_rows"] == 2
    assert result.evidence["total_rows"] == 1000
    assert result.evidence["observed_values"] == [
        "BR_INVALID_1",
        "BR_INVALID_2",
    ]


def test_investigation_calculates_affected_percentage(sample_incident):
    result = BankingIncidentInvestigator().investigate(sample_incident)

    assert result.evidence["affected_percentage"] == 0.2


def test_unknown_rule_uses_safe_fallback(sample_incident):
    sample_incident["rule_id"] = "UNKNOWN001"

    result = BankingIncidentInvestigator().investigate(sample_incident)

    assert result.confidence == "LOW"
    assert "Further" in result.explanation or "configured" in result.explanation
    assert result.recommended_actions


def test_investigation_rejects_missing_required_field(sample_incident):
    del sample_incident["incident_id"]

    with pytest.raises(ValueError, match="incident_id"):
        BankingIncidentInvestigator().investigate(sample_incident)


def test_investigation_rejects_invalid_row_counts(sample_incident):
    sample_incident["affected_rows"] = 1001

    with pytest.raises(ValueError, match="cannot exceed"):
        BankingIncidentInvestigator().investigate(sample_incident)


def test_investigate_many_processes_multiple_incidents(sample_incident):
    second = dict(sample_incident)
    second["incident_id"] = "INC-TEST002"
    second["rule_id"] = "CU005"

    results = BankingIncidentInvestigator().investigate_many([sample_incident, second])

    assert len(results) == 2
    assert results[0].incident_id == "INC-TEST001"
    assert results[1].incident_id == "INC-TEST002"


def test_report_writer_creates_json_report(tmp_path, sample_incident):
    investigator = BankingIncidentInvestigator()
    result = investigator.investigate(sample_incident)

    writer = InvestigationReportWriter(root=tmp_path)
    report_path = writer.write_report([result], "batch_test_001")

    assert report_path.exists()

    report = json.loads(report_path.read_text(encoding="utf-8"))

    assert report["batch_id"] == "batch_test_001"
    assert report["total_investigations"] == 1
    assert report["severity_counts"]["HIGH"] == 1
    assert report["investigations"][0]["incident_id"] == "INC-TEST001"
