"""Tests for the S3 JSON document store."""

import json
from io import BytesIO

import pytest

from src.storage.json_document_store import S3JsonDocumentStore
from src.storage.providers import S3StorageProvider


class InMemoryS3Client:
    """Small S3 client fake for exercising the real storage provider."""

    def __init__(self):
        self.objects = {}

    def put_object(self, Bucket, Key, Body, ContentType):
        self.objects[(Bucket, Key)] = {
            "Body": Body,
            "ContentType": ContentType,
        }
        return {"ETag": '"test-etag"'}

    def get_object(self, Bucket, Key):
        item = self.objects.get((Bucket, Key))
        if item is None:
            raise KeyError(Key)
        return {"Body": BytesIO(item["Body"])}

    def head_object(self, Bucket, Key):
        if (Bucket, Key) not in self.objects:
            from botocore.exceptions import ClientError

            raise ClientError(
                {
                    "Error": {
                        "Code": "404",
                        "Message": "Not Found",
                    }
                },
                "HeadObject",
            )
        return {}

    def delete_object(self, Bucket, Key):
        self.objects.pop((Bucket, Key), None)
        return {}

    def list_objects_v2(
        self,
        Bucket,
        Prefix="",
        ContinuationToken=None,
        MaxKeys=1000,
    ):
        """Return matching objects with basic S3-style pagination."""
        matching_keys = sorted(
            key for bucket, key in self.objects if bucket == Bucket and key.startswith(Prefix)
        )

        start_index = int(ContinuationToken) if ContinuationToken else 0
        page_keys = matching_keys[start_index : start_index + MaxKeys]
        next_index = start_index + len(page_keys)

        response = {
            "IsTruncated": next_index < len(matching_keys),
            "Contents": [{"Key": key} for key in page_keys],
        }

        if response["IsTruncated"]:
            response["NextContinuationToken"] = str(next_index)

        return response


@pytest.fixture
def document_store():
    """Create a document store backed by an in-memory S3 client."""
    client = InMemoryS3Client()
    provider = S3StorageProvider(
        bucket_name="test-banking-bucket",
        region_name="ap-south-1",
        client=client,
    )
    return S3JsonDocumentStore(
        storage_provider=provider,
        prefix="banking-recovery/workflows",
    )


def test_save_and_get_document(document_store):
    document = {
        "workflow_id": "WF-12345",
        "status": "WAITING_FOR_APPROVAL",
        "stage_results": {"incident_count": 8},
    }

    key = document_store.save("WF-12345", document)

    assert key == "banking-recovery/workflows/WF-12345.json"
    assert document_store.get("WF-12345") == document


def test_save_writes_valid_json(document_store):
    document = {"repair_id": "REP-12345", "status": "DRAFT"}

    key = document_store.save("REP-12345", document)
    stored = document_store.storage_provider.client.objects[
        (document_store.storage_provider.bucket_name, key)
    ]

    assert json.loads(stored["Body"].decode("utf-8")) == document
    assert stored["ContentType"] == "application/json"


def test_exists_returns_true_and_false(document_store):
    assert document_store.exists("WF-404") is False

    document_store.save("WF-12345", {"status": "PENDING"})

    assert document_store.exists("WF-12345") is True


def test_delete_removes_existing_document(document_store):
    document_store.save("WF-12345", {"status": "PENDING"})

    assert document_store.delete("WF-12345") is True
    assert document_store.exists("WF-12345") is False


def test_delete_returns_false_for_missing_document(document_store):
    assert document_store.delete("WF-MISSING") is False


@pytest.mark.parametrize(
    "document_id",
    [
        "",
        " ",
        ".",
        "..",
        "../outside",
        "folder/document",
        "document name",
        "document:123",
    ],
)
def test_invalid_document_ids_are_rejected(document_store, document_id):
    with pytest.raises(ValueError):
        document_store.save(document_id, {"status": "PENDING"})


def test_non_dictionary_document_is_rejected(document_store):
    with pytest.raises(TypeError):
        document_store.save("WF-12345", ["not", "a", "dictionary"])


def test_document_id_must_be_a_string(document_store):
    with pytest.raises(TypeError):
        document_store.save(12345, {"status": "PENDING"})


def test_prefix_is_normalized():
    client = InMemoryS3Client()
    provider = S3StorageProvider(
        bucket_name="test-banking-bucket",
        region_name="ap-south-1",
        client=client,
    )

    store = S3JsonDocumentStore(provider, prefix="banking-recovery/workflows///")

    assert store.prefix == "banking-recovery/workflows"


def test_invalid_prefix_is_rejected():
    client = InMemoryS3Client()
    provider = S3StorageProvider(
        bucket_name="test-banking-bucket",
        region_name="ap-south-1",
        client=client,
    )

    with pytest.raises(ValueError):
        S3JsonDocumentStore(provider, prefix="../outside")


def test_wrong_provider_type_is_rejected():
    with pytest.raises(TypeError):
        S3JsonDocumentStore(storage_provider=object())


def test_list_document_ids_returns_sorted_ids(document_store):
    document_store.save("wfdoc-002", {"version": 2})
    document_store.save("wfdoc-001", {"version": 1})

    assert document_store.list_document_ids() == [
        "wfdoc-001",
        "wfdoc-002",
    ]


def test_list_document_ids_ignores_nested_and_invalid_keys(document_store):
    provider = document_store.storage_provider
    prefix = document_store.prefix

    provider.write_json(
        {"status": "PENDING"},
        f"{prefix}/valid-document.json",
    )
    provider.write_json(
        {"status": "PENDING"},
        f"{prefix}/nested/hidden-document.json",
    )
    provider.write_json(
        {"status": "PENDING"},
        f"{prefix}/invalid document.json",
    )

    assert document_store.list_document_ids() == ["valid-document"]


def test_list_document_ids_returns_empty_for_empty_prefix(document_store):
    assert document_store.list_document_ids() == []


def test_list_document_keys_returns_valid_malformed_and_nested_keys(document_store):
    """Raw listing must expose every object under the document-store prefix."""
    provider = document_store.storage_provider
    prefix = document_store.prefix

    provider.write_json(
        {"status": "PENDING"},
        f"{prefix}/wfdoc-001.json",
    )

    provider.write_json(
        {"status": "PENDING"},
        f"{prefix}/invalid document.json",
    )

    provider.write_json(
        {"status": "PENDING"},
        f"{prefix}/nested/hidden-document.json",
    )

    provider.client.put_object(
        Bucket=provider.bucket_name,
        Key=f"{prefix}/unexpected.txt",
        Body=b"unexpected content",
        ContentType="text/plain",
    )

    assert document_store.list_document_keys() == [
        f"{prefix}/invalid document.json",
        f"{prefix}/nested/hidden-document.json",
        f"{prefix}/unexpected.txt",
        f"{prefix}/wfdoc-001.json",
    ]


def test_list_document_keys_excludes_objects_outside_prefix(document_store):
    """Raw listing must not include objects belonging to another prefix."""
    provider = document_store.storage_provider

    provider.write_json(
        {"status": "PENDING"},
        f"{document_store.prefix}/wfdoc-001.json",
    )

    provider.write_json(
        {"status": "PENDING"},
        "banking-recovery/repairs/repdoc-001.json",
    )

    assert document_store.list_document_keys() == [
        f"{document_store.prefix}/wfdoc-001.json",
    ]
