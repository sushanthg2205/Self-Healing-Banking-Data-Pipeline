"""Tests for DynamoDB and S3-backed repair proposal persistence."""

from io import BytesIO

import pytest
from botocore.exceptions import ClientError

from src.code_repair.dynamodb_repair_repository import (
    DynamoDBRepairRepository,
    DynamoDBRepairRepositoryError,
)
from src.code_repair.models import RepairProposal, RepairStatus
from src.code_repair.repair_repository import (
    RepairConcurrencyError,
    RepairRepositoryError,
)
from src.storage.json_document_store import S3JsonDocumentStore
from src.storage.providers import S3StorageProvider


class InMemoryS3Client:
    """S3 fake used with the real S3 storage provider."""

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
            raise ClientError(
                {"Error": {"Code": "404", "Message": "Not Found"}},
                "HeadObject",
            )

        return {}

    def delete_object(self, Bucket, Key):
        self.objects.pop((Bucket, Key), None)
        return {}


class InMemoryDynamoDBTable:
    """DynamoDB fake supporting conditional repair writes and pagination."""

    def __init__(self, page_size=100):
        self.items = {}
        self.fail_next_put = False
        self.fail_next_update = False
        self.page_size = page_size

    @staticmethod
    def _conditional_error(operation):
        return ClientError(
            {
                "Error": {
                    "Code": "ConditionalCheckFailedException",
                    "Message": "Conditional check failed",
                }
            },
            operation,
        )

    def get_item(self, Key, ConsistentRead=False):
        repair_id = Key["repair_id"]

        if repair_id not in self.items:
            return {}

        return {"Item": dict(self.items[repair_id])}

    def put_item(self, Item, ConditionExpression, ExpressionAttributeNames):
        repair_id = Item["repair_id"]

        if self.fail_next_put:
            self.fail_next_put = False
            raise self._conditional_error("PutItem")

        if repair_id in self.items:
            raise self._conditional_error("PutItem")

        self.items[repair_id] = dict(Item)
        return {}

    def update_item(
        self,
        Key,
        UpdateExpression,
        ConditionExpression,
        ExpressionAttributeNames,
        ExpressionAttributeValues,
        ReturnValues,
    ):
        repair_id = Key["repair_id"]
        current = self.items.get(repair_id)

        if self.fail_next_update:
            self.fail_next_update = False
            raise self._conditional_error("UpdateItem")

        expected_version = ExpressionAttributeValues[":expected_version"]

        if current is None or current["version"] != expected_version:
            raise self._conditional_error("UpdateItem")

        updated = dict(current)

        for field, placeholder in (
            ("version", ":new_version"),
            ("incident_id", ":incident_id"),
            ("status", ":status"),
            ("created_at", ":created_at"),
            ("document_id", ":document_id"),
        ):
            updated[field] = ExpressionAttributeValues[placeholder]

        self.items[repair_id] = updated
        return {"Attributes": dict(updated)}

    def scan(self, Select=None, ConsistentRead=False, ExclusiveStartKey=None):
        records = [dict(self.items[repair_id]) for repair_id in sorted(self.items)]

        if ExclusiveStartKey:
            last_id = ExclusiveStartKey["repair_id"]
            records = [record for record in records if record["repair_id"] > last_id]

        page = records[: self.page_size]
        has_more = len(records) > self.page_size

        if Select == "COUNT":
            response = {"Count": len(page)}
        else:
            response = {"Items": page}

        if has_more and page:
            response["LastEvaluatedKey"] = {"repair_id": page[-1]["repair_id"]}

        return response


def build_proposal(
    repair_id="REP-TEST-001",
    incident_id="INC-TEST-001",
    status=RepairStatus.DRAFT,
):
    """Build a representative repair proposal."""
    return RepairProposal(
        incident_id=incident_id,
        rule_id="CU004",
        dataset_name="customers",
        repair_type="foreign_key_validation",
        title="Validate customer branch references",
        root_cause="Invalid branch references were detected.",
        proposed_change="Validate branch references before processing.",
        target_files=["src/generators/customer_generator.py"],
        risk_level="HIGH",
        rationale="Prevent invalid branch references.",
        manual_review_steps=["Review the proposed change."],
        prohibited_actions=["Do not delete customer records."],
        evidence={"invalid_references": 5},
        code_patch="def validate_branch(branch_id):\n    return bool(branch_id)\n",
        repair_id=repair_id,
        status=status,
    )


