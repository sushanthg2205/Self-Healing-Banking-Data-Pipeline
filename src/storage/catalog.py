"""Local and AWS Glue Data Catalog providers."""

import json
import re
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlparse

import boto3


class CatalogProvider(Protocol):
    """Common interface for metadata catalog backends."""

    def register_table(
        self,
        table_name: str,
        location: str,
        columns: list[dict[str, str]],
        database_name: str,
        partition_keys: list[dict[str, str]] | None = None,
        partition_values: list[str] | None = None,
        description: str | None = None,
    ) -> dict[str, Any]: ...

    def get_table(self, table_name: str, database_name: str) -> dict[str, Any] | None: ...

    def list_tables(self, database_name: str) -> list[str]: ...


def _validate_identifier(value: str, label: str) -> str:
    """Validate a database or table identifier."""
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value):
        raise ValueError(f"Invalid {label}: {value!r}")

    return value.lower()


def _validate_columns(columns: list[dict[str, str]]) -> list[dict[str, str]]:
    """Validate and normalize Glue-compatible column definitions."""
    if not isinstance(columns, list) or not columns:
        raise ValueError("At least one column definition is required.")

    normalized = []
    seen_names = set()

    for column in columns:
        if not isinstance(column, dict):
            raise TypeError("Each column definition must be a dictionary.")

        name = column.get("Name")
        data_type = column.get("Type")

        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            raise ValueError(f"Invalid column name: {name!r}")

        if not isinstance(data_type, str) or not data_type.strip():
            raise ValueError(f"Invalid data type for column {name!r}.")

        normalized_name = name.lower()

        if normalized_name in seen_names:
            raise ValueError(f"Duplicate column name: {name}")

        seen_names.add(normalized_name)
        normalized.append({"Name": normalized_name, "Type": data_type.strip().lower()})

    return normalized


def _validate_partition_keys(
    partition_keys: list[dict[str, str]] | None,
) -> list[dict[str, str]]:
    """Validate partition key definitions."""
    if partition_keys is None:
        return []

    return _validate_columns(partition_keys)


def _partition_location(
    location: str, partition_keys: list[dict[str, str]], values: list[str]
) -> str:
    """Build a partition location using Hive-style partition directories."""
    if len(partition_keys) != len(values):
        raise ValueError("Partition values must match the number of partition keys.")

    segments = []

    for key, value in zip(partition_keys, values, strict=True):
        if not isinstance(value, str) or not value or "/" in value or "\\" in value:
            raise ValueError(f"Invalid partition value: {value!r}")

        segments.append(f"{key['Name']}={value}")

    return f"{location.rstrip('/')}/{'/'.join(segments)}/"


