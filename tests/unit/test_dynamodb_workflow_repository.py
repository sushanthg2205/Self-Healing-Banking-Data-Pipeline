"""Tests for DynamoDB and S3-backed workflow persistence."""

from io import BytesIO

import pytest
from botocore.exceptions import ClientError

from src.orchestration.dynamodb_workflow_repository import (
    DynamoDBWorkflowRepository,
    DynamoDBWorkflowRepositoryError,
)
from src.orchestration.models import WorkflowRun, WorkflowStatus
from src.orchestration.workflow_repository import (
    WorkflowConcurrencyError,
    WorkflowRepositoryError,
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
    """Small DynamoDB table fake supporting conditional workflow writes."""

    def __init__(self):
        self.items = {}
        self.fail_next_put = False
        self.fail_next_update = False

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
        return (
            {"Item": self.items[Key["workflow_id"]].copy()}
            if (Key["workflow_id"] in self.items)
            else {}
        )

    def put_item(self, Item, ConditionExpression, ExpressionAttributeNames):
        workflow_id = Item["workflow_id"]

        if self.fail_next_put:
            self.fail_next_put = False
            raise self._conditional_error("PutItem")

        if workflow_id in self.items:
            raise self._conditional_error("PutItem")

        self.items[workflow_id] = dict(Item)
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
        workflow_id = Key["workflow_id"]
        current = self.items.get(workflow_id)

        if self.fail_next_update:
            self.fail_next_update = False
            raise self._conditional_error("UpdateItem")

        if current is None or current["version"] != ExpressionAttributeValues[":expected_version"]:
            raise self._conditional_error("UpdateItem")

        updated = dict(current)

        for field, placeholder in (
            ("version", ":new_version"),
            ("batch_id", ":batch_id"),
            ("status", ":status"),
            ("created_at", ":created_at"),
            ("updated_at", ":updated_at"),
            ("document_id", ":document_id"),
        ):
            updated[field] = ExpressionAttributeValues[placeholder]

        self.items[workflow_id] = updated
        return {"Attributes": dict(updated)}

    def scan(self, Select=None, ConsistentRead=False, ExclusiveStartKey=None):
        items = list(self.items.values())

        if Select == "COUNT":
            return {"Count": len(items)}

        return {"Items": [dict(item) for item in items]}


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
        prefix="banking-recovery/workflows",
    )
    table = InMemoryDynamoDBTable()

    instance = DynamoDBWorkflowRepository(
        table=table,
        document_store=document_store,
    )

    return instance, table, document_store


def test_save_new_workflow(repository):
    repo, table, document_store = repository
    workflow = WorkflowRun(batch_id="BATCH001")

    result = repo.save(workflow)

    assert result["workflow_id"] == workflow.workflow_id
    assert result["version"] == 1
    assert workflow.version == 1
    assert repo.count() == 1
    assert len(table.items) == 1
    assert len(document_store.storage_provider.client.objects) == 1


def test_get_workflow_by_id(repository):
    repo, _, _ = repository
    workflow = WorkflowRun(batch_id="BATCH001")
    repo.save(workflow)

    result = repo.get(workflow.workflow_id)

    assert result is not None
    assert result["workflow_id"] == workflow.workflow_id
    assert result["batch_id"] == "BATCH001"
    assert result["version"] == 1


def test_get_missing_workflow_returns_none(repository):
    repo, _, _ = repository

    assert repo.get("WF-NOTFOUND") is None


def test_update_existing_workflow_increments_version(repository):
    repo, _, _ = repository
    workflow = WorkflowRun(batch_id="BATCH001")
    repo.save(workflow)

    first = repo.get(workflow.workflow_id)
    first_document_id = repo.table.items[workflow.workflow_id]["document_id"]

    workflow.transition(WorkflowStatus.RUNNING)
    workflow.current_stage = "INVESTIGATION"
    result = repo.save(workflow)

    second_document_id = repo.table.items[workflow.workflow_id]["document_id"]

    assert result["version"] == 2
    assert workflow.version == 2
    assert second_document_id != first_document_id

    stored = repo.get(workflow.workflow_id)
    assert stored["status"] == "RUNNING"
    assert stored["current_stage"] == "INVESTIGATION"
    assert stored["version"] == 2
    assert first["version"] == 1