@pytest.fixture
def repository():
    """Build the repository with in-memory AWS service fakes."""
    s3_client = InMemoryS3Client()

    storage_provider = S3StorageProvider(
        bucket_name="test-banking-bucket",
        region_name="ap-south-1",
        client=s3_client,
    )

    document_store = S3JsonDocumentStore(
        storage_provider=storage_provider,
        prefix="banking-recovery/repairs",
    )

    table = InMemoryDynamoDBTable()

    instance = DynamoDBRepairRepository(
        table=table,
        document_store=document_store,
    )

    return instance, table, document_store


def test_save_new_repair_proposal(repository):
    repo, table, document_store = repository
    proposal = build_proposal()

    result = repo.save(proposal)

    assert result["repair_id"] == proposal.repair_id
    assert result["version"] == 1
    assert proposal.version == 1
    assert repo.count() == 1
    assert len(table.items) == 1
    assert len(document_store.storage_provider.client.objects) == 1


def test_saved_proposal_document_contains_complete_record(repository):
    repo, table, document_store = repository
    proposal = build_proposal()

    repo.save(proposal)

    metadata = table.items[proposal.repair_id]
    stored = document_store.get(metadata["document_id"])

    assert stored["repair_id"] == proposal.repair_id
    assert stored["incident_id"] == proposal.incident_id
    assert stored["code_patch"] == proposal.code_patch
    assert stored["version"] == 1
    assert stored["status"] == "DRAFT"


def test_get_repair_by_id(repository):
    repo, _, _ = repository
    proposal = build_proposal()

    repo.save(proposal)
    result = repo.get(proposal.repair_id)

    assert result is not None
    assert result["repair_id"] == proposal.repair_id
    assert result["incident_id"] == "INC-TEST-001"
    assert result["version"] == 1
    assert result["code_patch"] == proposal.code_patch


def test_get_missing_repair_returns_none(repository):
    repo, _, _ = repository

    assert repo.get("REP-NOTFOUND") is None


def test_update_existing_repair_increments_version(repository):
    repo, table, _ = repository
    proposal = build_proposal()

    repo.save(proposal)
    first_document_id = table.items[proposal.repair_id]["document_id"]

    proposal.status = RepairStatus.VALIDATED
    repo.save(proposal)

    second_document_id = table.items[proposal.repair_id]["document_id"]

    assert proposal.version == 2
    assert table.items[proposal.repair_id]["version"] == 2
    assert first_document_id != second_document_id

    stored = repo.get(proposal.repair_id)

    assert stored["status"] == "VALIDATED"
    assert stored["version"] == 2


def test_stale_repair_update_is_rejected(repository):
    repo, _, _ = repository
    proposal = build_proposal()

    repo.save(proposal)
    stale_record = repo.get(proposal.repair_id)

    proposal.status = RepairStatus.VALIDATED
    repo.save(proposal)

    stale_record["status"] = "REJECTED"

    with pytest.raises(RepairConcurrencyError, match="Stale repair update"):
        repo.save(stale_record)

    current = repo.get(proposal.repair_id)

    assert current["status"] == "VALIDATED"
    assert current["version"] == 2


def test_conditional_update_failure_is_rejected(repository):
    repo, table, _ = repository
    proposal = build_proposal()

    repo.save(proposal)
    proposal.status = RepairStatus.VALIDATED
    table.fail_next_update = True

    with pytest.raises(
        RepairConcurrencyError,
        match="Concurrent repair update",
    ):
        repo.save(proposal)

    stored = repo.get(proposal.repair_id)

    assert stored["version"] == 1
    assert stored["status"] == "DRAFT"


def test_conditional_create_failure_is_rejected(repository):
    repo, table, _ = repository
    proposal = build_proposal()
    table.fail_next_put = True

    with pytest.raises(
        RepairConcurrencyError,
        match="Concurrent repair update",
    ):
        repo.save(proposal)

    assert repo.count() == 0


def test_each_successful_update_uses_a_unique_s3_document(repository):
    repo, table, document_store = repository
    proposal = build_proposal()

    repo.save(proposal)
    first_document_id = table.items[proposal.repair_id]["document_id"]

    proposal.status = RepairStatus.VALIDATED
    repo.save(proposal)

    second_document_id = table.items[proposal.repair_id]["document_id"]

    assert first_document_id != second_document_id
    assert document_store.exists(first_document_id)
    assert document_store.exists(second_document_id)


