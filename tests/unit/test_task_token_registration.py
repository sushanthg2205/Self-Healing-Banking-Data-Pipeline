"""Tests for Step Functions task-token registration."""

import json
import time

import pytest

from src.recovery.task_token_registration import (
    TaskTokenRegistrationHandler,
)
from src.recovery.task_token_store import TaskTokenStore


@pytest.fixture
def setup_handler(tmp_path):
    store = TaskTokenStore(tmp_path / "task_tokens.json")
    return TaskTokenRegistrationHandler(store), store


def make_event(**overrides):
    event = {
        "workflow_id": "WF-100",
        "repair_id": "RP-100",
        "task_token": "secret-task-token",
    }
    event.update(overrides)
    return event


def response_body(response):
    return json.loads(response["body"])


def test_register_task_token(setup_handler):
    handler, store = setup_handler

    response = handler.handle(make_event())

    assert response["statusCode"] == 200
    assert response_body(response)["status"] == "REGISTERED"
    assert store.get("WF-100", "RP-100") is not None


def test_registration_does_not_expose_token(setup_handler):
    handler, _ = setup_handler

    response = handler.handle(make_event())

    assert "secret-task-token" not in response["body"]


def test_registration_returns_expiration(setup_handler):
    handler, _ = setup_handler

    response = handler.handle(make_event())

    body = response_body(response)

    assert body["expires_at"] > int(time.time())


def test_duplicate_active_token_is_rejected(setup_handler):
    handler, _ = setup_handler

    first = handler.handle(make_event())
    second = handler.handle(make_event())

    assert first["statusCode"] == 200
    assert second["statusCode"] == 409


@pytest.mark.parametrize(
    "field",
    ["workflow_id", "repair_id", "task_token"],
)
def test_missing_required_field_is_rejected(setup_handler, field):
    handler, _ = setup_handler
    event = make_event()
    del event[field]

    response = handler.handle(event)

    assert response["statusCode"] == 400


def test_non_dictionary_event_is_rejected(setup_handler):
    handler, _ = setup_handler

    response = handler.handle("invalid")

    assert response["statusCode"] == 400


@pytest.mark.parametrize("ttl", [True, 59, 86401, "300"])
def test_invalid_ttl_is_rejected(setup_handler, ttl):
    handler, _ = setup_handler

    response = handler.handle(make_event(ttl_seconds=ttl))

    assert response["statusCode"] == 400


def test_custom_ttl_is_used(setup_handler):
    handler, _ = setup_handler

    before = int(time.time())
    response = handler.handle(make_event(ttl_seconds=600))
    after = int(time.time())

    expiry = response_body(response)["expires_at"]

    assert before + 600 <= expiry <= after + 600


def test_empty_task_token_is_rejected(setup_handler):
    handler, _ = setup_handler

    response = handler.handle(make_event(task_token=" "))

    assert response["statusCode"] == 400
