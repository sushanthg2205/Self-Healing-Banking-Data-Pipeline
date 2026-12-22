"""End-to-end AWS catalog registration using mocked S3 and Glue clients."""

from io import BytesIO

import pandas as pd
from botocore.exceptions import ClientError

from config.lakehouse_config import BANKING_DATASETS
from config.settings import Settings
from src.lakehouse.catalog_registration import GOLD_TABLES, register_lakehouse_catalog
from src.storage.catalog import GlueCatalogProvider
from src.storage.providers import S3StorageProvider

BATCH_ID = "batch_integration_20261221"
BUCKET_NAME = "test-banking-bucket"


class FakeS3Client:
    """In-memory implementation of the S3 operations used by S3StorageProvider."""

    def __init__(self):
        self.objects = {}
        self.put_count = 0
        self.get_count = 0
        self.head_count = 0

    def put_object(self, Bucket, Key, Body, **kwargs):
        self.objects[(Bucket, Key)] = bytes(Body)
        self.put_count += 1
        return {}

    def get_object(self, Bucket, Key):
        self.get_count += 1
        object_key = (Bucket, Key)

        if object_key not in self.objects:
            raise ClientError(
                {"Error": {"Code": "NoSuchKey", "Message": "Object not found"}},
                "GetObject",
            )

        return {"Body": BytesIO(self.objects[object_key])}

    def head_object(self, Bucket, Key):
        self.head_count += 1
        object_key = (Bucket, Key)

        if object_key not in self.objects:
            raise ClientError(
                {"Error": {"Code": "404", "Message": "Not Found"}},
                "HeadObject",
            )

        return {}


class FakeGlueClient:
    """In-memory implementation of the Glue operations used by GlueCatalogProvider."""

    class exceptions:
        class EntityNotFoundException(Exception):
            pass

        class AlreadyExistsException(Exception):
            pass

    def __init__(self):
        self.databases = set()
        self.tables = {}
        self.partitions = {}
        self.create_table_count = 0
        self.update_table_count = 0
        self.create_partition_count = 0
        self.update_partition_count = 0

    def get_database(self, Name):
        if Name not in self.databases:
            raise self.exceptions.EntityNotFoundException(Name)

        return {"Database": {"Name": Name}}

    def create_database(self, DatabaseInput):
        self.databases.add(DatabaseInput["Name"])
        return {}

    def get_table(self, DatabaseName, Name):
        key = (DatabaseName, Name)

        if key not in self.tables:
            raise self.exceptions.EntityNotFoundException(Name)

        return {"Table": self.tables[key]}

    def create_table(self, DatabaseName, TableInput):
        key = (DatabaseName, TableInput["Name"])
        self.tables[key] = TableInput
        self.create_table_count += 1
        return {}

    def update_table(self, DatabaseName, TableInput):
        key = (DatabaseName, TableInput["Name"])
        self.tables[key] = TableInput
        self.update_table_count += 1
        return {}

    def create_partition(self, DatabaseName, TableName, PartitionInput):
        key = (DatabaseName, TableName, tuple(PartitionInput["Values"]))

        if key in self.partitions:
            raise self.exceptions.AlreadyExistsException(key)

        self.partitions[key] = PartitionInput
        self.create_partition_count += 1
        return {}

    def update_partition(
        self,
        DatabaseName,
        TableName,
        PartitionValueList,
        PartitionInput,
    ):
        key = (DatabaseName, TableName, tuple(PartitionValueList))
        self.partitions[key] = PartitionInput
        self.update_partition_count += 1
        return {}

    def get_tables(self, DatabaseName, MaxResults, **kwargs):
        names = sorted(name for database, name in self.tables if database == DatabaseName)

        return {"TableList": [{"Name": name} for name in names]}


def make_settings():
    return Settings(
        app_env="aws",
        project_name="test",
        aws_region="ap-south-1",
        aws_profile=None,
        s3_bucket_name=BUCKET_NAME,
        glue_database_name="banking_lakehouse",
        bedrock_model_id=None,
        bedrock_region="ap-south-1",
        log_level="INFO",
        s3_lakehouse_prefix="banking-lakehouse",
    )


