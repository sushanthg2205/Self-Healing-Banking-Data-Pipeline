"""Tests for investigation report provider-method tracking."""

import json

import pytest

from src.ai_investigator.models import Investigation
from src.ai_investigator.report_writer import InvestigationReportWriter


@pytest.fixture
def make_investigation():
    def _make(method: str, severity: str = "HIGH") -> Investigation:
        return Investigation(
            incident_id=f"INC-{method.upper()}",
            dataset_name="customers",
            rule_id="CU004",
            severity=severity,
            root_cause="Invalid customer branch reference.",
            explanation="Customer records contain an unknown branch ID.",
            confidence="HIGH",
            business_impact="Customer reporting may be inaccurate.",
            technical_impact="Referential integrity is violated.",
            recommended_actions=["Verify the branch reference."],
            evidence={"affected_rows": 2, "total_rows": 1000},
            investigation_method=method,
        )

    return _make


def read_report(report_path):
    return json.loads(report_path.read_text(encoding="utf-8"))


def test_report_records_deterministic_method(tmp_path, make_investigation):
    writer = InvestigationReportWriter(root=tmp_path)
    investigation = make_investigation("deterministic")

    report_path = writer.write_report([investigation], "BATCH001")
    report = read_report(report_path)

    assert report["investigation_method"] == "deterministic"
    assert report["investigation_methods"] == ["deterministic"]
    assert report["total_investigations"] == 1


def test_report_records_bedrock_method(tmp_path, make_investigation):
    writer = InvestigationReportWriter(root=tmp_path)
    investigation = make_investigation("bedrock")

    report_path = writer.write_report([investigation], "BATCH002")
    report = read_report(report_path)

    assert report["investigation_method"] == "bedrock"
    assert report["investigation_methods"] == ["bedrock"]
    assert report["investigations"][0]["investigation_method"] == "bedrock"


def test_report_records_mixed_methods(tmp_path, make_investigation):
    writer = InvestigationReportWriter(root=tmp_path)

    investigations = [
        make_investigation("deterministic"),
        make_investigation("bedrock"),
    ]

    report_path = writer.write_report(investigations, "BATCH003")
    report = read_report(report_path)

    assert report["investigation_method"] == "mixed"
    assert report["investigation_methods"] == [
        "bedrock",
        "deterministic",
    ]
    assert report["total_investigations"] == 2


def test_empty_report_records_unknown_method(tmp_path):
    writer = InvestigationReportWriter(root=tmp_path)

    report_path = writer.write_report([], "BATCH004")
    report = read_report(report_path)

    assert report["investigation_method"] == "unknown"
    assert report["investigation_methods"] == []
    assert report["total_investigations"] == 0
    assert report["severity_counts"] == {}
    assert report["investigations"] == []


def test_report_preserves_severity_counts(tmp_path, make_investigation):
    writer = InvestigationReportWriter(root=tmp_path)

    investigations = [
        make_investigation("deterministic", "HIGH"),
        make_investigation("bedrock", "HIGH"),
        make_investigation("bedrock", "MEDIUM"),
    ]

    report_path = writer.write_report(investigations, "BATCH005")
    report = read_report(report_path)

    assert report["severity_counts"] == {
        "HIGH": 2,
        "MEDIUM": 1,
    }


def test_report_contains_batch_and_report_ids(
    tmp_path,
    make_investigation,
):
    writer = InvestigationReportWriter(root=tmp_path)

    report_path = writer.write_report(
        [make_investigation("bedrock")],
        "BATCH006",
    )
    report = read_report(report_path)

    assert report["batch_id"] == "BATCH006"
    assert report["report_id"].startswith("INV-")
    assert report_path.name == f"{report['report_id']}.json"


def test_report_creates_separate_files_for_multiple_batches(
    tmp_path,
    make_investigation,
):
    writer = InvestigationReportWriter(root=tmp_path)
    investigation = make_investigation("deterministic")

    first_path = writer.write_report([investigation], "BATCH007")
    second_path = writer.write_report([investigation], "BATCH008")

    assert first_path.exists()
    assert second_path.exists()
    assert first_path != second_path
    assert len(list(tmp_path.glob("INV-*.json"))) == 2
