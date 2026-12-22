"""Tests for local and AWS Glue catalog providers."""

from types import SimpleNamespace

import pytest

from src.storage.catalog import (
    GlueCatalogProvider,
    LocalCatalogProvider,
    create_catalog_provider,
)

COLUMNS = [
    {"Name": "account_id", "Type": "string"},
    {"Name": "balance", "Type": "double"},
]
PARTITION_KEYS = [{"Name": "batch_id", "Type": "string"}]


class FakeGlueClient:
    """In-memory fake for the AWS Glue API."""

    class exceptions:
        class EntityNotFoundException(Exception):
            pass

        class AlreadyExistsException(Exception):
            pass

    def __init__(self):
        self.databases = set()
        self.tables = {}
        self.partitions = {}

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
        return {}

    def update_table(self, DatabaseName, TableInput):
        key = (DatabaseName, TableInput["Name"])
        self.tables[key] = TableInput
        return {}

    def create_partition(self, DatabaseName, TableName, PartitionInput):
        key = (DatabaseName, TableName, tuple(PartitionInput["Values"]))
        if key in self.partitions:
            raise self.exceptions.AlreadyExistsException(key)
        self.partitions[key] = PartitionInput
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
        return {}

    def get_tables(self, DatabaseName, MaxResults, **kwargs):
        names = sorted(name for database, name in self.tables if database == DatabaseName)
        return {"TableList": [{"Name": name} for name in names]}


def test_local_catalog_registers_and_reads_table(tmp_path):
    catalog = LocalCatalogProvider(tmp_path / "catalog.json")

    result = catalog.register_table(
        table_name="accounts",
        location="data/bronze/banking/accounts",
        columns=COLUMNS,
        database_name="banking_lakehouse",
    )

    assert result["table_name"] == "accounts"
    assert result["database_name"] == "banking_lakehouse"
    assert result["catalog_type"] == "local_json"
    assert catalog.get_table("accounts", "banking_lakehouse") == result
    assert catalog.list_tables("banking_lakehouse") == ["accounts"]


def test_local_catalog_persists_across_instances(tmp_path):
    path = tmp_path / "catalog.json"
    first = LocalCatalogProvider(path)

    first.register_table(
        "accounts",
        "data/bronze/accounts",
        COLUMNS,
        "banking_lakehouse",
    )

    second = LocalCatalogProvider(path)

    assert second.get_table("accounts", "banking_lakehouse") is not None


def test_local_catalog_registers_batch_partition(tmp_path):
    catalog = LocalCatalogProvider(tmp_path / "catalog.json")

    result = catalog.register_table(
        table_name="accounts",
        location="data/bronze/banking/accounts",
        columns=COLUMNS,
        database_name="banking_lakehouse",
        partition_keys=PARTITION_KEYS,
        partition_values=["batch_001"],
    )

    assert result["partitions"] == [
        {
            "values": ["batch_001"],
            "location": ("data/bronze/banking/accounts/batch_id=batch_001/"),
        }
    ]


def test_local_catalog_updates_existing_partition_without_duplicate(tmp_path):
    catalog = LocalCatalogProvider(tmp_path / "catalog.json")

    for _ in range(2):
        result = catalog.register_table(
            "accounts",
            "data/bronze/banking/accounts",
            COLUMNS,
            "banking_lakehouse",
            PARTITION_KEYS,
            ["batch_001"],
        )

    assert len(result["partitions"]) == 1


def test_local_catalog_returns_empty_for_missing_database_or_table(tmp_path):
    catalog = LocalCatalogProvider(tmp_path / "catalog.json")

    assert catalog.get_table("missing", "banking_lakehouse") is None
    assert catalog.list_tables("banking_lakehouse") == []


def test_local_catalog_rejects_duplicate_columns(tmp_path):
    catalog = LocalCatalogProvider(tmp_path / "catalog.json")

    with pytest.raises(ValueError, match="Duplicate column"):
        catalog.register_table(
            "accounts",
            "data/accounts",
            [
                {"Name": "account_id", "Type": "string"},
                {"Name": "ACCOUNT_ID", "Type": "string"},
            ],
            "banking_lakehouse",
        )


def test_local_catalog_rejects_invalid_table_name(tmp_path):
    catalog = LocalCatalogProvider(tmp_path / "catalog.json")

    with pytest.raises(ValueError, match="Invalid table name"):
        catalog.register_table(
            "invalid-table",
            "data/accounts",
            COLUMNS,
            "banking_lakehouse",
        )