def create_integration_environment():
    """Create actual providers backed by in-memory AWS client implementations."""
    settings = make_settings()

    s3_client = FakeS3Client()
    glue_client = FakeGlueClient()

    storage = S3StorageProvider(
        bucket_name=BUCKET_NAME,
        region_name=settings.aws_region,
        client=s3_client,
    )

    catalog = GlueCatalogProvider(
        region_name=settings.aws_region,
        client=glue_client,
    )

    datasets = {
        "bronze": list(BANKING_DATASETS),
        "silver": list(BANKING_DATASETS),
        "gold": GOLD_TABLES,
    }

    for layer, source_names in datasets.items():
        for source_name in source_names:
            directory = f"banking-lakehouse/{layer}/banking/{source_name}/batch_id={BATCH_ID}"

            dataframe = pd.DataFrame(
                {
                    "record_id": [1, 2, 3],
                    "amount": [100.50, 250.75, 500.25],
                    "status": ["SUCCESS", "SUCCESS", "PENDING"],
                }
            )

            storage.write_parquet(
                dataframe,
                f"{directory}/{source_name}.parquet",
            )

            storage.write_json(
                {
                    "batch_id": BATCH_ID,
                    "dataset": source_name,
                    "layer": layer,
                    "row_count": len(dataframe),
                },
                f"{directory}/manifest.json",
            )

    return settings, storage, catalog, s3_client, glue_client


def test_end_to_end_s3_to_glue_catalog_registration():
    (
        settings,
        storage,
        catalog,
        s3_client,
        glue_client,
    ) = create_integration_environment()

    # Confirm that the actual S3 provider can read the uploaded Parquet data.
    sample = storage.read_parquet(
        f"banking-lakehouse/bronze/banking/branches/batch_id={BATCH_ID}/branches.parquet"
    )

    assert len(sample) == 3
    assert list(sample.columns) == ["record_id", "amount", "status"]

    # Confirm that the actual S3 provider can read the uploaded manifest.
    manifest = storage.read_json(
        f"banking-lakehouse/bronze/banking/branches/batch_id={BATCH_ID}/manifest.json"
    )

    assert manifest["batch_id"] == BATCH_ID
    assert manifest["dataset"] == "branches"

    # First registration: create all tables and partitions.
    first_report = register_lakehouse_catalog(
        batch_id=BATCH_ID,
        storage_provider=storage,
        catalog_provider=catalog,
        settings=settings,
    )

    assert first_report["status"] == "SUCCESS"
    assert first_report["expected_tables"] == 18
    assert first_report["registered_tables"] == 18
    assert first_report["failed_tables"] == 0

    assert len(catalog.list_tables("banking_lakehouse")) == 18
    assert len(glue_client.tables) == 18
    assert len(glue_client.partitions) == 18

    assert glue_client.create_table_count == 18
    assert glue_client.create_partition_count == 18

    # Verify a registered table and its Glue partition.
    table = catalog.get_table(
        "bronze_branches",
        "banking_lakehouse",
    )

    assert table is not None
    assert table["TableType"] == "EXTERNAL_TABLE"
    assert table["StorageDescriptor"]["Location"] == (
        "s3://test-banking-bucket/banking-lakehouse/bronze/banking/branches/"
    )
    assert table["PartitionKeys"] == [{"Name": "batch_id", "Type": "string"}]

    partition_key = (
        "banking_lakehouse",
        "bronze_branches",
        (BATCH_ID,),
    )

    partition = glue_client.partitions[partition_key]

    assert partition["Values"] == [BATCH_ID]
    assert partition["StorageDescriptor"]["Location"] == (
        f"s3://test-banking-bucket/banking-lakehouse/bronze/banking/branches/batch_id={BATCH_ID}/"
    )

    # Second registration: existing tables and partitions must be updated,
    # not duplicated.
    second_report = register_lakehouse_catalog(
        batch_id=BATCH_ID,
        storage_provider=storage,
        catalog_provider=catalog,
        settings=settings,
    )

    assert second_report["status"] == "SUCCESS"
    assert second_report["registered_tables"] == 18
    assert second_report["failed_tables"] == 0

    assert len(glue_client.tables) == 18
    assert len(glue_client.partitions) == 18

    assert glue_client.create_table_count == 18
    assert glue_client.update_table_count == 18
    assert glue_client.create_partition_count == 18
    assert glue_client.update_partition_count == 18

    # Confirm that the registration used the actual mocked S3 client.
    assert s3_client.put_count == 36
    assert s3_client.get_count >= 36
    assert s3_client.head_count >= 36

    assert "banking_lakehouse" in glue_client.databases
