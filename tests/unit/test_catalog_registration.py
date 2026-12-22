import json

import pandas as pd
import pytest

from config.lakehouse_config import BANKING_DATASETS
from config.settings import Settings
from src.lakehouse.catalog_registration import (
    GOLD_TABLES,
    _arrow_type_to_glue,
    _aws_layer_roots,
    _s3_table_location,
    register_lakehouse_catalog,
)
from src.storage.catalog import LocalCatalogProvider
from src.storage.providers import LocalStorageProvider

BATCH_ID = "batch_test_20261221"


@pytest.fixture
def catalog_environment(tmp_path):
    storage = LocalStorageProvider()
    catalog = LocalCatalogProvider(tmp_path / "catalog.json")

    roots = {layer: tmp_path / layer for layer in ("bronze", "silver", "gold")}

    datasets = {
        "bronze": list(BANKING_DATASETS),
        "silver": list(BANKING_DATASETS),
        "gold": GOLD_TABLES,
    }

    for layer, names in datasets.items():
        for name in names:
            directory = roots[layer] / name / f"batch_id={BATCH_ID}"
            directory.mkdir(parents=True)

            dataframe = pd.DataFrame(
                {
                    "record_id": [1, 2],
                    "amount": [10.5, 20.5],
                }
            )

            storage.write_parquet(dataframe, directory / f"{name}.parquet")
            storage.write_json(
                {"batch_id": BATCH_ID},
                directory / "manifest.json",
            )

    return storage, catalog, roots


class FakeS3StorageProvider:
    """In-memory storage provider that simulates bucket-relative S3 keys."""

    def __init__(self):
        self.parquet_files = {}
        self.json_files = {}

    def add_dataset(self, layer, source_name, batch_id):
        directory = f"banking-lakehouse/{layer}/banking/{source_name}/batch_id={batch_id}"

        parquet_path = f"{directory}/{source_name}.parquet"
        manifest_path = f"{directory}/manifest.json"

        self.parquet_files[parquet_path] = pd.DataFrame(
            {
                "record_id": [1, 2],
                "amount": [10.5, 20.5],
            }
        )

        self.json_files[manifest_path] = {"batch_id": batch_id}

    def exists(self, path):
        key = str(path).replace("\\", "/")
        return key in self.parquet_files or key in self.json_files

    def read_json(self, path):
        key = str(path).replace("\\", "/")
        if key not in self.json_files:
            raise FileNotFoundError(key)
        return self.json_files[key]

    def read_parquet(self, path):
        key = str(path).replace("\\", "/")
        if key not in self.parquet_files:
            raise FileNotFoundError(key)
        return self.parquet_files[key].copy()

    def write_parquet(self, dataframe, path, compression="zstd"):
        raise NotImplementedError

    def write_json(self, data, path):
        raise NotImplementedError

    def list_directories(self, prefix):
        raise NotImplementedError


class FakeGlueCatalogProvider:
    """Capture Glue registration requests without making AWS API calls."""

    def __init__(self):
        self.tables = {}

    def register_table(
        self,
        table_name,
        location,
        columns,
        database_name,
        partition_keys=None,
        partition_values=None,
        description=None,
    ):
        table = {
            "Name": table_name,
            "DatabaseName": database_name,
            "Location": location,
            "Columns": columns,
            "PartitionKeys": partition_keys or [],
            "PartitionValues": partition_values,
            "Description": description,
        }

        self.tables[(database_name, table_name)] = table
        return table

    def get_table(self, table_name, database_name):
        return self.tables.get((database_name, table_name))

    def list_tables(self, database_name):
        return sorted(name for database, name in self.tables if database == database_name)


def make_aws_settings():
    return Settings(
        app_env="aws",
        project_name="test",
        aws_region="ap-south-1",
        aws_profile=None,
        s3_bucket_name="test-banking-bucket",
        glue_database_name="banking_lakehouse",
        bedrock_model_id=None,
        bedrock_region="ap-south-1",
        log_level="INFO",
        s3_lakehouse_prefix="banking-lakehouse",
    )


def create_fake_aws_environment():
    storage = FakeS3StorageProvider()
    catalog = FakeGlueCatalogProvider()

    roots = {
        "bronze": "banking-lakehouse/bronze/banking",
        "silver": "banking-lakehouse/silver/banking",
        "gold": "banking-lakehouse/gold/banking",
    }

    datasets = {
        "bronze": list(BANKING_DATASETS),
        "silver": list(BANKING_DATASETS),
        "gold": GOLD_TABLES,
    }

    for layer, names in datasets.items():
        for name in names:
            storage.add_dataset(layer, name, BATCH_ID)

    return storage, catalog, roots


