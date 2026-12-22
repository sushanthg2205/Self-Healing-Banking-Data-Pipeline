"""Tests for local and AWS task-token store selection."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from src.recovery.dynamodb_task_token_store import DynamoDBTaskTokenStore
from src.recovery.task_token_factory import (
    DEFAULT_TASK_TOKEN_PATH,
    create_task_token_store,
)
from src.recovery.task_token_store import TaskTokenStore


@pytest.fixture
def local_settings():
    return SimpleNamespace(
        app_env="local",
        aws_region="ap-south-1",
        aws_profile=None,
    )


@pytest.fixture
def aws_settings():
    return SimpleNamespace(
        app_env="aws",
        aws_region="ap-south-1",
        aws_profile=None,
    )


def test_local_environment_creates_json_store(local_settings, tmp_path):
    store_path = tmp_path / "task_tokens.json"

    store = create_task_token_store(
        settings=local_settings,
        store_path=store_path,
    )

    assert isinstance(store, TaskTokenStore)
    assert store.store_path == Path(store_path)


def test_local_environment_uses_default_path(local_settings):
    store = create_task_token_store(settings=local_settings)

    assert isinstance(store, TaskTokenStore)
    assert store.store_path == DEFAULT_TASK_TOKEN_PATH


def test_aws_environment_requires_table_name(aws_settings, monkeypatch):
    monkeypatch.delenv("DYNAMODB_TASK_TOKEN_TABLE", raising=False)

    with pytest.raises(ValueError, match="DYNAMODB_TASK_TOKEN_TABLE"):
        create_task_token_store(settings=aws_settings)


def test_aws_environment_uses_injected_table(aws_settings):
    table = MagicMock()

    store = create_task_token_store(
        settings=aws_settings,
        dynamodb_table=table,
    )

    assert isinstance(store, DynamoDBTaskTokenStore)
    assert store.table is table


def test_aws_environment_uses_injected_resource(
    aws_settings,
    monkeypatch,
):
    monkeypatch.setenv(
        "DYNAMODB_TASK_TOKEN_TABLE",
        "banking-recovery-task-tokens",
    )

    table = MagicMock()
    resource = MagicMock()
    resource.Table.return_value = table

    store = create_task_token_store(
        settings=aws_settings,
        dynamodb_resource=resource,
    )

    resource.Table.assert_called_once_with("banking-recovery-task-tokens")
    assert isinstance(store, DynamoDBTaskTokenStore)
    assert store.table is table


def test_aws_environment_uses_explicit_table_name(aws_settings):
    table = MagicMock()
    resource = MagicMock()
    resource.Table.return_value = table

    store = create_task_token_store(
        settings=aws_settings,
        dynamodb_resource=resource,
        table_name="custom-task-token-table",
    )

    resource.Table.assert_called_once_with("custom-task-token-table")
    assert isinstance(store, DynamoDBTaskTokenStore)
    assert store.table is table


def test_explicit_table_name_takes_precedence_over_environment(
    aws_settings,
    monkeypatch,
):
    monkeypatch.setenv(
        "DYNAMODB_TASK_TOKEN_TABLE",
        "environment-task-token-table",
    )

    table = MagicMock()
    resource = MagicMock()
    resource.Table.return_value = table

    store = create_task_token_store(
        settings=aws_settings,
        dynamodb_resource=resource,
        table_name="explicit-task-token-table",
    )

    resource.Table.assert_called_once_with("explicit-task-token-table")
    assert isinstance(store, DynamoDBTaskTokenStore)


def test_unsupported_environment_is_rejected():
    settings = SimpleNamespace(
        app_env="invalid",
        aws_region="ap-south-1",
        aws_profile=None,
    )

    with pytest.raises(ValueError, match="Unsupported"):
        create_task_token_store(settings=settings)
