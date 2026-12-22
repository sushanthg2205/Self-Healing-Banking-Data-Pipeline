"""Factories for local SQL and AWS Athena query providers."""

from pathlib import Path
from typing import Any

import boto3

from config.settings import PROJECT_ROOT, Settings, get_settings
from src.storage.athena import AthenaProvider, AwsAthenaProvider
from src.storage.local_athena import LocalAthenaProvider


def create_athena_provider(
    settings: Settings | None = None,
    athena_client: Any | None = None,
) -> AthenaProvider:
    """Create the AWS Athena provider explicitly."""
    current_settings = settings or get_settings()

    if current_settings.app_env != "aws":
        raise RuntimeError(
            "AWS Athena requires APP_ENV='aws'. "
            "Use create_query_provider() for local SQL execution."
        )

    if not current_settings.athena_results_location:
        raise ValueError(
            "ATHENA_RESULTS_LOCATION must be configured for Athena queries. "
            "Set it to an S3 location such as "
            "'s3://your-bucket/athena-results/'."
        )

    if athena_client is None:
        session = boto3.Session(
            profile_name=current_settings.aws_profile,
            region_name=current_settings.aws_region,
        )
        athena_client = session.client(
            "athena",
            region_name=current_settings.aws_region,
        )

    return AwsAthenaProvider(
        region_name=current_settings.aws_region,
        database_name=current_settings.glue_database_name,
        catalog_name=current_settings.athena_catalog_name,
        workgroup=current_settings.athena_workgroup,
        results_location=current_settings.athena_results_location,
        client=athena_client,
    )


def create_query_provider(
    settings: Settings | None = None,
    athena_client: Any | None = None,
    catalog_path: str | Path | None = None,
    duckdb_connection: Any | None = None,
) -> AthenaProvider | LocalAthenaProvider:
    """Create the local DuckDB or AWS Athena provider based on APP_ENV."""
    current_settings = settings or get_settings()

    if current_settings.app_env == "local":
        local_catalog_path = (
            Path(catalog_path)
            if catalog_path is not None
            else PROJECT_ROOT / "data" / "catalog" / "catalog.json"
        )

        return LocalAthenaProvider(
            database_name=current_settings.glue_database_name,
            catalog_path=local_catalog_path,
            connection=duckdb_connection,
        )

    if current_settings.app_env == "aws":
        return create_athena_provider(
            settings=current_settings,
            athena_client=athena_client,
        )

    raise ValueError(f"Unsupported application environment: {current_settings.app_env}")
