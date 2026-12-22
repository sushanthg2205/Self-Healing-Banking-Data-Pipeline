"""Tests for read-only S3 and DynamoDB persistence reconciliation."""

from io import BytesIO

import pytest

from src.storage.json_document_store import S3JsonDocumentStore
from src.storage.persistence_reconciliation import (
    PersistenceReconciliationError,
    S3DynamoDBReconciler,
)
from src.storage.providers import S3StorageProvider


class InMemoryS3Client:
    """Minimal paginated S3 client fake."""

    def __init__(self):
        self.objects = {}

    def put_object(self, Bucket, Key, Body, ContentType):
        self.objects[(Bucket, Key)] = {
            "Body": Body,
            "ContentType": ContentType,
        }
        return {}

    def get_object(self, Bucket, Key):
        item = self.objects[(Bucket, Key)]
        return {"Body": BytesIO(item["Body"])}

    def head_object(self, Bucket, Key):
        if (Bucket, Key) not in self.objects:
            from botocore.exceptions import ClientError

            raise ClientError(
                {"Error": {"Code": "404", "Message": "Not Found"}},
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
        keys = sorted(
            key for bucket, key in self.objects if bucket == Bucket and key.startswith(Prefix)
        )

        start = int(ContinuationToken) if ContinuationToken else 0
        page = keys[start : start + MaxKeys]
        next_index = start + len(page)

        result = {
            "IsTruncated": next_index < len(keys),
            "Contents": [{"Key": key} for key in page],
        }

        if result["IsTruncated"]:
            result["NextContinuationToken"] = str(next_index)

        return result


class InMemoryDynamoDBTable:
    """Paginated, read-only DynamoDB table fake."""

    def __init__(self, items=None, page_size=2):
        self.items = list(items or [])
        self.page_size = page_size
        self.scan_calls = 0

    def scan(self, ConsistentRead=False, ExclusiveStartKey=None):
        self.scan_calls += 1

        start = ExclusiveStartKey["offset"] if ExclusiveStartKey else 0
        page = self.items[start : start + self.page_size]
        next_offset = start + len(page)

        result = {"Items": [dict(item) for item in page]}

        if next_offset < len(self.items):
            result["LastEvaluatedKey"] = {"offset": next_offset}

        return result


@pytest.fixture
def environment():
    """Create shared S3 storage and an empty DynamoDB fake."""
    client = InMemoryS3Client()

    provider = S3StorageProvider(
        bucket_name="test-banking-bucket",
        region_name="ap-south-1",
        client=client,
    )

    store = S3JsonDocumentStore(
        storage_provider=provider,
        prefix="banking-recovery",
    )

    table = InMemoryDynamoDBTable()

    return table, store, client


def workflow_metadata(
    workflow_id,
    document_id,
    version=1,
):
    return {
        "workflow_id": workflow_id,
        "version": version,
        "batch_id": "BATCH-001",
        "status": "WAITING_FOR_APPROVAL",
        "created_at": "2026-12-22T10:00:00+00:00",
        "updated_at": "2026-12-22T10:00:00+00:00",
        "document_id": document_id,
    }


def repair_metadata(
    repair_id,
    document_id,
    version=1,
):
    return {
        "repair_id": repair_id,
        "version": version,
        "incident_id": "INC-001",
        "status": "DRAFT",
        "created_at": "2026-12-22T10:00:00+00:00",
        "document_id": document_id,
    }


def test_clean_workflow_persistence_returns_clean_report(environment):
    table, store, _ = environment

    document_id = "wfdoc-001"
    store.save(
        document_id,
        {
            "workflow_id": "WF-001",
            "version": 1,
        },
    )

    table.items.append(workflow_metadata("WF-001", document_id))

    report = S3DynamoDBReconciler(
        table,
        store,
        "workflow",
    ).reconcile()

    assert report["repository_type"] == "workflow"
    assert report["scanned_metadata_count"] == 1
    assert report["valid_metadata_count"] == 1
    assert report["recognized_s3_document_count"] == 1
    assert report["orphan_document_ids"] == []
    assert report["missing_document_ids"] == []
    assert report["malformed_object_keys"] == []
    assert report["errors"] == []
    assert report["is_clean"] is True
    assert report["read_only"] is True


def test_reconciliation_detects_orphan_and_missing_documents(environment):
    table, store, _ = environment

    store.save("wfdoc-orphan", {"workflow_id": "WF-ORPHAN"})

    table.items.append(
        workflow_metadata(
            "WF-MISSING",
            "wfdoc-missing",
        )
    )

    report = S3DynamoDBReconciler(
        table,
        store,
        "workflow",
    ).reconcile()

    assert report["orphan_document_ids"] == ["wfdoc-orphan"]
    assert report["missing_document_ids"] == ["wfdoc-missing"]
    assert report["is_clean"] is False


def test_workflow_reconciliation_ignores_valid_repair_documents(environment):
    table, store, _ = environment

    store.save("repdoc-001", {"repair_id": "REP-001"})
    store.save("wfdoc-001", {"workflow_id": "WF-001"})

    table.items.append(workflow_metadata("WF-001", "wfdoc-001"))

    report = S3DynamoDBReconciler(
        table,
        store,
        "workflow",
    ).reconcile()

    assert report["orphan_document_ids"] == []
    assert report["missing_document_ids"] == []
    assert report["malformed_object_keys"] == []
    assert report["recognized_s3_document_count"] == 1
    assert report["is_clean"] is True


def test_reconciliation_detects_malformed_s3_keys(environment):
    table, store, client = environment

    store.save("wfdoc-valid", {"workflow_id": "WF-VALID"})

    client.put_object(
        Bucket=store.storage_provider.bucket_name,
        Key="banking-recovery/nested/wfdoc-hidden.json",
        Body=b"{}",
        ContentType="application/json",
    )

    client.put_object(
        Bucket=store.storage_provider.bucket_name,
        Key="banking-recovery/unexpected.txt",
        Body=b"unexpected",
        ContentType="text/plain",
    )

    client.put_object(
        Bucket=store.storage_provider.bucket_name,
        Key="banking-recovery/unknown-001.json",
        Body=b"{}",
        ContentType="application/json",
    )

    report = S3DynamoDBReconciler(
        table,
        store,
        "workflow",
    ).reconcile()

    assert report["malformed_object_keys"] == [
        "banking-recovery/nested/wfdoc-hidden.json",
        "banking-recovery/unexpected.txt",
        "banking-recovery/unknown-001.json",
    ]
    assert report["is_clean"] is False


def test_reconciliation_detects_duplicate_document_references(environment):
    table, store, _ = environment

    store.save("wfdoc-shared", {"workflow_id": "WF-001"})

    table.items.extend(
        [
            workflow_metadata("WF-001", "wfdoc-shared"),
            workflow_metadata("WF-002", "wfdoc-shared"),
        ]
    )

    report = S3DynamoDBReconciler(
        table,
        store,
        "workflow",
    ).reconcile()

    assert report["duplicate_document_references"] == {"wfdoc-shared": 2}
    assert report["is_clean"] is False


def test_reconciliation_reports_invalid_metadata_and_continues(environment):
    table, store, _ = environment

    table.items.extend(
        [
            {"workflow_id": "WF-BROKEN"},
            workflow_metadata("WF-VALID", "wfdoc-missing"),
        ]
    )

    report = S3DynamoDBReconciler(
        table,
        store,
        "workflow",
    ).reconcile()

    assert report["scanned_metadata_count"] == 2
    assert report["valid_metadata_count"] == 1
    assert len(report["errors"]) == 1
    assert "missing fields" in report["errors"][0]
    assert report["missing_document_ids"] == ["wfdoc-missing"]


def test_repair_reconciliation_uses_repair_document_prefix(environment):
    table, store, _ = environment

    store.save("repdoc-001", {"repair_id": "REP-001"})
    store.save("wfdoc-001", {"workflow_id": "WF-001"})

    table.items.append(repair_metadata("REP-001", "repdoc-001"))

    report = S3DynamoDBReconciler(
        table,
        store,
        "repair",
    ).reconcile()

    assert report["repository_type"] == "repair"
    assert report["recognized_s3_document_count"] == 1
    assert report["orphan_document_ids"] == []
    assert report["missing_document_ids"] == []
    assert report["is_clean"] is True


def test_reconciliation_scans_multiple_dynamodb_pages(environment):
    table, store, _ = environment

    for index in range(5):
        document_id = f"wfdoc-{index:03d}"
        store.save(
            document_id,
            {"workflow_id": f"WF-{index:03d}"},
        )
        table.items.append(
            workflow_metadata(
                f"WF-{index:03d}",
                document_id,
            )
        )

    report = S3DynamoDBReconciler(
        table,
        store,
        "workflow",
    ).reconcile()

    assert table.scan_calls == 3
    assert report["scanned_metadata_count"] == 5
    assert report["recognized_s3_document_count"] == 5
    assert report["is_clean"] is True


def test_invalid_repository_type_is_rejected(environment):
    table, store, _ = environment

    with pytest.raises(
        PersistenceReconciliationError,
        match="workflow or repair",
    ):
        S3DynamoDBReconciler(
            table,
            store,
            "customer",
        )


def test_invalid_table_is_rejected(environment):
    _, store, _ = environment

    with pytest.raises(
        PersistenceReconciliationError,
        match="scan",
    ):
        S3DynamoDBReconciler(
            object(),
            store,
            "workflow",
        )


def test_invalid_document_store_is_rejected():
    with pytest.raises(TypeError, match="S3JsonDocumentStore"):
        S3DynamoDBReconciler(
            object(),
            object(),
            "workflow",
        )