def test_registers_all_18_tables(catalog_environment):
    storage, catalog, roots = catalog_environment

    report = register_lakehouse_catalog(
        batch_id=BATCH_ID,
        storage_provider=storage,
        catalog_provider=catalog,
        layer_roots=roots,
        database_name="test_banking",
    )

    assert report["status"] == "SUCCESS"
    assert report["expected_tables"] == 18
    assert report["registered_tables"] == 18
    assert report["failed_tables"] == 0
    assert len(catalog.list_tables("test_banking")) == 18


def test_registers_batch_partition(catalog_environment):
    storage, catalog, roots = catalog_environment

    register_lakehouse_catalog(
        batch_id=BATCH_ID,
        storage_provider=storage,
        catalog_provider=catalog,
        layer_roots=roots,
        database_name="test_banking",
    )

    table = catalog.get_table("bronze_branches", "test_banking")

    assert table is not None
    assert table["partition_keys"] == [{"Name": "batch_id", "Type": "string"}]
    assert table["partitions"][0]["values"] == [BATCH_ID]


def test_registration_is_idempotent(catalog_environment):
    storage, catalog, roots = catalog_environment

    for _ in range(2):
        report = register_lakehouse_catalog(
            batch_id=BATCH_ID,
            storage_provider=storage,
            catalog_provider=catalog,
            layer_roots=roots,
            database_name="test_banking",
        )

        assert report["status"] == "SUCCESS"

    assert len(catalog.list_tables("test_banking")) == 18

    table = catalog.get_table("silver_customers", "test_banking")
    assert len(table["partitions"]) == 1


def test_manifest_batch_mismatch_is_reported(catalog_environment):
    storage, catalog, roots = catalog_environment

    manifest_path = roots["bronze"] / "branches" / f"batch_id={BATCH_ID}" / "manifest.json"

    manifest_path.write_text(
        json.dumps({"batch_id": "another_batch"}),
        encoding="utf-8",
    )

    report = register_lakehouse_catalog(
        batch_id=BATCH_ID,
        storage_provider=storage,
        catalog_provider=catalog,
        layer_roots=roots,
        database_name="test_banking",
    )

    assert report["status"] == "FAILED"
    assert report["registered_tables"] == 17
    assert report["failed_tables"] == 1
    assert report["failures"][0]["table_name"] == "bronze_branches"


def test_missing_parquet_file_is_reported(catalog_environment):
    storage, catalog, roots = catalog_environment

    parquet_path = roots["gold"] / "banking_kpis" / f"batch_id={BATCH_ID}" / "banking_kpis.parquet"
    parquet_path.unlink()

    report = register_lakehouse_catalog(
        batch_id=BATCH_ID,
        storage_provider=storage,
        catalog_provider=catalog,
        layer_roots=roots,
        database_name="test_banking",
    )

    assert report["status"] == "FAILED"
    assert report["registered_tables"] == 17
    assert report["failed_tables"] == 1


def test_aws_registers_all_18_tables_without_real_aws_calls():
    storage, catalog, roots = create_fake_aws_environment()

    report = register_lakehouse_catalog(
        batch_id=BATCH_ID,
        storage_provider=storage,
        catalog_provider=catalog,
        layer_roots=roots,
        settings=make_aws_settings(),
    )

    assert report["status"] == "SUCCESS"
    assert report["expected_tables"] == 18
    assert report["registered_tables"] == 18
    assert report["failed_tables"] == 0
    assert len(catalog.list_tables("banking_lakehouse")) == 18


def test_aws_registration_uses_s3_table_locations():
    storage, catalog, roots = create_fake_aws_environment()

    report = register_lakehouse_catalog(
        batch_id=BATCH_ID,
        storage_provider=storage,
        catalog_provider=catalog,
        layer_roots=roots,
        settings=make_aws_settings(),
    )

    assert report["status"] == "SUCCESS"

    table = catalog.get_table("bronze_branches", "banking_lakehouse")

    assert table is not None
    assert table["Location"] == (
        "s3://test-banking-bucket/banking-lakehouse/bronze/banking/branches/"
    )
    assert table["PartitionKeys"] == [{"Name": "batch_id", "Type": "string"}]
    assert table["PartitionValues"] == [BATCH_ID]


