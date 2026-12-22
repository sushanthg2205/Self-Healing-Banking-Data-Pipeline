"""Factory for local and AWS DynamoDB idempotency stores."""

import os
from pathlib import Path
from typing import Any

import boto3

from config.settings import RECOVERY_DATA_DIR, Settings
from src.recovery.dynamodb_idempotency_store import DynamoDBIdempotencyStore
from src.recovery.idempotency_store import IdempotencyStore

DEFAULT_IDEMPOTENCY_PATH = RECOVERY_DATA_DIR / "lambda" / "idempotency_requests.json"


def create_idempotency_store(
    settings: Settings | None = None,
    store_path: Path | str | None = None,
    dynamodb_table: Any | None = None,
    dynamodb_resource: Any | None = None,
    table_name: str | None = None,
) -> IdempotencyStore | DynamoDBIdempotencyStore:
    """Create the idempotency store for the configured environment.

    Local mode uses the existing JSON store.

    AWS mode uses a DynamoDB table. A table or resource may be injected
    for testing; otherwise, a boto3 DynamoDB resource is created.
    """
    if settings is None:
        settings = Settings.from_env()

    if settings.app_env == "local":
        return IdempotencyStore(store_path=store_path or DEFAULT_IDEMPOTENCY_PATH)

    if settings.app_env == "aws":
        resolved_table_name = table_name or os.getenv("DYNAMODB_IDEMPOTENCY_TABLE", "").strip()

        if dynamodb_table is None and not resolved_table_name:
            raise ValueError("DYNAMODB_IDEMPOTENCY_TABLE must be configured when APP_ENV=aws.")

        if dynamodb_table is None:
            if dynamodb_resource is None:
                session = boto3.Session(
                    profile_name=settings.aws_profile or None,
                    region_name=settings.aws_region,
                )
                dynamodb_resource = session.resource(
                    "dynamodb",
                    region_name=settings.aws_region,
                )

            dynamodb_table = dynamodb_resource.Table(resolved_table_name)

        return DynamoDBIdempotencyStore(table=dynamodb_table)

    raise ValueError(
        "Unsupported application environment. APP_ENV must be either 'local' or 'aws'."
    )
