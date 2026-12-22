"""Tests for the Amazon Bedrock investigation provider and factory."""

import json
from unittest.mock import MagicMock

import pytest

from config.settings import Settings
from src.ai_investigator.factory import create_banking_incident_investigator
from src.ai_investigator.investigator import BankingIncidentInvestigator
from src.ai_investigator.providers import (
    BedrockInvestigationProvider,
    DeterministicInvestigationProvider,
    InvestigationProviderError,
)


@pytest.fixture
def sample_incident():
    return {
        "incident_id": "INC-BEDROCK001",
        "dataset_name": "customers",
        "rule_id": "CU004",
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
    }


@pytest.fixture
def valid_findings():
    return {
        "root_cause": "Customer records reference an unknown branch.",
        "explanation": "The supplied evidence shows invalid branch identifiers.",
        "confidence": "HIGH",
        "business_impact": "Branch-level reporting may be inaccurate.",
        "technical_impact": "Customer-to-branch referential integrity is violated.",
        "recommended_actions": [
            "Verify branch identifiers against the authoritative branch feed.",
            "Quarantine unresolved customer records.",
        ],
    }


@pytest.fixture
def bedrock_client(valid_findings):
    client = MagicMock()
    client.converse.return_value = {
        "output": {"message": {"content": [{"text": json.dumps(valid_findings)}]}}
    }
    return client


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


def test_bedrock_provider_returns_valid_findings(
    sample_incident,
    bedrock_client,
    valid_findings,
):
    provider = BedrockInvestigationProvider(
        model_id="test-bedrock-model",
        client=bedrock_client,
    )

    result = provider.investigate(
        sample_incident,
        {
            "affected_rows": 2,
            "total_rows": 1000,
            "affected_percentage": 0.2,
        },
    )

    assert result == valid_findings
    assert provider.method == "bedrock"


def test_bedrock_provider_uses_converse_api_parameters(
    sample_incident,
    bedrock_client,
):
    provider = BedrockInvestigationProvider(
        model_id="test-bedrock-model",
        client=bedrock_client,
        max_tokens=800,
    )

    provider.investigate(sample_incident, {"affected_rows": 2})

    bedrock_client.converse.assert_called_once()

    kwargs = bedrock_client.converse.call_args.kwargs

    assert kwargs["modelId"] == "test-bedrock-model"
    assert kwargs["inferenceConfig"]["temperature"] == 0.0
    assert kwargs["inferenceConfig"]["maxTokens"] == 800
    assert kwargs["messages"][0]["role"] == "user"


def test_bedrock_provider_preserves_incident_evidence_in_request(
    sample_incident,
    bedrock_client,
):
    provider = BedrockInvestigationProvider(
        model_id="test-bedrock-model",
        client=bedrock_client,
    )

    provider.investigate(
        sample_incident,
        {"affected_rows": 2, "total_rows": 1000},
    )

    kwargs = bedrock_client.converse.call_args.kwargs
    request_text = kwargs["messages"][0]["content"][0]["text"]

    assert "INC-BEDROCK001" in request_text
    assert "BR_INVALID_1" in request_text
    assert "calculated_evidence" in request_text


def test_bedrock_provider_accepts_markdown_json_response(
    sample_incident,
    bedrock_client,
    valid_findings,
):
    bedrock_client.converse.return_value["output"]["message"]["content"] = [
        {"text": f"```json\n{json.dumps(valid_findings)}\n```"}
    ]

    provider = BedrockInvestigationProvider(
        model_id="test-bedrock-model",
        client=bedrock_client,
    )

    result = provider.investigate(sample_incident, {})

    assert result["confidence"] == "HIGH"


def test_bedrock_provider_rejects_invalid_json(
    sample_incident,
    bedrock_client,
):
    bedrock_client.converse.return_value["output"]["message"]["content"] = [
        {"text": "This is not JSON"}
    ]

    provider = BedrockInvestigationProvider(
        model_id="test-bedrock-model",
        client=bedrock_client,
    )

    with pytest.raises(InvestigationProviderError, match="invalid investigation"):
        provider.investigate(sample_incident, {})


def test_bedrock_provider_rejects_missing_fields(
    sample_incident,
    bedrock_client,
):
    bedrock_client.converse.return_value["output"]["message"]["content"] = [
        {"text": json.dumps({"root_cause": "Unknown"})}
    ]

    provider = BedrockInvestigationProvider(
        model_id="test-bedrock-model",
        client=bedrock_client,
    )

    with pytest.raises(InvestigationProviderError, match="Missing response fields"):
        provider.investigate(sample_incident, {})