def test_aws_registration_is_idempotent():
    storage, catalog, roots = create_fake_aws_environment()

    for _ in range(2):
        report = register_lakehouse_catalog(
            batch_id=BATCH_ID,
            storage_provider=storage,
            catalog_provider=catalog,
            layer_roots=roots,
            settings=make_aws_settings(),
        )
        assert report["status"] == "SUCCESS"

    assert len(catalog.list_tables("banking_lakehouse")) == 18


def test_aws_registration_reports_manifest_mismatch():
    storage, catalog, roots = create_fake_aws_environment()

    manifest_path = f"{roots['bronze']}/branches/batch_id={BATCH_ID}/manifest.json"
    storage.json_files[manifest_path] = {"batch_id": "wrong_batch"}

    report = register_lakehouse_catalog(
        batch_id=BATCH_ID,
        storage_provider=storage,
        catalog_provider=catalog,
        layer_roots=roots,
        settings=make_aws_settings(),
    )

    assert report["status"] == "FAILED"
    assert report["registered_tables"] == 17
    assert report["failed_tables"] == 1


def test_aws_layer_roots_use_configured_prefix():
    roots = _aws_layer_roots(make_aws_settings())

    assert roots == {
        "bronze": "banking-lakehouse/bronze/banking",
        "silver": "banking-lakehouse/silver/banking",
        "gold": "banking-lakehouse/gold/banking",
    }


def test_aws_layer_roots_require_bucket():
    settings = make_aws_settings()
    settings = Settings(
        app_env=settings.app_env,
        project_name=settings.project_name,
        aws_region=settings.aws_region,
        aws_profile=settings.aws_profile,
        s3_bucket_name=None,
        glue_database_name=settings.glue_database_name,
        bedrock_model_id=settings.bedrock_model_id,
        bedrock_region=settings.bedrock_region,
        log_level=settings.log_level,
    )

    with pytest.raises(ValueError, match="S3_BUCKET_NAME"):
        _aws_layer_roots(settings)


def test_s3_table_location_format():
    assert _s3_table_location(
        "example-bucket",
        "banking-lakehouse/bronze/banking/branches",
    ) == ("s3://example-bucket/banking-lakehouse/bronze/banking/branches/")


def test_s3_table_location_rejects_traversal():
    with pytest.raises(ValueError, match="traversal"):
        _s3_table_location("example-bucket", "banking-lakehouse/../outside")


def test_arrow_type_mapping():
    import pyarrow as pa

    assert _arrow_type_to_glue(pa.string()) == "string"
    assert _arrow_type_to_glue(pa.int64()) == "bigint"
    assert _arrow_type_to_glue(pa.float64()) == "double"
    assert _arrow_type_to_glue(pa.bool_()) == "boolean"
    assert _arrow_type_to_glue(pa.date32()) == "date"
    assert _arrow_type_to_glue(pa.timestamp("us")) == "timestamp"


@pytest.mark.parametrize(
    "invalid_bucket",
    [
        "",
        " ",
        "s3://example-bucket",
        "example-bucket/path",
        "example bucket",
    ],
)
def test_s3_table_location_rejects_invalid_bucket_names(invalid_bucket):
    with pytest.raises(ValueError):
        _s3_table_location(
            invalid_bucket,
            "banking-lakehouse/bronze/banking/branches",
        )


@pytest.mark.parametrize(
    "invalid_path",
    [
        "",
        " ",
        "s3://example-bucket/banking",
        "../outside",
        "banking-lakehouse/../outside",
        r"banking-lakehouse\..\outside",
    ],
)
def test_s3_table_location_rejects_invalid_paths(invalid_path):
    with pytest.raises(ValueError):
        _s3_table_location("example-bucket", invalid_path)


@pytest.mark.parametrize(
    "invalid_prefix",
    [
        "../outside",
        "banking-lakehouse/../outside",
        r"banking-lakehouse\..\outside",
        "s3://example-bucket/banking",
    ],
)
def test_aws_layer_roots_rejects_invalid_prefixes(invalid_prefix):
    settings = make_aws_settings()
    settings = Settings(
        app_env=settings.app_env,
        project_name=settings.project_name,
        aws_region=settings.aws_region,
        aws_profile=settings.aws_profile,
        s3_bucket_name=settings.s3_bucket_name,
        glue_database_name=settings.glue_database_name,
        bedrock_model_id=settings.bedrock_model_id,
        bedrock_region=settings.bedrock_region,
        log_level=settings.log_level,
        s3_lakehouse_prefix=invalid_prefix,
    )

    with pytest.raises(ValueError):
        _aws_layer_roots(settings)