def test_stale_workflow_update_is_rejected(repository):
    repo, _, _ = repository
    workflow = WorkflowRun(batch_id="BATCH001")
    repo.save(workflow)

    stale_record = repo.get(workflow.workflow_id)

    workflow.transition(WorkflowStatus.RUNNING)
    repo.save(workflow)

    stale_record["current_stage"] = "STALE_UPDATE"

    with pytest.raises(WorkflowConcurrencyError, match="Stale workflow update"):
        repo.save(stale_record)

    current = repo.get(workflow.workflow_id)

    assert current["current_stage"] != "STALE_UPDATE"
    assert current["version"] == 2


def test_conditional_update_failure_is_rejected(repository):
    repo, table, _ = repository
    workflow = WorkflowRun(batch_id="BATCH001")
    repo.save(workflow)

    workflow.transition(WorkflowStatus.RUNNING)
    table.fail_next_update = True

    with pytest.raises(WorkflowConcurrencyError, match="Concurrent workflow update"):
        repo.save(workflow)

    stored = repo.get(workflow.workflow_id)

    assert stored["version"] == 1
    assert stored["status"] == "PENDING"


def test_conditional_create_failure_is_rejected(repository):
    repo, table, _ = repository
    workflow = WorkflowRun(batch_id="BATCH001")
    table.fail_next_put = True

    with pytest.raises(WorkflowConcurrencyError, match="Concurrent workflow update"):
        repo.save(workflow)

    assert repo.count() == 0


def test_each_successful_update_uses_a_unique_s3_document(repository):
    repo, table, document_store = repository
    workflow = WorkflowRun(batch_id="BATCH001")
    repo.save(workflow)

    first_document_id = table.items[workflow.workflow_id]["document_id"]

    workflow.transition(WorkflowStatus.RUNNING)
    repo.save(workflow)

    second_document_id = table.items[workflow.workflow_id]["document_id"]

    assert first_document_id != second_document_id
    assert document_store.exists(first_document_id)
    assert document_store.exists(second_document_id)


def test_list_workflows_by_status(repository):
    repo, _, _ = repository
    first = WorkflowRun(batch_id="BATCH001")
    second = WorkflowRun(batch_id="BATCH002")
    second.transition(WorkflowStatus.RUNNING)

    repo.save(first)
    repo.save(second)

    results = repo.list_all(status="RUNNING")

    assert len(results) == 1
    assert results[0]["workflow_id"] == second.workflow_id


def test_list_workflows_by_batch(repository):
    repo, _, _ = repository
    first = WorkflowRun(batch_id="BATCH001")
    second = WorkflowRun(batch_id="BATCH002")

    repo.save(first)
    repo.save(second)

    results = repo.list_all(batch_id="BATCH001")

    assert len(results) == 1
    assert results[0]["workflow_id"] == first.workflow_id


def test_list_workflows_rejects_invalid_status(repository):
    repo, _, _ = repository

    with pytest.raises(ValueError, match="Unsupported workflow status"):
        repo.list_all(status="UNKNOWN")


def test_count_returns_number_of_workflows(repository):
    repo, _, _ = repository
    repo.save(WorkflowRun(batch_id="BATCH001"))
    repo.save(WorkflowRun(batch_id="BATCH002"))

    assert repo.count() == 2


def test_repository_survives_new_instance(repository):
    repo, table, document_store = repository
    workflow = WorkflowRun(batch_id="BATCH001")
    repo.save(workflow)

    second_repository = DynamoDBWorkflowRepository(
        table=table,
        document_store=document_store,
    )

    result = second_repository.get(workflow.workflow_id)

    assert result is not None
    assert result["workflow_id"] == workflow.workflow_id


def test_empty_workflow_id_is_rejected(repository):
    repo, _, _ = repository
    workflow = WorkflowRun(batch_id="BATCH001")
    record = workflow.to_dict()
    record["workflow_id"] = ""

    with pytest.raises(WorkflowRepositoryError, match="Workflow ID"):
        repo.save(record)