def test_list_repairs_by_status(repository):
    repo, _, _ = repository

    first = build_proposal("REP-TEST-001", status=RepairStatus.DRAFT)
    second = build_proposal("REP-TEST-002", status=RepairStatus.VALIDATED)
    third = build_proposal("REP-TEST-003", status=RepairStatus.DRAFT)

    repo.save_many([first, second, third])

    results = repo.list_all(status="DRAFT")

    assert len(results) == 2
    assert all(record["status"] == "DRAFT" for record in results)


def test_list_repairs_by_incident(repository):
    repo, _, _ = repository

    first = build_proposal(
        "REP-TEST-001",
        incident_id="INC-001",
    )
    second = build_proposal(
        "REP-TEST-002",
        incident_id="INC-002",
    )

    repo.save_many([first, second])

    results = repo.list_all(incident_id="INC-002")

    assert len(results) == 1
    assert results[0]["repair_id"] == "REP-TEST-002"


def test_list_repairs_by_status_and_incident(repository):
    repo, _, _ = repository

    repo.save_many(
        [
            build_proposal("REP-TEST-001", "INC-001", RepairStatus.DRAFT),
            build_proposal("REP-TEST-002", "INC-001", RepairStatus.VALIDATED),
            build_proposal("REP-TEST-003", "INC-002", RepairStatus.DRAFT),
        ]
    )

    results = repo.list_all(
        status="DRAFT",
        incident_id="INC-001",
    )

    assert len(results) == 1
    assert results[0]["repair_id"] == "REP-TEST-001"


def test_list_repairs_rejects_invalid_status(repository):
    repo, _, _ = repository

    with pytest.raises(ValueError, match="status"):
        repo.list_all(status=" ")


def test_count_returns_number_of_repairs(repository):
    repo, _, _ = repository

    repo.save_many(
        [
            build_proposal("REP-TEST-001"),
            build_proposal("REP-TEST-002"),
            build_proposal("REP-TEST-003"),
        ]
    )

    assert repo.count() == 3


def test_list_all_supports_pagination():
    table = InMemoryDynamoDBTable(page_size=2)
    s3_client = InMemoryS3Client()

    storage_provider = S3StorageProvider(
        bucket_name="test-banking-bucket",
        region_name="ap-south-1",
        client=s3_client,
    )

    document_store = S3JsonDocumentStore(
        storage_provider=storage_provider,
        prefix="banking-recovery/repairs",
    )

    repo = DynamoDBRepairRepository(table, document_store)

    for index in range(1, 6):
        repo.save(build_proposal(f"REP-TEST-{index:03d}"))

    results = repo.list_all()

    assert len(results) == 5
    assert [item["repair_id"] for item in results] == [
        "REP-TEST-001",
        "REP-TEST-002",
        "REP-TEST-003",
        "REP-TEST-004",
        "REP-TEST-005",
    ]


def test_count_supports_pagination():
    table = InMemoryDynamoDBTable(page_size=2)
    s3_client = InMemoryS3Client()

    storage_provider = S3StorageProvider(
        bucket_name="test-banking-bucket",
        region_name="ap-south-1",
        client=s3_client,
    )

    document_store = S3JsonDocumentStore(
        storage_provider=storage_provider,
        prefix="banking-recovery/repairs",
    )

    repo = DynamoDBRepairRepository(table, document_store)

    for index in range(1, 6):
        repo.save(build_proposal(f"REP-TEST-{index:03d}"))

    assert repo.count() == 5


def test_repository_survives_new_instance(repository):
    repo, table, document_store = repository
    proposal = build_proposal()

    repo.save(proposal)

    second_repository = DynamoDBRepairRepository(
        table=table,
        document_store=document_store,
    )

    result = second_repository.get(proposal.repair_id)

    assert result is not None
    assert result["repair_id"] == proposal.repair_id


def test_empty_repair_id_is_rejected(repository):
    repo, _, _ = repository

    with pytest.raises(RepairRepositoryError, match="repair_id"):
        repo.save({"repair_id": ""})


def test_invalid_record_is_rejected(repository):
    repo, _, _ = repository

    with pytest.raises(RepairRepositoryError, match="repair_id"):
        repo.save({"title": "Missing repair ID"})


def test_invalid_metadata_is_rejected(repository):
    repo, table, _ = repository

    table.items["REP-BROKEN"] = {
        "repair_id": "REP-BROKEN",
        "version": 0,
        "incident_id": "INC-001",
        "status": "DRAFT",
        "created_at": "2026-01-01T00:00:00+00:00",
        "document_id": "repdoc-broken",
    }

    with pytest.raises(
        DynamoDBRepairRepositoryError,
        match="invalid repair version",
    ):
        repo.get("REP-BROKEN")


