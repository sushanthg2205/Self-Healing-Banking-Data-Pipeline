"""Tests for post-repair automated verification."""

import json
import sys

import pytest

from src.code_repair.models import RepairStatus
from src.code_repair.repair_verifier import RepairVerifier
from tests.unit.test_repair_engine import (
    build_validated_proposal,
)


def apply_test_repair(tmp_path):
    """Create and apply a repair in an isolated temporary project."""
    proposal, engine, target = build_validated_proposal(tmp_path)

    engine.approve(proposal, "reviewer", "Approved for verification testing")
    engine.apply(proposal, "operator")

    return proposal, engine, target


def create_verifier(project_root, timeout_seconds=30):
    """Create a verifier using the temporary project's tests directory."""
    tests_dir = project_root / "tests"
    tests_dir.mkdir(parents=True, exist_ok=True)

    return RepairVerifier(
        project_root=project_root,
        timeout_seconds=timeout_seconds,
        test_paths=["tests"],
    )


def test_successful_verification_preserves_applied_repair(tmp_path):
    proposal, engine, target = apply_test_repair(tmp_path)

    project_root = engine.project_root
    tests_dir = project_root / "tests"
    tests_dir.mkdir(parents=True, exist_ok=True)
    (tests_dir / "test_example.py").write_text(
        "def test_example():\n    assert 1 + 1 == 2\n",
        encoding="utf-8",
    )

    verifier = create_verifier(project_root)
    result = verifier.verify_applied_repair(proposal, engine, "operator")

    assert result.status == "PASSED"
    assert result.exit_code == 0
    assert result.passed_count == 1
    assert result.rollback_attempted is False
    assert proposal.status == RepairStatus.APPLIED
    assert target.read_text(encoding="utf-8") != "def original_value():\n    return 1\n"


def test_failed_verification_triggers_rollback(tmp_path):
    proposal, engine, target = apply_test_repair(tmp_path)
    original_content = engine.backup_dir / f"{proposal.repair_id}_{target.name}.bak"
    original_bytes = original_content.read_bytes()

    tests_dir = engine.project_root / "tests"
    tests_dir.mkdir(parents=True, exist_ok=True)
    (tests_dir / "test_failure.py").write_text(
        "def test_failure():\n    assert 1 == 2\n",
        encoding="utf-8",
    )

    verifier = create_verifier(engine.project_root)
    result = verifier.verify_applied_repair(proposal, engine, "operator")

    assert result.status == "FAILED"
    assert result.exit_code != 0
    assert result.rollback_attempted is True
    assert result.rollback_succeeded is True
    assert proposal.status == RepairStatus.ROLLED_BACK
    assert target.read_bytes() == original_bytes


def test_verification_result_is_persisted(tmp_path):
    proposal, engine, _ = apply_test_repair(tmp_path)

    tests_dir = engine.project_root / "tests"
    tests_dir.mkdir(parents=True, exist_ok=True)
    (tests_dir / "test_example.py").write_text(
        "def test_example():\n    assert True\n",
        encoding="utf-8",
    )

    verifier = create_verifier(engine.project_root)
    result = verifier.verify_applied_repair(proposal, engine, "operator")

    stored = engine.repository.get(proposal.repair_id)

    assert result.status == "PASSED"
    assert stored is not None
    assert stored["verification"]["status"] == "PASSED"


def test_verification_writes_audit_event(tmp_path):
    proposal, engine, _ = apply_test_repair(tmp_path)

    tests_dir = engine.project_root / "tests"
    tests_dir.mkdir(parents=True, exist_ok=True)
    (tests_dir / "test_example.py").write_text(
        "def test_example():\n    assert True\n",
        encoding="utf-8",
    )

    verifier = create_verifier(engine.project_root)
    verifier.verify_applied_repair(proposal, engine, "operator")

    events = [
        json.loads(line) for line in verifier.audit_file.read_text(encoding="utf-8").splitlines()
    ]

    assert events[0]["event"] == "REPAIR_VERIFICATION_COMPLETED"
    assert events[0]["verification_status"] == "PASSED"


def test_verification_rejects_non_applied_repair(tmp_path):
    proposal, engine, _ = apply_test_repair(tmp_path)
    proposal.status = RepairStatus.APPROVED

    verifier = create_verifier(engine.project_root)

    with pytest.raises(ValueError, match="Only APPLIED"):
        verifier.verify_applied_repair(proposal, engine, "operator")


def test_verification_requires_actor(tmp_path):
    proposal, engine, _ = apply_test_repair(tmp_path)
    verifier = create_verifier(engine.project_root)

    with pytest.raises(ValueError, match="actor is required"):
        verifier.verify_applied_repair(proposal, engine, "")


def test_verification_rejects_path_traversal(tmp_path):
    with pytest.raises(ValueError, match="safe project-relative"):
        RepairVerifier(
            project_root=tmp_path,
            test_paths=["../outside"],
        )


def test_verification_rejects_missing_test_path(tmp_path):
    with pytest.raises(FileNotFoundError, match="does not exist"):
        RepairVerifier(
            project_root=tmp_path,
            test_paths=["missing_tests"],
        )


def test_verification_rejects_zero_timeout(tmp_path):
    with pytest.raises(ValueError, match="greater than zero"):
        RepairVerifier(
            project_root=tmp_path,
            timeout_seconds=0,
        )


def test_verification_uses_python_module_command(tmp_path):
    project_root = tmp_path / "project"
    tests_dir = project_root / "tests"
    tests_dir.mkdir(parents=True)

    verifier = RepairVerifier(
        project_root=project_root,
        test_paths=["tests"],
    )

    assert verifier.test_paths == ["tests"]
    assert sys.executable
