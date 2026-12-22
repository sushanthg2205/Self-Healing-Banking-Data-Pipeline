"""Tests for workflow investigator factory integration."""

from unittest.mock import MagicMock

import pytest

from config.settings import Settings
from src.ai_investigator.providers import (
    BedrockInvestigationProvider,
    DeterministicInvestigationProvider,
)
from src.orchestration.workflow_engine import BankingRecoveryWorkflow


@pytest.fixture
def local_settings():
    return Settings(
        app_env="local",
        project_name="self-healing-banking-data-pipeline",
        aws_region="ap-south-1",
        aws_profile=None,
        s3_bucket_name=None,
        glue_database_name="banking_lakehouse",
        bedrock_model_id=None,
        bedrock_region="ap-south-1",
        log_level="INFO",
    )


@pytest.fixture
def aws_settings():
    return Settings(
        app_env="aws",
        project_name="self-healing-banking-data-pipeline",
        aws_region="ap-south-1",
        aws_profile=None,
        s3_bucket_name="banking-test-bucket",
        glue_database_name="banking_lakehouse",
        bedrock_model_id="test-bedrock-model",
        bedrock_region="ap-south-1",
        log_level="INFO",
    )


def test_workflow_uses_deterministic_provider_in_local_mode(
    local_settings,
    monkeypatch,
    tmp_path,
):
    monkeypatch.setattr(
        "src.orchestration.workflow_engine.create_banking_incident_investigator",
        lambda: __import__(
            "src.ai_investigator.factory",
            fromlist=["create_banking_incident_investigator"],
        ).create_banking_incident_investigator(settings=local_settings),
    )

    workflow = BankingRecoveryWorkflow(
        workflow_repository=__import__(
            "src.orchestration.workflow_repository",
            fromlist=["WorkflowRepository"],
        ).WorkflowRepository(tmp_path / "workflow.json"),
    )

    assert isinstance(
        workflow.investigator.provider,
        DeterministicInvestigationProvider,
    )
    assert workflow.investigation_method == "deterministic"


def test_workflow_uses_bedrock_provider_in_aws_mode(
    aws_settings,
    monkeypatch,
    tmp_path,
):
    from src.ai_investigator.factory import create_banking_incident_investigator

    fake_client = MagicMock()

    def factory():
        return create_banking_incident_investigator(
            settings=aws_settings,
            bedrock_client=fake_client,
        )

    monkeypatch.setattr(
        "src.orchestration.workflow_engine.create_banking_incident_investigator",
        factory,
    )

    from src.orchestration.workflow_repository import WorkflowRepository

    workflow = BankingRecoveryWorkflow(
        workflow_repository=WorkflowRepository(tmp_path / "workflow.json"),
    )

    assert isinstance(
        workflow.investigator.provider,
        BedrockInvestigationProvider,
    )
    assert workflow.investigation_method == "bedrock"


def test_workflow_preserves_injected_investigator(tmp_path):
    fake_investigator = MagicMock()
    fake_investigator.investigate_many.return_value = []

    from src.orchestration.workflow_repository import WorkflowRepository

    workflow = BankingRecoveryWorkflow(
        investigator=fake_investigator,
        workflow_repository=WorkflowRepository(tmp_path / "workflow.json"),
    )

    assert workflow.investigator is fake_investigator
    assert workflow.investigation_method == "custom"


def test_workflow_rejects_aws_mode_without_bedrock_model(
    monkeypatch,
    tmp_path,
):
    def invalid_factory():
        raise ValueError("BEDROCK_MODEL_ID must be configured when APP_ENV=aws.")

    monkeypatch.setattr(
        "src.orchestration.workflow_engine.create_banking_incident_investigator",
        invalid_factory,
    )

    from src.orchestration.workflow_repository import WorkflowRepository

    with pytest.raises(ValueError, match="BEDROCK_MODEL_ID"):
        BankingRecoveryWorkflow(
            workflow_repository=WorkflowRepository(tmp_path / "workflow.json"),
        )
