"""Tests for notification provider factory."""

from unittest.mock import MagicMock, patch

import pytest

from config.settings import Settings
from src.monitoring.notification_factory import create_notification_provider
from src.monitoring.notification_service import LocalNotificationProvider
from src.monitoring.sns_provider import SNSNotificationProvider

VALID_TOPIC_ARN = "arn:aws:sns:ap-south-1:123456789012:banking-alerts"


def make_settings(**overrides):
    """Create settings with test defaults."""
    values = {
        "app_env": "local",
        "project_name": "self-healing-banking-data-pipeline",
        "aws_region": "ap-south-1",
        "aws_profile": None,
        "s3_bucket_name": None,
        "glue_database_name": "banking_lakehouse",
        "bedrock_model_id": None,
        "bedrock_region": "ap-south-1",
        "log_level": "INFO",
        "sns_topic_arn": None,
        "sns_region": "ap-south-1",
    }
    values.update(overrides)
    return Settings(**values)


def test_local_environment_creates_local_provider():
    provider = create_notification_provider(settings=make_settings(app_env="local"))

    assert isinstance(provider, LocalNotificationProvider)


def test_aws_environment_creates_sns_provider_with_injected_client():
    sns_client = MagicMock()

    provider = create_notification_provider(
        settings=make_settings(
            app_env="aws",
            sns_topic_arn=VALID_TOPIC_ARN,
        ),
        sns_client=sns_client,
    )

    assert isinstance(provider, SNSNotificationProvider)
    assert provider.topic_arn == VALID_TOPIC_ARN
    assert provider.sns_client is sns_client


def test_aws_environment_requires_topic_arn():
    with pytest.raises(ValueError, match="SNS_TOPIC_ARN"):
        create_notification_provider(settings=make_settings(app_env="aws"))


@patch("src.monitoring.notification_factory.boto3.Session")
def test_aws_environment_creates_sns_client(mock_session_class):
    mock_session = MagicMock()
    mock_sns_client = MagicMock()
    mock_session.client.return_value = mock_sns_client
    mock_session_class.return_value = mock_session

    settings = make_settings(
        app_env="aws",
        aws_profile="banking-dev",
        sns_topic_arn=VALID_TOPIC_ARN,
        sns_region="ap-south-1",
    )

    provider = create_notification_provider(settings=settings)

    mock_session_class.assert_called_once_with(
        profile_name="banking-dev",
        region_name="ap-south-1",
    )
    mock_session.client.assert_called_once_with(
        "sns",
        region_name="ap-south-1",
    )
    assert isinstance(provider, SNSNotificationProvider)
    assert provider.sns_client is mock_sns_client


@patch("src.monitoring.notification_factory.boto3.Session")
def test_aws_environment_supports_default_profile(mock_session_class):
    mock_session = MagicMock()
    mock_session_class.return_value = mock_session

    create_notification_provider(
        settings=make_settings(
            app_env="aws",
            aws_profile=None,
            sns_topic_arn=VALID_TOPIC_ARN,
        )
    )

    mock_session_class.assert_called_once_with(
        profile_name=None,
        region_name="ap-south-1",
    )


def test_unsupported_environment_is_rejected():
    with pytest.raises(ValueError, match="Unsupported APP_ENV"):
        create_notification_provider(settings=make_settings(app_env="testing"))
