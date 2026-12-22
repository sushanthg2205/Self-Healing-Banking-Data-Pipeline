"""Tests for the local Step Functions task-token store."""

import json
import time

import pytest

from src.recovery.task_token_store import (
    DuplicateTaskTokenError,
    TaskTokenStore,
    TaskTokenStoreError,
)


@pytest.fixture
def store(tmp_path):
    return TaskTokenStore(tmp_path / "task_tokens.json")


def test_save_task_token(store):
    result = store.save(
        "WF-100",
        "RP-100",
        "secret-task-token",
        int(time.time()) + 300,
    )

    assert result["status"] == "PENDING"
    assert result["workflow_id"] == "WF-100"
    assert result["repair_id"] == "RP-100"


def test_get_task_token(store):
    token = "secret-task-token"
    store.save("WF-100", "RP-100", token, int(time.time()) + 300)

    result = store.get("WF-100", "RP-100")

    assert result is not None
    assert result["task_token"] == token


def test_missing_token_returns_none(store):
    assert store.get("WF-404", "RP-404") is None


def test_duplicate_active_token_is_rejected(store):
    expiry = int(time.time()) + 300
    store.save("WF-100", "RP-100", "token-one", expiry)

    with pytest.raises(DuplicateTaskTokenError):
        store.save("WF-100", "RP-100", "token-two", expiry)


def test_expired_token_is_not_returned(store):
    store.save(
        "WF-100",
        "RP-100",
        "expired-token",
        int(time.time()) + 1,
    )

    time.sleep(1.1)

    assert store.get("WF-100", "RP-100") is None


def test_expired_token_can_be_replaced(store):
    store.save(
        "WF-100",
        "RP-100",
        "old-token",
        int(time.time()) + 1,
    )

    time.sleep(1.1)

    result = store.save(
        "WF-100",
        "RP-100",
        "new-token",
        int(time.time()) + 300,
    )

    assert result["status"] == "PENDING"
    assert store.get("WF-100", "RP-100")["task_token"] == "new-token"


def test_delete_token(store):
    store.save(
        "WF-100",
        "RP-100",
        "secret-task-token",
        int(time.time()) + 300,
    )

    assert store.delete("WF-100", "RP-100") is True
    assert store.get("WF-100", "RP-100") is None


def test_delete_missing_token_returns_false(store):
    assert store.delete("WF-404", "RP-404") is False


def test_reject_empty_task_token(store):
    with pytest.raises(ValueError):
        store.save("WF-100", "RP-100", " ", int(time.time()) + 300)


def test_reject_expired_timestamp(store):
    with pytest.raises(ValueError):
        store.save("WF-100", "RP-100", "token", 1)


def test_reject_invalid_expiration_type(store):
    with pytest.raises(ValueError):
        store.save("WF-100", "RP-100", "token", True)


def test_token_is_not_returned_in_save_metadata(store):
    result = store.save(
        "WF-100",
        "RP-100",
        "secret-task-token",
        int(time.time()) + 300,
    )

    assert "task_token" not in result


def test_token_is_removed_from_storage_after_delete(store):
    store.save(
        "WF-100",
        "RP-100",
        "secret-task-token",
        int(time.time()) + 300,
    )

    store.delete("WF-100", "RP-100")

    records = json.loads(store.store_path.read_text(encoding="utf-8"))

    assert records == {}


def test_corrupt_storage_raises_error(store):
    store.store_path.parent.mkdir(parents=True, exist_ok=True)
    store.store_path.write_text("{invalid", encoding="utf-8")

    with pytest.raises(TaskTokenStoreError):
        store.get("WF-100", "RP-100")


def test_claim_changes_status_to_processing(store):
    store.save("WF-100", "RP-100", "secret-token", int(time.time()) + 300)

    result = store.claim("WF-100", "RP-100", "callback-001")

    assert result is not None
    assert result["status"] == "PROCESSING"
    assert result["claim_id"] == "callback-001"
    assert result["task_token"] == "secret-token"


def test_second_claim_is_rejected(store):
    store.save("WF-100", "RP-100", "secret-token", int(time.time()) + 300)

    first = store.claim("WF-100", "RP-100", "callback-001")
    second = store.claim("WF-100", "RP-100", "callback-002")

    assert first is not None
    assert second is None


def test_claim_can_be_released_for_retry(store):
    store.save("WF-100", "RP-100", "secret-token", int(time.time()) + 300)
    store.claim("WF-100", "RP-100", "callback-001")

    assert store.release("WF-100", "RP-100", "callback-001") is True

    result = store.get("WF-100", "RP-100")

    assert result is not None
    assert result["status"] == "PENDING"


def test_wrong_claim_cannot_release_token(store):
    store.save("WF-100", "RP-100", "secret-token", int(time.time()) + 300)
    store.claim("WF-100", "RP-100", "callback-001")

    assert store.release("WF-100", "RP-100", "callback-002") is False


def test_complete_removes_claimed_token(store):
    store.save("WF-100", "RP-100", "secret-token", int(time.time()) + 300)
    store.claim("WF-100", "RP-100", "callback-001")

    assert store.complete("WF-100", "RP-100", "callback-001") is True
    assert store.get("WF-100", "RP-100") is None


def test_wrong_claim_cannot_complete_token(store):
    store.save("WF-100", "RP-100", "secret-token", int(time.time()) + 300)
    store.claim("WF-100", "RP-100", "callback-001")

    assert store.complete("WF-100", "RP-100", "callback-002") is False
    assert store.get("WF-100", "RP-100") is None


def test_get_status_returns_pending_without_exposing_token(store):
    store.save("WF-100", "RP-100", "secret-token", int(time.time()) + 300)

    assert store.get_status("WF-100", "RP-100") == "PENDING"


def test_get_status_returns_processing_without_exposing_token(store):
    store.save("WF-100", "RP-100", "secret-token", int(time.time()) + 300)
    store.claim("WF-100", "RP-100", "callback-001")

    assert store.get_status("WF-100", "RP-100") == "PROCESSING"


def test_get_status_returns_none_for_missing_token(store):
    assert store.get_status("WF-100", "RP-100") is None


def test_get_status_removes_expired_token(store):
    store.save("WF-100", "RP-100", "secret-token", int(time.time()) + 300)

    # Change the stored expiry to a timestamp in the past.
    records = store._read_records()
    records["WF-100::RP-100"]["expires_at"] = int(time.time()) - 1
    store._write_records(records)

    assert store.get_status("WF-100", "RP-100") is None
    assert store.get("WF-100", "RP-100") is None
