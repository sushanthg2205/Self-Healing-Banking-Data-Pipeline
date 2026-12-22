"""Factory for local and AWS SNS notification providers."""

from typing import Any

import boto3

from config.settings import Settings
from src.monitoring.notification_service import (
    LocalNotificationProvider,
    NotificationProvider,
)
from src.monitoring.sns_provider import SNSNotificationProvider


def create_notification_provider(
    settings: Settings | None = None,
    sns_client: Any | None = None,
) -> NotificationProvider:
    """Create a notification provider based on application configuration."""
    if settings is None:
        settings = Settings.from_env()

    if settings.app_env == "local":
        return LocalNotificationProvider()

    if settings.app_env == "aws":
        if not settings.sns_topic_arn:
            raise ValueError("SNS_TOPIC_ARN must be configured when APP_ENV=aws.")

        if sns_client is None:
            session = boto3.Session(
                profile_name=settings.aws_profile or None,
                region_name=settings.sns_region,
            )
            sns_client = session.client(
                "sns",
                region_name=settings.sns_region,
            )

        return SNSNotificationProvider(
            topic_arn=settings.sns_topic_arn,
            sns_client=sns_client,
        )

    raise ValueError(f"Unsupported APP_ENV value: {settings.app_env!r}.")
