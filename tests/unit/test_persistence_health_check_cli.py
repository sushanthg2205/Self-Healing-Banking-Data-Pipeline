"""Tests for the persistence health-check CLI."""

import json
from unittest.mock import Mock

import pytest

import src.monitoring.persistence_health_check_cli as cli_module
from src.monitoring.persistence_health_check_report import (
    PersistenceHealthCheckReportError,
)


def make_result(status="CLEAN"):
    return {
        "report_id": "PRR-CLI123456",
        "status": status,
        "read_only": True,
        "summary": {
            "repository_count": 2,
            "issue_count": 0,
            "error_count": 0,
        },
        "output_path": "reports/health.json",
    }


@pytest.mark.parametrize(
    ("status", "expected_code"),
    [
        ("CLEAN", 0),
        ("ISSUES_FOUND", 1),
        ("RECONCILIATION_ERROR", 2),
    ],
)
def test_main_returns_status_exit_code(status, expected_code, capsys):
    """The CLI maps each health status to its documented exit code."""
    runner = Mock()
    runner.run_and_save.return_value = make_result(status)

    result = cli_module.main([], runner=runner)

    captured = capsys.readouterr()
    output = json.loads(captured.out)

    assert result == expected_code
    assert output["status"] == status
    assert output["report_id"] == "PRR-CLI123456"
    assert output["read_only"] is True
    runner.run_and_save.assert_called_once_with()


def test_main_passes_output_directory_to_runner(monkeypatch, tmp_path):
    """The CLI forwards the requested output directory."""
    captured = {}

    class FakeRunner:
        def __init__(self, output_dir=None):
            captured["output_dir"] = output_dir

        def run_and_save(self):
            return make_result()

    monkeypatch.setattr(
        cli_module,
        "PersistenceHealthCheckReportRunner",
        FakeRunner,
    )

    output_dir = tmp_path / "health"

    result = cli_module.main(["--output-dir", str(output_dir)])

    assert result == 0
    assert captured["output_dir"] == output_dir


def test_main_returns_failure_code_for_report_error(capsys):
    """Report-generation errors return exit code 3."""
    runner = Mock()
    runner.run_and_save.side_effect = PersistenceHealthCheckReportError("DynamoDB unavailable")

    result = cli_module.main([], runner=runner)

    captured = capsys.readouterr()

    assert result == 3
    assert "DynamoDB unavailable" in captured.err


def test_main_rejects_unsupported_status(capsys):
    """Unknown health statuses cannot accidentally return success."""
    runner = Mock()
    runner.run_and_save.return_value = make_result("UNKNOWN")

    result = cli_module.main([], runner=runner)

    captured = capsys.readouterr()

    assert result == 3
    assert "unsupported status" in captured.err


def test_main_returns_failure_code_for_unexpected_error(capsys):
    """Unexpected errors are reported as execution failures."""
    runner = Mock()
    runner.run_and_save.side_effect = RuntimeError("Unexpected failure")

    result = cli_module.main([], runner=runner)

    captured = capsys.readouterr()

    assert result == 3
    assert "Unexpected failure" in captured.err