class LocalCatalogProvider:
    """Persist table metadata in a local JSON file for development."""

    def __init__(self, catalog_path: str | Path = "data/catalog/catalog.json") -> None:
        self.catalog_path = Path(catalog_path)

    def _load(self) -> dict[str, Any]:
        if not self.catalog_path.is_file():
            return {"databases": {}}

        with self.catalog_path.open("r", encoding="utf-8") as file:
            data = json.load(file)

        if not isinstance(data, dict) or not isinstance(data.get("databases"), dict):
            raise ValueError("Local catalog file has an invalid structure.")

        return data

    def _save(self, data: dict[str, Any]) -> None:
        self.catalog_path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = self.catalog_path.with_suffix(".tmp")

        with temporary_path.open("w", encoding="utf-8") as file:
            json.dump(data, file, indent=4, allow_nan=False)

        temporary_path.replace(self.catalog_path)

    def register_table(
        self,
        table_name: str,
        location: str,
        columns: list[dict[str, str]],
        database_name: str,
        partition_keys: list[dict[str, str]] | None = None,
        partition_values: list[str] | None = None,
        description: str | None = None,
    ) -> dict[str, Any]:
        database_name = _validate_identifier(database_name, "database name")
        table_name = _validate_identifier(table_name, "table name")
        normalized_columns = _validate_columns(columns)
        normalized_partitions = _validate_partition_keys(partition_keys)

        if not isinstance(location, str) or not location.strip():
            raise ValueError("A non-empty table location is required.")

        data = self._load()
        database = data["databases"].setdefault(database_name, {"tables": {}})
        table = database["tables"].get(table_name)

        if table is None:
            table = {
                "table_name": table_name,
                "database_name": database_name,
                "location": location,
                "columns": normalized_columns,
                "partition_keys": normalized_partitions,
                "description": description,
                "partitions": [],
                "catalog_type": "local_json",
            }
            database["tables"][table_name] = table
        else:
            table.update(
                {
                    "location": location,
                    "columns": normalized_columns,
                    "partition_keys": normalized_partitions,
                    "description": description,
                }
            )

        if partition_values is not None:
            partition_location = _partition_location(
                location,
                normalized_partitions,
                partition_values,
            )
            partition = {
                "values": list(partition_values),
                "location": partition_location,
            }
            existing = next(
                (item for item in table["partitions"] if item["values"] == partition["values"]),
                None,
            )

            if existing:
                existing.update(partition)
            else:
                table["partitions"].append(partition)

        self._save(data)
        return table

    def get_table(self, table_name: str, database_name: str) -> dict[str, Any] | None:
        database_name = _validate_identifier(database_name, "database name")
        table_name = _validate_identifier(table_name, "table name")
        data = self._load()

        return data["databases"].get(database_name, {}).get("tables", {}).get(table_name)

    def list_tables(self, database_name: str) -> list[str]:
        database_name = _validate_identifier(database_name, "database name")
        data = self._load()

        return sorted(data["databases"].get(database_name, {}).get("tables", {}).keys())


