"""Tests for Lambda handler idempotency factory integration."""

from unittest.mock import MagicMock

from src.recovery.lambda_handler import RecoveryLambdaHandler


def test_handler_uses_factory_when_store_is_not_injected(monkeypatch):
    expected_store = MagicMock()
    factory_calls = []

    def fake_factory(settings=None):
        factory_calls.append(settings)
        return expected_store

    monkeypatch.setattr(
        "src.recovery.lambda_handler.create_idempotency_store",
        fake_factory,
    )

    service = MagicMock()

    handler = RecoveryLambdaHandler(
        approval_service=service,
    )

    assert handler.idempotency_store is expected_store
    assert handler.approval_service is service
    assert factory_calls == [None]


def test_handler_passes_settings_to_factory(monkeypatch):
    expected_store = MagicMock()
    settings = MagicMock()
    received_settings = []

    def fake_factory(settings=None):
        received_settings.append(settings)
        return expected_store

    monkeypatch.setattr(
        "src.recovery.lambda_handler.create_idempotency_store",
        fake_factory,
    )

    handler = RecoveryLambdaHandler(
        approval_service=MagicMock(),
        settings=settings,
    )

    assert handler.idempotency_store is expected_store
    assert received_settings == [settings]


def test_injected_store_takes_precedence_over_factory(monkeypatch):
    injected_store = MagicMock()

    def unexpected_factory(settings=None):
        raise AssertionError("Factory must not be called.")

    monkeypatch.setattr(
        "src.recovery.lambda_handler.create_idempotency_store",
        unexpected_factory,
    )

    handler = RecoveryLambdaHandler(
        approval_service=MagicMock(),
        idempotency_store=injected_store,
    )

    assert handler.idempotency_store is injected_store
