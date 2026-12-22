"""Tests for local and AWS idempotency store selection."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from src.recovery.dynamodb_idempotency_store import DynamoDBIdempotencyStore
from src.recovery.idempotency_factory import create_idempotency_store
from src.recovery.idempotency_store import IdempotencyStore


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
    store_path = tmp_path / "idempotency.json"

    store = create_idempotency_store(
        settings=local_settings,
        store_path=store_path,
    )

    assert isinstance(store, IdempotencyStore)
    assert store.store_path == Path(store_path)


def test_local_environment_uses_default_path(local_settings):
    store = create_idempotency_store(settings=local_settings)

    assert isinstance(store, IdempotencyStore)


def test_aws_environment_requires_table_name(
    aws_settings,
    monkeypatch,
):
    monkeypatch.delenv("DYNAMODB_IDEMPOTENCY_TABLE", raising=False)

    with pytest.raises(ValueError, match="DYNAMODB_IDEMPOTENCY_TABLE"):
        create_idempotency_store(settings=aws_settings)


def test_aws_environment_uses_injected_table(aws_settings):
    table = MagicMock()

    store = create_idempotency_store(
        settings=aws_settings,
        dynamodb_table=table,
    )

    assert isinstance(store, DynamoDBIdempotencyStore)
    assert store.table is table


def test_aws_environment_uses_injected_resource(
    aws_settings,
    monkeypatch,
):
    monkeypatch.setenv(
        "DYNAMODB_IDEMPOTENCY_TABLE",
        "banking-recovery-idempotency",
    )

    table = MagicMock()
    resource = MagicMock()
    resource.Table.return_value = table

    store = create_idempotency_store(
        settings=aws_settings,
        dynamodb_resource=resource,
    )

    resource.Table.assert_called_once_with("banking-recovery-idempotency")
    assert isinstance(store, DynamoDBIdempotencyStore)
    assert store.table is table


def test_aws_environment_uses_explicit_table_name(aws_settings):
    table = MagicMock()
    resource = MagicMock()
    resource.Table.return_value = table

    store = create_idempotency_store(
        settings=aws_settings,
        dynamodb_resource=resource,
        table_name="custom-idempotency-table",
    )

    resource.Table.assert_called_once_with("custom-idempotency-table")
    assert isinstance(store, DynamoDBIdempotencyStore)


def test_unsupported_environment_is_rejected():
    settings = SimpleNamespace(
        app_env="invalid",
        aws_region="ap-south-1",
        aws_profile=None,
    )

    with pytest.raises(ValueError, match="Unsupported"):
        create_idempotency_store(settings=settings)
