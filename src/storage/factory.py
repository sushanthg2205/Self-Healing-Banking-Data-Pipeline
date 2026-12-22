"""Factory for selecting the configured storage provider."""

from typing import Any

import boto3

from config.settings import Settings, get_settings
from src.storage.providers import LocalStorageProvider, S3StorageProvider, StorageProvider


def create_storage_provider(
    settings: Settings | None = None,
    s3_client: Any | None = None,
) -> StorageProvider:
    """Create a storage provider based on application configuration."""

    current_settings = settings or get_settings()

    if current_settings.app_env == "local":
        return LocalStorageProvider()

    if current_settings.app_env == "aws":
        if not current_settings.s3_bucket_name:
            raise ValueError("S3_BUCKET_NAME must be configured when APP_ENV is 'aws'.")

        if s3_client is None:
            session = boto3.Session(
                profile_name=current_settings.aws_profile,
                region_name=current_settings.aws_region,
            )
            s3_client = session.client(
                "s3",
                region_name=current_settings.aws_region,
            )

        return S3StorageProvider(
            bucket_name=current_settings.s3_bucket_name,
            region_name=current_settings.aws_region,
            client=s3_client,
        )

    raise ValueError(f"Unsupported application environment: {current_settings.app_env}")
