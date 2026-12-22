"""Tests for recovery service repository integration and AWS safety."""

from dataclasses import replace
from pathlib import Path

import pytest

import src.code_repair.recovery_service as recovery_service_module
from config.settings import Settings
from src.code_repair.recovery_service import RepairRecoveryService
from src.code_repair.repair_repository import RepairRepository


def make_repository(tmp_path: Path) -> RepairRepository:
    """Create an isolated local repair repository."""
    return RepairRepository(repository_path=tmp_path / "repairs.json")


def make_settings(environment: str) -> Settings:
    """Create settings for the requested application environment."""
    return replace(Settings.from_env(), app_env=environment)


def test_injected_repository_is_shared_with_generator_and_engine(tmp_path):
    repository = make_repository(tmp_path)
    output_dir = tmp_path / "reports"

    service = RepairRecoveryService(
        repository=repository,
        settings=make_settings("local"),
        output_dir=output_dir,
    )

    assert service.repository is repository
    assert service.generator.repository is repository
    assert service.engine.repository is repository
    assert service.output_dir == output_dir


def test_service_uses_repository_factory_when_repository_not_injected(tmp_path, monkeypatch):
    repository = make_repository(tmp_path)
    settings = make_settings("local")
    factory_calls = []

    def fake_factory(*, settings):
        factory_calls.append(settings)
        return repository

    monkeypatch.setattr(
        recovery_service_module,
        "create_repair_repository",
        fake_factory,
    )

    service = RepairRecoveryService(
        settings=settings,
        output_dir=tmp_path / "reports",
    )

    assert service.repository is repository
    assert service.generator.repository is repository
    assert service.engine.repository is repository
    assert factory_calls == [settings]


@pytest.mark.parametrize(
    ("operation", "arguments"),
    [
        ("approve", ("repair-001", "reviewer", "Approved after review")),
        ("apply", ("repair-001", "recovery-service")),
        ("verify", ("repair-001", "recovery-service")),
        (
            "rollback",
            ("repair-001", "recovery-service", "Rollback test"),
        ),
    ],
)
def test_aws_mode_blocks_local_file_changing_operations(tmp_path, operation, arguments):
    repository = make_repository(tmp_path)

    service = RepairRecoveryService(
        repository=repository,
        settings=make_settings("aws"),
        output_dir=tmp_path / "reports",
    )

    with pytest.raises(RuntimeError):
        getattr(service, operation)(*arguments)


def test_aws_mode_allows_safe_proposal_listing(tmp_path):
    repository = make_repository(tmp_path)

    service = RepairRecoveryService(
        repository=repository,
        settings=make_settings("aws"),
        output_dir=tmp_path / "reports",
    )

    assert service.list_proposals() == []


def test_aws_mode_missing_proposal_lookup_returns_key_error(tmp_path):
    repository = make_repository(tmp_path)

    service = RepairRecoveryService(
        repository=repository,
        settings=make_settings("aws"),
        output_dir=tmp_path / "reports",
    )

    with pytest.raises(KeyError):
        service.get_proposal("missing-repair")
