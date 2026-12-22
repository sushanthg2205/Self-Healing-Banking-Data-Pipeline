import json
from dataclasses import replace

import duckdb
import pytest

from config.settings import get_settings
from src.storage.athena import AthenaQueryError
from src.storage.athena_factory import create_query_provider
from src.storage.local_athena import LocalAthenaProvider


@pytest.fixture
def local_catalog(tmp_path):
    """Create a small catalog and a partitioned Parquet dataset."""
    table_directory = tmp_path / "gold" / "demo"
    partition_directory = table_directory / "batch_id=batch_test_001"
    partition_directory.mkdir(parents=True)

    parquet_path = partition_directory / "part-000.parquet"
    connection = duckdb.connect(database=":memory:")

    connection.execute(
        """
        COPY (
            SELECT *
            FROM (
                VALUES
                    ('TX001', 100.0),
                    ('TX002', 200.0),
                    ('TX003', 300.0)
            ) AS records(transaction_id, amount)
        )
        TO ?
        (FORMAT PARQUET)
        """,
        [str(parquet_path)],
    )
    connection.close()

    catalog_path = tmp_path / "catalog.json"
    catalog = {
        "databases": {
            "banking_lakehouse": {
                "tables": {
                    "gold_demo": {
                        "table_name": "gold_demo",
                        "database_name": "banking_lakehouse",
                        "location": str(table_directory),
                        "partitions": [
                            {
                                "values": ["batch_test_001"],
                                "location": str(partition_directory),
                            }
                        ],
                    }
                }
            }
        }
    }
    catalog_path.write_text(json.dumps(catalog), encoding="utf-8")

    return catalog_path


def test_local_provider_registers_catalogued_parquet_table(local_catalog):
    provider = LocalAthenaProvider(catalog_path=local_catalog)

    query_id = provider.start_query(
        """
        SELECT COUNT(*) AS row_count, SUM(amount) AS total_amount
        FROM banking_lakehouse.gold_demo
        """
    )

    status = provider.wait_for_query(query_id)

    assert status["state"] == "SUCCEEDED"

    result = provider.get_query_results(query_id)
    rows = result["ResultSet"]["Rows"]

    assert rows[0]["Data"][0]["VarCharValue"] == "row_count"
    assert rows[0]["Data"][1]["VarCharValue"] == "total_amount"
    assert rows[1]["Data"][0]["VarCharValue"] == "3"
    assert float(rows[1]["Data"][1]["VarCharValue"]) == pytest.approx(600.0)


def test_local_provider_supports_hive_partition_column(local_catalog):
    provider = LocalAthenaProvider(catalog_path=local_catalog)

    query_id = provider.start_query(
        """
        SELECT DISTINCT batch_id
        FROM banking_lakehouse.gold_demo
        """
    )

    result = provider.get_query_results(query_id)
    rows = result["ResultSet"]["Rows"]

    assert rows[1]["Data"][0]["VarCharValue"] == "batch_test_001"


def test_local_provider_paginates_query_results():
    provider = LocalAthenaProvider()

    query_id = provider.start_query(
        """
        SELECT *
        FROM (VALUES (1), (2), (3)) AS records(value)
        """
    )

    first_page = provider.get_query_results(query_id, max_results=2)

    assert len(first_page["ResultSet"]["Rows"]) == 2
    assert first_page["NextToken"] == "2"

    second_page = provider.get_query_results(
        query_id,
        max_results=2,
        next_token=first_page["NextToken"],
    )

    assert len(second_page["ResultSet"]["Rows"]) == 2
    assert "NextToken" not in second_page


def test_local_provider_records_failed_queries():
    provider = LocalAthenaProvider()

    query_id = provider.start_query("SELECT * FROM table_that_does_not_exist")

    status = provider.get_query_status(query_id)

    assert status["state"] == "FAILED"
    assert status["reason"]

    with pytest.raises(AthenaQueryError, match="failed"):
        provider.wait_for_query(query_id)


def test_local_provider_rejects_unknown_query_id():
    provider = LocalAthenaProvider()

    with pytest.raises(AthenaQueryError, match="Unknown local query"):
        provider.get_query_execution("unknown-query-id")


def test_local_provider_rejects_different_database():
    provider = LocalAthenaProvider(database_name="banking_lakehouse")

    with pytest.raises(ValueError, match="only supports database"):
        provider.start_query(
            "SELECT 1",
            database_name="another_database",
        )


def test_local_provider_handles_missing_catalog(tmp_path):
    provider = LocalAthenaProvider(catalog_path=tmp_path / "missing-catalog.json")

    query_id = provider.start_query("SELECT 1 AS test_value")
    result = provider.get_query_results(query_id)

    assert result["ResultSet"]["Rows"][1]["Data"][0]["VarCharValue"] == "1"


def test_local_query_factory_returns_duckdb_provider(tmp_path):
    settings = replace(get_settings(), app_env="local")

    provider = create_query_provider(
        settings=settings,
        catalog_path=tmp_path / "catalog.json",
    )

    assert isinstance(provider, LocalAthenaProvider)


def test_local_query_factory_executes_sql_without_aws():
    settings = replace(get_settings(), app_env="local")

    provider = create_query_provider(settings=settings)
    query_id = provider.start_query("SELECT 42 AS answer")

    result = provider.get_query_results(query_id)

    assert result["ResultSet"]["Rows"][1]["Data"][0]["VarCharValue"] == "42"


def test_local_provider_validates_pagination_arguments():
    provider = LocalAthenaProvider()
    query_id = provider.start_query("SELECT 1")

    with pytest.raises(ValueError, match="between 1 and 1000"):
        provider.get_query_results(query_id, max_results=1001)

    with pytest.raises(ValueError, match="non-negative integer"):
        provider.get_query_results(query_id, next_token="-1")
