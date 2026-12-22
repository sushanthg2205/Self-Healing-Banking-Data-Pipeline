"""Tests for persistence health-check report persistence."""

import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from src.monitoring.persistence_health_check_report import (
    PersistenceHealthCheckReportError,
    PersistenceHealthCheckReportRunner,
)


def make_report():
    return {
        "report_id": "PRR-TEST123456",
        "report_type": "PERSISTENCE_RECONCILIATION",
        "status": "CLEAN",
        "read_only": True,
        "summary": {
            "repository_count": 2,
            "issue_count": 0,
            "error_count": 0,
        },
    }


def test_runner_saves_timestamped_json_report(tmp_path):
    """A successful health check is persisted as valid JSON."""
    service = Mock()
    service.run.return_value = make_report()

    runner = PersistenceHealthCheckReportRunner(
        service=service,
        output_dir=tmp_path,
    )

    result = runner.run_and_save()

    output_path = Path(result["output_path"])

    assert output_path.exists()
    assert output_path.parent == tmp_path
    assert output_path.name.startswith("persistence_health_")
    assert output_path.suffix == ".json"

    saved_report = json.loads(output_path.read_text(encoding="utf-8"))

    assert saved_report["report_id"] == "PRR-TEST123456"
    assert saved_report["status"] == "CLEAN"
    assert saved_report["read_only"] is True
    assert "output_path" not in saved_report
    service.run.assert_called_once_with()


def test_runner_creates_output_directory(tmp_path):
    """The runner creates missing output directories."""
    output_dir = tmp_path / "nested" / "health_checks"

    service = Mock()
    service.run.return_value = make_report()

    runner = PersistenceHealthCheckReportRunner(
        service=service,
        output_dir=output_dir,
    )

    result = runner.run_and_save()

    assert output_dir.is_dir()
    assert Path(result["output_path"]).exists()


def test_runner_rejects_invalid_service_result(tmp_path):
    """A non-dictionary result is rejected."""
    service = Mock()
    service.run.return_value = None

    runner = PersistenceHealthCheckReportRunner(
        service=service,
        output_dir=tmp_path,
    )

    with pytest.raises(
        PersistenceHealthCheckReportError,
        match="invalid report",
    ):
        runner.run_and_save()


def test_runner_rejects_missing_report_id(tmp_path):
    """A report without a valid ID is rejected."""
    service = Mock()
    service.run.return_value = {
        "status": "CLEAN",
        "read_only": True,
    }

    runner = PersistenceHealthCheckReportRunner(
        service=service,
        output_dir=tmp_path,
    )

    with pytest.raises(
        PersistenceHealthCheckReportError,
        match="invalid report_id",
    ):
        runner.run_and_save()


def test_runner_wraps_service_failure(tmp_path):
    """Service errors are wrapped and their original causes preserved."""
    service = Mock()
    service.run.side_effect = RuntimeError("DynamoDB unavailable")

    runner = PersistenceHealthCheckReportRunner(
        service=service,
        output_dir=tmp_path,
    )

    with pytest.raises(
        PersistenceHealthCheckReportError,
        match="Failed to generate or save",
    ) as exc_info:
        runner.run_and_save()

    assert isinstance(exc_info.value.__cause__, RuntimeError)
    assert "DynamoDB unavailable" in str(exc_info.value.__cause__)
    assert not list(tmp_path.glob("*.json"))


def test_runner_does_not_leave_temporary_files_after_failure(tmp_path):
    """A failed JSON write does not leave a temporary report behind."""
    service = Mock()
    service.run.return_value = {
        "report_id": "PRR-TEST123456",
        "status": "CLEAN",
        "invalid_number": float("nan"),
    }

    runner = PersistenceHealthCheckReportRunner(
        service=service,
        output_dir=tmp_path,
    )

    with pytest.raises(PersistenceHealthCheckReportError):
        runner.run_and_save()

    assert not list(tmp_path.glob("*.tmp"))
    assert not list(tmp_path.glob("*.json"))
