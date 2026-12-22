"""Factory for local and AWS DynamoDB task-token stores."""

import os
from pathlib import Path
from typing import Any

import boto3

from config.settings import RECOVERY_DATA_DIR, Settings
from src.recovery.dynamodb_task_token_store import DynamoDBTaskTokenStore
from src.recovery.task_token_store import TaskTokenStore

DEFAULT_TASK_TOKEN_PATH = RECOVERY_DATA_DIR / "lambda" / "task_tokens.json"


def create_task_token_store(
    settings: Settings | None = None,
    store_path: Path | str | None = None,
    dynamodb_table: Any | None = None,
    dynamodb_resource: Any | None = None,
    table_name: str | None = None,
) -> TaskTokenStore | DynamoDBTaskTokenStore:
    """Create the task-token store for the configured environment.

    Local mode uses JSON persistence.

    AWS mode uses DynamoDB. A table or resource may be injected
    for testing; otherwise, a boto3 DynamoDB resource is created.
    """
    if settings is None:
        settings = Settings.from_env()

    if settings.app_env == "local":
        return TaskTokenStore(store_path=store_path or DEFAULT_TASK_TOKEN_PATH)

    if settings.app_env == "aws":
        resolved_table_name = table_name or os.getenv("DYNAMODB_TASK_TOKEN_TABLE", "").strip()

        if dynamodb_table is None and not resolved_table_name:
            raise ValueError("DYNAMODB_TASK_TOKEN_TABLE must be configured when APP_ENV=aws.")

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

        return DynamoDBTaskTokenStore(table=dynamodb_table)

    raise ValueError(
        "Unsupported application environment. APP_ENV must be either 'local' or 'aws'."
    )
