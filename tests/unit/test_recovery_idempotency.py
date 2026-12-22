"""Tests for the local recovery idempotency store."""

import pytest

from src.recovery.idempotency_store import (
    DuplicateRequestError,
    IdempotencyStore,
)


def test_register_new_request(tmp_path):
    store = IdempotencyStore(tmp_path / "requests.json")

    record = store.register("REQ-001", "approve_repair")

    assert record["request_id"] == "REQ-001"
    assert record["status"] == "IN_PROGRESS"
    assert store.get("REQ-001") == record


def test_reject_duplicate_request_id(tmp_path):
    store = IdempotencyStore(tmp_path / "requests.json")
    store.register("REQ-001", "approve_repair")

    with pytest.raises(DuplicateRequestError):
        store.register("REQ-001", "approve_repair")


def test_update_request_to_completed(tmp_path):
    store = IdempotencyStore(tmp_path / "requests.json")
    store.register("REQ-001", "approve_repair")

    updated = store.update(
        "REQ-001",
        "COMPLETED",
        result={"status": "APPROVED"},
    )

    assert updated["status"] == "COMPLETED"
    assert updated["result"]["status"] == "APPROVED"


def test_update_request_to_failed(tmp_path):
    store = IdempotencyStore(tmp_path / "requests.json")
    store.register("REQ-001", "approve_repair")

    updated = store.update(
        "REQ-001",
        "FAILED",
        error="Approval failed.",
    )

    assert updated["status"] == "FAILED"
    assert updated["error"] == "Approval failed."


def test_persist_request_between_instances(tmp_path):
    path = tmp_path / "requests.json"

    first_store = IdempotencyStore(path)
    first_store.register("REQ-001", "approve_repair")

    second_store = IdempotencyStore(path)

    assert second_store.get("REQ-001")["status"] == "IN_PROGRESS"


def test_get_unknown_request_returns_none(tmp_path):
    store = IdempotencyStore(tmp_path / "requests.json")

    assert store.get("REQ-UNKNOWN") is None


def test_reject_empty_request_id(tmp_path):
    store = IdempotencyStore(tmp_path / "requests.json")

    with pytest.raises(ValueError):
        store.register(" ", "approve_repair")


def test_reject_oversized_request_id(tmp_path):
    store = IdempotencyStore(tmp_path / "requests.json")

    with pytest.raises(ValueError):
        store.register("R" * 201, "approve_repair")


def test_reject_invalid_status(tmp_path):
    store = IdempotencyStore(tmp_path / "requests.json")
    store.register("REQ-001", "approve_repair")

    with pytest.raises(ValueError):
        store.update("REQ-001", "UNKNOWN")


def test_reject_update_for_unknown_request(tmp_path):
    store = IdempotencyStore(tmp_path / "requests.json")

    with pytest.raises(KeyError):
        store.update("REQ-UNKNOWN", "COMPLETED")