def test_local_catalog_rejects_partition_value_with_path_separator(tmp_path):
    catalog = LocalCatalogProvider(tmp_path / "catalog.json")

    with pytest.raises(ValueError, match="Invalid partition value"):
        catalog.register_table(
            "accounts",
            "data/accounts",
            COLUMNS,
            "banking_lakehouse",
            PARTITION_KEYS,
            ["../outside"],
        )


def test_glue_catalog_rejects_local_windows_path():
    catalog = GlueCatalogProvider(client=FakeGlueClient())

    with pytest.raises(ValueError, match="s3://"):
        catalog.register_table(
            "accounts",
            r"C:\data\bronze\accounts",
            COLUMNS,
            "banking_lakehouse",
        )


def test_glue_catalog_rejects_invalid_s3_uri():
    catalog = GlueCatalogProvider(client=FakeGlueClient())

    with pytest.raises(ValueError, match="s3://"):
        catalog.register_table(
            "accounts",
            "https://example.com/accounts",
            COLUMNS,
            "banking_lakehouse",
        )


def test_glue_catalog_creates_database_table_and_partition():
    client = FakeGlueClient()
    catalog = GlueCatalogProvider(client=client)

    result = catalog.register_table(
        table_name="accounts",
        location="s3://banking-lakehouse/bronze/banking/accounts/",
        columns=COLUMNS,
        database_name="banking_lakehouse",
        partition_keys=PARTITION_KEYS,
        partition_values=["batch_001"],
        description="Validated banking accounts",
    )

    assert "banking_lakehouse" in client.databases
    assert result["Name"] == "accounts"
    assert result["StorageDescriptor"]["Location"] == (
        "s3://banking-lakehouse/bronze/banking/accounts/"
    )
    assert result["PartitionKeys"] == PARTITION_KEYS

    partition = client.partitions[("banking_lakehouse", "accounts", ("batch_001",))]
    assert partition["StorageDescriptor"]["Location"] == (
        "s3://banking-lakehouse/bronze/banking/accounts/batch_id=batch_001/"
    )


def test_glue_catalog_updates_existing_table():
    client = FakeGlueClient()
    catalog = GlueCatalogProvider(client=client)

    catalog.register_table(
        "accounts",
        "s3://banking-lakehouse/bronze/accounts/",
        COLUMNS,
        "banking_lakehouse",
    )
    updated_columns = COLUMNS + [{"Name": "status", "Type": "string"}]

    result = catalog.register_table(
        "accounts",
        "s3://banking-lakehouse/bronze/accounts/",
        updated_columns,
        "banking_lakehouse",
    )

    assert len(result["StorageDescriptor"]["Columns"]) == 3


def test_glue_catalog_updates_existing_partition():
    client = FakeGlueClient()
    catalog = GlueCatalogProvider(client=client)

    for location in (
        "s3://banking-lakehouse/bronze/accounts/",
        "s3://banking-lakehouse/bronze/accounts/",
    ):
        catalog.register_table(
            "accounts",
            location,
            COLUMNS,
            "banking_lakehouse",
            PARTITION_KEYS,
            ["batch_001"],
        )

    assert len(client.partitions) == 1


def test_glue_catalog_lists_tables():
    client = FakeGlueClient()
    catalog = GlueCatalogProvider(client=client)

    for name in ("accounts", "customers"):
        catalog.register_table(
            name,
            f"s3://banking-lakehouse/bronze/{name}/",
            COLUMNS,
            "banking_lakehouse",
        )

    assert catalog.list_tables("banking_lakehouse") == [
        "accounts",
        "customers",
    ]


def test_catalog_factory_returns_local_provider(tmp_path):
    settings = SimpleNamespace(
        app_env="local",
        aws_region="ap-south-1",
        aws_profile=None,
    )

    provider = create_catalog_provider(
        settings=settings,
        catalog_path=tmp_path / "catalog.json",
    )

    assert isinstance(provider, LocalCatalogProvider)


def test_catalog_factory_returns_glue_provider_with_injected_client():
    settings = SimpleNamespace(
        app_env="aws",
        aws_region="ap-south-1",
        aws_profile=None,
    )
    client = FakeGlueClient()

    provider = create_catalog_provider(
        settings=settings,
        glue_client=client,
    )

    assert isinstance(provider, GlueCatalogProvider)
    assert provider.client is client


def test_catalog_factory_rejects_unknown_environment():
    settings = SimpleNamespace(
        app_env="unsupported",
        aws_region="ap-south-1",
        aws_profile=None,
    )

    with pytest.raises(ValueError, match="Unsupported application environment"):
        create_catalog_provider(settings=settings)
