from types import SimpleNamespace

import pytest

import src.orchestration.approval_service as approval_module
import src.orchestration.workflow_engine as workflow_module


def test_workflow_engine_uses_configured_repository_factories(monkeypatch):
    settings = SimpleNamespace(app_env="aws")
    repair_repository = object()
    workflow_repository = object()
    calls = []

    def fake_repair_factory(**kwargs):
        calls.append(("repair", kwargs))
        return repair_repository

    def fake_workflow_factory(**kwargs):
        calls.append(("workflow", kwargs))
        return workflow_repository

    monkeypatch.setattr(
        workflow_module,
        "create_repair_repository",
        fake_repair_factory,
    )
    monkeypatch.setattr(
        workflow_module,
        "create_workflow_repository",
        fake_workflow_factory,
    )

    generator = SimpleNamespace(repository=None)

    engine = workflow_module.BankingRecoveryWorkflow(
        monitor_runner=lambda **kwargs: {},
        incident_store=SimpleNamespace(),
        investigator=SimpleNamespace(),
        report_writer=SimpleNamespace(),
        proposal_generator=generator,
        settings=settings,
    )

    assert engine.repair_repository is repair_repository
    assert engine.workflow_repository is workflow_repository
    assert generator.repository is repair_repository
    assert calls == [
        (
            "repair",
            {
                "settings": settings,
                "repository_path": workflow_module.RECOVERY_DATA_DIR
                / "repairs"
                / "repair_repository.json",
            },
        ),
        ("workflow", {"settings": settings}),
    ]


def test_workflow_engine_reuses_injected_generator_repository(monkeypatch):
    repair_repository = object()
    workflow_repository = object()
    generator = SimpleNamespace(repository=repair_repository)

    monkeypatch.setattr(
        workflow_module,
        "create_repair_repository",
        lambda **kwargs: pytest.fail(
            "Repair factory should not run when generator owns a repository."
        ),
    )
    monkeypatch.setattr(
        workflow_module,
        "create_workflow_repository",
        lambda **kwargs: workflow_repository,
    )

    engine = workflow_module.BankingRecoveryWorkflow(
        monitor_runner=lambda **kwargs: {},
        incident_store=SimpleNamespace(),
        investigator=SimpleNamespace(),
        report_writer=SimpleNamespace(),
        proposal_generator=generator,
    )

    assert engine.repair_repository is repair_repository
    assert engine.proposal_generator is generator


def test_workflow_engine_rejects_conflicting_repositories():
    generator_repository = object()
    explicit_repository = object()

    generator = SimpleNamespace(repository=generator_repository)

    with pytest.raises(ValueError, match="same repair repository"):
        workflow_module.BankingRecoveryWorkflow(
            proposal_generator=generator,
            repair_repository=explicit_repository,
        )


def test_approval_service_reuses_injected_recovery_repository(monkeypatch):
    settings = SimpleNamespace(app_env="aws")
    repair_repository = object()
    workflow_repository = object()
    recovery_service = SimpleNamespace(repository=repair_repository)

    workflow_calls = []

    def fake_workflow_factory(**kwargs):
        workflow_calls.append(kwargs)
        return workflow_repository

    monkeypatch.setattr(
        approval_module,
        "create_workflow_repository",
        fake_workflow_factory,
    )
    monkeypatch.setattr(
        approval_module,
        "create_repair_repository",
        lambda **kwargs: pytest.fail(
            "Repair factory should not run when recovery service owns a repository."
        ),
    )

    service = approval_module.WorkflowApprovalService(
        recovery_service=recovery_service,
        settings=settings,
    )

    assert service.repair_repository is repair_repository
    assert service.recovery_service is recovery_service
    assert service.workflow_repository is workflow_repository
    assert workflow_calls == [{"settings": settings}]


def test_approval_service_rejects_conflicting_repositories():
    recovery_repository = object()
    explicit_repository = object()

    recovery_service = SimpleNamespace(repository=recovery_repository)

    with pytest.raises(ValueError, match="same repair repository"):
        approval_module.WorkflowApprovalService(
            repair_repository=explicit_repository,
            recovery_service=recovery_service,
        )


def test_approval_service_preserves_explicit_workflow_repository(monkeypatch):
    workflow_repository = object()
    repair_repository = object()
    recovery_service = SimpleNamespace(repository=repair_repository)

    monkeypatch.setattr(
        approval_module,
        "create_workflow_repository",
        lambda **kwargs: pytest.fail(
            "Workflow factory should not run when repository is injected."
        ),
    )
    monkeypatch.setattr(
        approval_module,
        "create_repair_repository",
        lambda **kwargs: pytest.fail(
            "Repair factory should not run when recovery service owns a repository."
        ),
    )

    service = approval_module.WorkflowApprovalService(
        workflow_repository=workflow_repository,
        recovery_service=recovery_service,
    )

    assert service.workflow_repository is workflow_repository
    assert service.repair_repository is repair_repository
