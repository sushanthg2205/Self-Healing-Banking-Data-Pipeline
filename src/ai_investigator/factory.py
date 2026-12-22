"""Factory for creating configured banking incident investigators."""

from typing import Any

import boto3

from config.settings import Settings, get_settings
from src.ai_investigator.investigator import BankingIncidentInvestigator
from src.ai_investigator.providers import (
    BedrockInvestigationProvider,
    DeterministicInvestigationProvider,
)


def create_banking_incident_investigator(
    settings: Settings | None = None,
    bedrock_client: Any | None = None,
) -> BankingIncidentInvestigator:
    """Create an investigator based on the application environment.

    Args:
        settings: Optional application settings. Defaults to environment settings.
        bedrock_client: Optional Bedrock client, primarily for testing.

    Returns:
        An investigator configured with the appropriate provider.

    Raises:
        ValueError: If AWS investigation settings are incomplete.
    """
    active_settings = settings or get_settings()

    if active_settings.app_env == "local":
        return BankingIncidentInvestigator(provider=DeterministicInvestigationProvider())

    if active_settings.app_env != "aws":
        raise ValueError("Unsupported application environment. Expected 'local' or 'aws'.")

    if not active_settings.bedrock_model_id:
        raise ValueError("BEDROCK_MODEL_ID must be configured when APP_ENV=aws.")

    if bedrock_client is None:
        session_kwargs: dict[str, Any] = {
            "region_name": active_settings.bedrock_region,
        }

        if active_settings.aws_profile:
            session_kwargs["profile_name"] = active_settings.aws_profile

        session = boto3.Session(**session_kwargs)

        bedrock_client = session.client(
            "bedrock-runtime",
            region_name=active_settings.bedrock_region,
        )

    provider = BedrockInvestigationProvider(
        model_id=active_settings.bedrock_model_id,
        client=bedrock_client,
    )

    return BankingIncidentInvestigator(provider=provider)