def test_invalid_workflow_record_is_rejected(repository):
    repo, _, _ = repository

    with pytest.raises(WorkflowRepositoryError, match="missing fields"):
        repo.save({"workflow_id": "WF-INVALID"})


def test_invalid_status_is_rejected(repository):
    repo, _, _ = repository
    workflow = WorkflowRun(batch_id="BATCH001")
    record = workflow.to_dict()
    record["status"] = "UNKNOWN"

    with pytest.raises(WorkflowRepositoryError, match="Unsupported workflow status"):
        repo.save(record)


def test_invalid_document_store_is_rejected():
    with pytest.raises(TypeError, match="S3JsonDocumentStore"):
        DynamoDBWorkflowRepository(
            table=InMemoryDynamoDBTable(),
            document_store=object(),
        )


def test_invalid_table_is_rejected():
    with pytest.raises(ValueError, match="get_item"):
        DynamoDBWorkflowRepository(
            table=object(),
            document_store=object(),
        )


def test_missing_s3_document_is_reported(repository):
    repo, table, document_store = repository
    workflow = WorkflowRun(batch_id="BATCH001")
    repo.save(workflow)

    document_id = table.items[workflow.workflow_id]["document_id"]
    document_store.delete(document_id)

    with pytest.raises(
        DynamoDBWorkflowRepositoryError,
        match="Could not retrieve workflow document",
    ):
        repo.get(workflow.workflow_id)


def test_cleanup_failure_does_not_mask_workflow_concurrency_error(repository, monkeypatch):
    repo, table, document_store = repository
    workflow = WorkflowRun(batch_id="BATCH-CLEANUP-FAILURE")
    repo.save(workflow)
    workflow.transition(WorkflowStatus.RUNNING)

    def fail_delete(document_id):
        raise RuntimeError("Simulated S3 cleanup failure")

    monkeypatch.setattr(document_store, "delete", fail_delete)
    table.fail_next_update = True

    with pytest.raises(
        WorkflowConcurrencyError,
        match="Concurrent workflow update rejected",
    ):
        repo.save(workflow)


def test_nonconditional_workflow_failure_does_not_delete_s3_document(repository, monkeypatch):
    repo, table, document_store = repository
    workflow = WorkflowRun(batch_id="BATCH-AMBIGUOUS-FAILURE")
    repo.save(workflow)
    workflow.transition(WorkflowStatus.RUNNING)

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

    with pytest.raises(DynamoDBWorkflowRepositoryError):
        repo.save(workflow)

    assert deleted_documents == []


def test_two_repository_clients_reject_racing_workflow_updates(repository, monkeypatch):
    """Reject a writer whose version became stale after its initial read."""
    first_repo, table, document_store = repository
    second_repo = DynamoDBWorkflowRepository(table, document_store)

    workflow = WorkflowRun(batch_id="BATCH-RACE")
    first_repo.save(workflow)

    stale_record = second_repo.get(workflow.workflow_id)
    stale_metadata = second_repo._get_metadata(workflow.workflow_id)

    assert stale_record is not None
    assert stale_metadata is not None
    assert stale_record["version"] == 1

    workflow.transition(WorkflowStatus.RUNNING)
    first_repo.save(workflow)

    assert first_repo.get(workflow.workflow_id)["version"] == 2
    stored_document_count = len(document_store.storage_provider.client.objects)
    winning_document_id = table.items[workflow.workflow_id]["document_id"]

    monkeypatch.setattr(
        second_repo,
        "_get_metadata",
        lambda workflow_id: dict(stale_metadata),
    )

    stale_record["current_stage"] = "STALE_RACING_UPDATE"

    with pytest.raises(
        WorkflowConcurrencyError,
        match="Concurrent workflow update rejected",
    ):
        second_repo.save(stale_record)

    stored = first_repo.get(workflow.workflow_id)

    assert stored["version"] == 2
    assert stored["status"] == "RUNNING"
    assert stored["current_stage"] != "STALE_RACING_UPDATE"
    assert len(document_store.storage_provider.client.objects) == stored_document_count
    assert document_store.exists(winning_document_id)