def test_missing_s3_document_is_reported(repository):
    repo, table, document_store = repository
    proposal = build_proposal()

    repo.save(proposal)
    document_id = table.items[proposal.repair_id]["document_id"]

    document_store.delete(document_id)

    with pytest.raises(
        DynamoDBRepairRepositoryError,
        match="Could not retrieve repair document",
    ):
        repo.get(proposal.repair_id)


def test_s3_document_write_failure_is_reported(repository, monkeypatch):
    repo, table, document_store = repository
    proposal = build_proposal()

    def fail_save(document_id, document):
        raise RuntimeError("Simulated S3 write failure")

    monkeypatch.setattr(document_store, "save", fail_save)

    with pytest.raises(
        DynamoDBRepairRepositoryError,
        match="Could not write repair document",
    ):
        repo.save(proposal)

    assert repo.count() == 0
    assert len(table.items) == 0


def test_invalid_document_store_is_rejected():
    with pytest.raises(TypeError, match="S3JsonDocumentStore"):
        DynamoDBRepairRepository(
            table=InMemoryDynamoDBTable(),
            document_store=object(),
        )


def test_invalid_table_is_rejected():
    with pytest.raises(ValueError, match="get_item"):
        DynamoDBRepairRepository(
            table=object(),
            document_store=object(),
        )


def test_new_proposal_rejects_nonzero_initial_version(repository):
    repo, _, _ = repository
    proposal = build_proposal()
    proposal.version = 5

    with pytest.raises(RepairConcurrencyError, match="does not exist"):
        repo.save(proposal)


def test_cleanup_failure_does_not_mask_repair_concurrency_error(repository, monkeypatch):
    repo, table, document_store = repository
    proposal = build_proposal(repair_id="REP-CLEANUP-FAILURE")
    repo.save(proposal)
    proposal.status = RepairStatus.VALIDATED

    def fail_delete(document_id):
        raise RuntimeError("Simulated S3 cleanup failure")

    monkeypatch.setattr(document_store, "delete", fail_delete)
    table.fail_next_update = True

    with pytest.raises(
        RepairConcurrencyError,
        match="Concurrent repair update rejected",
    ):
        repo.save(proposal)


def test_nonconditional_repair_failure_does_not_delete_s3_document(repository, monkeypatch):
    repo, table, document_store = repository
    proposal = build_proposal(repair_id="REP-AMBIGUOUS-FAILURE")
    repo.save(proposal)
    proposal.status = RepairStatus.VALIDATED

    deleted_documents = []

    def track_delete(document_id):
        deleted_documents.append(document_id)
        return True

    def fail_update(**kwargs):
        raise ClientError(
            {
                "Error": {
                    "Code": "InternalServerError",
                    "Message": "Simulated ambiguous DynamoDB failure",
                }
            },
            "UpdateItem",
        )

    monkeypatch.setattr(document_store, "delete", track_delete)
    monkeypatch.setattr(table, "update_item", fail_update)

    with pytest.raises(DynamoDBRepairRepositoryError):
        repo.save(proposal)

    assert deleted_documents == []


def test_two_repository_clients_reject_racing_repair_updates(repository, monkeypatch):
    """Reject a repair writer whose expected version became stale."""
    first_repo, table, document_store = repository
    second_repo = DynamoDBRepairRepository(table, document_store)

    proposal = build_proposal(repair_id="REP-RACE-001")
    first_repo.save(proposal)

    stale_record = second_repo.get(proposal.repair_id)
    stale_metadata = second_repo._get_metadata(proposal.repair_id)

    assert stale_record is not None
    assert stale_metadata is not None
    assert stale_record["version"] == 1

    proposal.status = RepairStatus.VALIDATED
    first_repo.save(proposal)

    assert first_repo.get(proposal.repair_id)["version"] == 2
    stored_document_count = len(document_store.storage_provider.client.objects)
    winning_document_id = table.items[proposal.repair_id]["document_id"]

    monkeypatch.setattr(
        second_repo,
        "_get_metadata",
        lambda repair_id: dict(stale_metadata),
    )

    stale_record["status"] = "REJECTED"

    with pytest.raises(
        RepairConcurrencyError,
        match="Concurrent repair update rejected",
    ):
        second_repo.save(stale_record)

    stored = first_repo.get(proposal.repair_id)

    assert stored["version"] == 2
    assert stored["status"] == "VALIDATED"
    assert len(document_store.storage_provider.client.objects) == stored_document_count
    assert document_store.exists(winning_document_id)