class GlueCatalogProvider:
    """Register Parquet tables and partitions in AWS Glue Data Catalog."""

    PARQUET_INPUT_FORMAT = "org.apache.hadoop.hive.ql.io.parquet.MapredParquetInputFormat"
    PARQUET_OUTPUT_FORMAT = "org.apache.hadoop.hive.ql.io.parquet.MapredParquetOutputFormat"
    PARQUET_SERDE = "org.apache.hadoop.hive.ql.io.parquet.serde.ParquetHiveSerDe"

    def __init__(
        self,
        region_name: str = "ap-south-1",
        client: Any | None = None,
    ) -> None:
        if not region_name or not region_name.strip():
            raise ValueError("An AWS region is required.")

        self.region_name = region_name.strip()
        self._client = client

    @property
    def client(self) -> Any:
        """Create the Glue client only when an AWS operation is requested."""
        if self._client is None:
            self._client = boto3.client("glue", region_name=self.region_name)

        return self._client

    @staticmethod
    def _validate_s3_location(location: str) -> str:
        if not isinstance(location, str) or not location.strip():
            raise ValueError("A non-empty S3 table location is required.")

        parsed = urlparse(location)

        if (
            parsed.scheme != "s3"
            or not parsed.netloc
            or not parsed.path
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("AWS Glue table locations must be valid s3://bucket/prefix/ URIs.")

        return location.rstrip("/") + "/"

    def _ensure_database(self, database_name: str) -> None:
        try:
            self.client.get_database(Name=database_name)
        except self.client.exceptions.EntityNotFoundException:
            self.client.create_database(
                DatabaseInput={
                    "Name": database_name,
                    "Description": "Banking lakehouse metadata database",
                }
            )

    def _storage_descriptor(
        self,
        columns: list[dict[str, str]],
        location: str,
    ) -> dict[str, Any]:
        return {
            "Columns": columns,
            "Location": location,
            "InputFormat": self.PARQUET_INPUT_FORMAT,
            "OutputFormat": self.PARQUET_OUTPUT_FORMAT,
            "Compressed": True,
            "NumberOfBuckets": -1,
            "SerdeInfo": {
                "SerializationLibrary": self.PARQUET_SERDE,
                "Parameters": {"serialization.format": "1"},
            },
            "StoredAsSubDirectories": False,
        }

    def register_table(
        self,
        table_name: str,
        location: str,
        columns: list[dict[str, str]],
        database_name: str,
        partition_keys: list[dict[str, str]] | None = None,
        partition_values: list[str] | None = None,
        description: str | None = None,
    ) -> dict[str, Any]:
        database_name = _validate_identifier(database_name, "database name")
        table_name = _validate_identifier(table_name, "table name")
        location = self._validate_s3_location(location)
        normalized_columns = _validate_columns(columns)
        normalized_partitions = _validate_partition_keys(partition_keys)

        self._ensure_database(database_name)

        table_input = {
            "Name": table_name,
            "Description": description or f"Banking lakehouse table: {table_name}",
            "TableType": "EXTERNAL_TABLE",
            "Parameters": {
                "classification": "parquet",
                "EXTERNAL": "TRUE",
                "project": "self-healing-banking-data-pipeline",
            },
            "StorageDescriptor": self._storage_descriptor(
                normalized_columns,
                location,
            ),
            "PartitionKeys": normalized_partitions,
        }

        try:
            self.client.get_table(
                DatabaseName=database_name,
                Name=table_name,
            )
        except self.client.exceptions.EntityNotFoundException:
            self.client.create_table(
                DatabaseName=database_name,
                TableInput=table_input,
            )
        else:
            self.client.update_table(
                DatabaseName=database_name,
                TableInput=table_input,
            )

        if partition_values is not None:
            partition_location = _partition_location(
                location,
                normalized_partitions,
                partition_values,
            )
            partition_input = {
                "Values": list(partition_values),
                "StorageDescriptor": self._storage_descriptor(
                    normalized_columns,
                    partition_location,
                ),
                "Parameters": {"classification": "parquet"},
            }

            try:
                self.client.create_partition(
                    DatabaseName=database_name,
                    TableName=table_name,
                    PartitionInput=partition_input,
                )
            except self.client.exceptions.AlreadyExistsException:
                self.client.update_partition(
                    DatabaseName=database_name,
                    TableName=table_name,
                    PartitionValueList=list(partition_values),
                    PartitionInput=partition_input,
                )

        return self.get_table(table_name, database_name) or table_input

    def get_table(self, table_name: str, database_name: str) -> dict[str, Any] | None:
        database_name = _validate_identifier(database_name, "database name")
        table_name = _validate_identifier(table_name, "table name")

        try:
            response = self.client.get_table(
                DatabaseName=database_name,
                Name=table_name,
            )
            return response.get("Table")
        except self.client.exceptions.EntityNotFoundException:
            return None

    def list_tables(self, database_name: str) -> list[str]:
        database_name = _validate_identifier(database_name, "database name")
        names = []
        next_token = None

        while True:
            request = {
                "DatabaseName": database_name,
                "MaxResults": 100,
            }

            if next_token:
                request["NextToken"] = next_token

            response = self.client.get_tables(**request)
            names.extend(table["Name"] for table in response.get("TableList", []))
            next_token = response.get("NextToken")

            if not next_token:
                break

        return sorted(names)


def create_catalog_provider(
    settings: Any | None = None,
    glue_client: Any | None = None,
    catalog_path: str | Path = "data/catalog/catalog.json",
) -> CatalogProvider:
    """Create a local or AWS Glue catalog provider from application settings."""
    from config.settings import get_settings

    current_settings = settings or get_settings()

    if current_settings.app_env == "local":
        return LocalCatalogProvider(catalog_path=catalog_path)

    if current_settings.app_env == "aws":
        if glue_client is None:
            session = boto3.Session(
                profile_name=current_settings.aws_profile,
                region_name=current_settings.aws_region,
            )
            glue_client = session.client(
                "glue",
                region_name=current_settings.aws_region,
            )

        return GlueCatalogProvider(
            region_name=current_settings.aws_region,
            client=glue_client,
        )

    raise ValueError(f"Unsupported application environment: {current_settings.app_env}")