def test_bedrock_provider_rejects_invalid_confidence(
    sample_incident,
    bedrock_client,
    valid_findings,
):
    invalid_findings = dict(valid_findings)
    invalid_findings["confidence"] = "CERTAIN"

    bedrock_client.converse.return_value["output"]["message"]["content"] = [
        {"text": json.dumps(invalid_findings)}
    ]

    provider = BedrockInvestigationProvider(
        model_id="test-bedrock-model",
        client=bedrock_client,
    )

    with pytest.raises(InvestigationProviderError, match="confidence"):
        provider.investigate(sample_incident, {})


def test_bedrock_provider_rejects_empty_recommendations(
    sample_incident,
    bedrock_client,
    valid_findings,
):
    invalid_findings = dict(valid_findings)
    invalid_findings["recommended_actions"] = []

    bedrock_client.converse.return_value["output"]["message"]["content"] = [
        {"text": json.dumps(invalid_findings)}
    ]

    provider = BedrockInvestigationProvider(
        model_id="test-bedrock-model",
        client=bedrock_client,
    )

    with pytest.raises(InvestigationProviderError, match="recommended_actions"):
        provider.investigate(sample_incident, {})


def test_bedrock_provider_wraps_client_errors(
    sample_incident,
    bedrock_client,
):
    bedrock_client.converse.side_effect = RuntimeError("Simulated AWS failure")

    provider = BedrockInvestigationProvider(
        model_id="test-bedrock-model",
        client=bedrock_client,
    )

    with pytest.raises(InvestigationProviderError, match="request failed"):
        provider.investigate(sample_incident, {})


def test_bedrock_provider_rejects_empty_model_id(bedrock_client):
    with pytest.raises(ValueError, match="model ID"):
        BedrockInvestigationProvider(
            model_id=" ",
            client=bedrock_client,
        )


def test_bedrock_provider_rejects_invalid_max_tokens(bedrock_client):
    with pytest.raises(ValueError, match="max_tokens"):
        BedrockInvestigationProvider(
            model_id="test-bedrock-model",
            client=bedrock_client,
            max_tokens=0,
        )


def test_aws_factory_creates_bedrock_investigator(
    aws_settings,
    bedrock_client,
):
    investigator = create_banking_incident_investigator(
        settings=aws_settings,
        bedrock_client=bedrock_client,
    )

    assert isinstance(investigator, BankingIncidentInvestigator)
    assert isinstance(investigator.provider, BedrockInvestigationProvider)
    assert investigator.provider.method == "bedrock"


def test_aws_factory_rejects_missing_model_id(
    aws_settings,
    bedrock_client,
):
    invalid_settings = Settings(
        app_env="aws",
        project_name=aws_settings.project_name,
        aws_region=aws_settings.aws_region,
        aws_profile=None,
        s3_bucket_name=aws_settings.s3_bucket_name,
        glue_database_name=aws_settings.glue_database_name,
        bedrock_model_id=None,
        bedrock_region=aws_settings.bedrock_region,
        log_level=aws_settings.log_level,
    )

    with pytest.raises(ValueError, match="BEDROCK_MODEL_ID"):
        create_banking_incident_investigator(
            settings=invalid_settings,
            bedrock_client=bedrock_client,
        )


def test_local_factory_creates_deterministic_investigator():
    settings = Settings(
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

    investigator = create_banking_incident_investigator(settings=settings)

    assert isinstance(investigator, BankingIncidentInvestigator)
    assert isinstance(investigator.provider, DeterministicInvestigationProvider)
    assert investigator.provider.method == "deterministic"


def test_integrated_bedrock_investigator_uses_ai_findings(
    sample_incident,
    bedrock_client,
):
    investigator = create_banking_incident_investigator(
        settings=Settings(
            app_env="aws",
            project_name="self-healing-banking-data-pipeline",
            aws_region="ap-south-1",
            aws_profile=None,
            s3_bucket_name="banking-test-bucket",
            glue_database_name="banking_lakehouse",
            bedrock_model_id="test-bedrock-model",
            bedrock_region="ap-south-1",
            log_level="INFO",
        ),
        bedrock_client=bedrock_client,
    )

    result = investigator.investigate(sample_incident)

    assert result.incident_id == "INC-BEDROCK001"
    assert result.dataset_name == "customers"
    assert result.rule_id == "CU004"
    assert result.severity == "HIGH"
    assert result.confidence == "HIGH"
    assert result.investigation_method == "bedrock"
    assert result.evidence["affected_rows"] == 2
    assert result.evidence["affected_percentage"] == 0.2
