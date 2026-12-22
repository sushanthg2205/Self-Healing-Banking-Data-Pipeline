"""Local SQL query provider backed by DuckDB and catalogued Parquet files."""

import json
import time
import uuid
from pathlib import Path
from typing import Any

import duckdb

from src.storage.athena import AthenaQueryError


class LocalAthenaProvider:
    """Execute Athena-like SQL queries against local Parquet lakehouse tables."""

    TERMINAL_STATES = {"SUCCEEDED", "FAILED", "CANCELLED"}

    def __init__(
        self,
        database_name: str = "banking_lakehouse",
        catalog_path: str | Path = "data/catalog/catalog.json",
        connection: Any | None = None,
    ) -> None:
        if not isinstance(database_name, str) or not database_name.strip():
            raise ValueError("A local query database name is required.")

        self.database_name = database_name.strip()
        self.catalog_path = Path(catalog_path)
        self._connection = connection or duckdb.connect(database=":memory:")
        self._executions: dict[str, dict[str, Any]] = {}

        self._connection.execute(
            f"CREATE SCHEMA IF NOT EXISTS {self._quote_identifier(self.database_name)}"
        )
        self._register_catalog_tables()

    @staticmethod
    def _quote_identifier(identifier: str) -> str:
        """Safely quote a SQL identifier."""
        return '"' + identifier.replace('"', '""') + '"'

    @staticmethod
    def _quote_path(path: Path) -> str:
        """Safely quote a filesystem path as a SQL string."""
        return "'" + path.as_posix().replace("'", "''") + "'"

    def _find_parquet_files(self, table_metadata: dict[str, Any]) -> list[Path]:
        """Find Parquet files from registered partitions or the table location."""
        locations: list[str] = []

        for partition in table_metadata.get("partitions", []):
            location = partition.get("location")
            if isinstance(location, str) and location.strip():
                locations.append(location)

        if not locations:
            location = table_metadata.get("location")
            if isinstance(location, str) and location.strip():
                locations.append(location)

        parquet_files: set[Path] = set()

        for location in locations:
            directory = Path(location)
            if directory.is_dir():
                parquet_files.update(
                    path.resolve() for path in directory.rglob("*.parquet") if path.is_file()
                )

        return sorted(parquet_files)

    def _register_catalog_tables(self) -> None:
        """Register catalogued Parquet datasets as DuckDB views."""
        if not self.catalog_path.is_file():
            return

        with self.catalog_path.open("r", encoding="utf-8") as file:
            catalog = json.load(file)

        databases = catalog.get("databases", {})
        database = databases.get(self.database_name, {})
        tables = database.get("tables", {})

        if not isinstance(tables, dict):
            raise ValueError("Local catalog tables must be stored as a JSON object.")

        schema_name = self._quote_identifier(self.database_name)

        for table_name, metadata in tables.items():
            if not isinstance(table_name, str) or not table_name.strip():
                continue

            if not isinstance(metadata, dict):
                continue

            parquet_files = self._find_parquet_files(metadata)
            if not parquet_files:
                continue

            file_list = ", ".join(self._quote_path(path) for path in parquet_files)
            view_name = self._quote_identifier(table_name)

            statement = (
                f"CREATE OR REPLACE VIEW {schema_name}.{view_name} AS "
                f"SELECT * FROM read_parquet([{file_list}], "
                "hive_partitioning = true, union_by_name = true)"
            )
            self._connection.execute(statement)

    def start_query(
        self,
        sql: str,
        database_name: str | None = None,
        catalog_name: str | None = None,
    ) -> str:
        """Execute SQL immediately and return a query execution ID."""
        if not isinstance(sql, str) or not sql.strip():
            raise ValueError("SQL query must not be empty.")

        database = database_name or self.database_name
        if database.strip().lower() != self.database_name.lower():
            raise ValueError(f"Local provider only supports database '{self.database_name}'.")

        query_id = str(uuid.uuid4())

        try:
            cursor = self._connection.execute(sql.strip())
            rows = cursor.fetchall()
            columns = [
                {
                    "Name": description[0],
                    "Type": str(description[1]),
                }
                for description in (cursor.description or [])
            ]

            self._executions[query_id] = {
                "state": "SUCCEEDED",
                "reason": None,
                "columns": columns,
                "rows": rows,
                "submitted_at": time.time(),
                "completed_at": time.time(),
            }
        except Exception as exc:
            self._executions[query_id] = {
                "state": "FAILED",
                "reason": str(exc),
                "columns": [],
                "rows": [],
                "submitted_at": time.time(),
                "completed_at": time.time(),
            }

        return query_id

    def get_query_execution(self, query_execution_id: str) -> dict[str, Any]:
        """Return execution metadata using an Athena-compatible structure."""
        execution = self._get_execution(query_execution_id)

        return {
            "QueryExecutionId": query_execution_id,
            "Query": "",
            "Status": {
                "State": execution["state"],
                "StateChangeReason": execution["reason"],
            },
            "Statistics": {
                "DataScannedInBytes": 0,
                "EngineExecutionTimeInMillis": 0,
            },
        }

    def get_query_status(self, query_execution_id: str) -> dict[str, Any]:
        """Return normalized execution status."""
        execution = self._get_execution(query_execution_id)

        return {
            "query_execution_id": query_execution_id,
            "state": execution["state"],
            "reason": execution["reason"],
            "submitted_at": execution["submitted_at"],
            "completed_at": execution["completed_at"],
            "statistics": {
                "data_scanned_bytes": 0,
            },
        }

    def wait_for_query(
        self,
        query_execution_id: str,
        timeout_seconds: float = 300,
        poll_interval_seconds: float = 1,
    ) -> dict[str, Any]:
        """Return immediately because local DuckDB execution is synchronous."""
        if timeout_seconds <= 0:
            raise ValueError("Query timeout must be greater than zero.")

        if poll_interval_seconds <= 0:
            raise ValueError("Poll interval must be greater than zero.")

        status = self.get_query_status(query_execution_id)

        if status["state"] == "FAILED":
            raise AthenaQueryError(f"Local query {query_execution_id} failed: {status['reason']}")

        if status["state"] == "CANCELLED":
            raise AthenaQueryError(f"Local query {query_execution_id} was cancelled.")

        if status["state"] != "SUCCEEDED":
            raise AthenaQueryError(f"Local query returned unexpected state: {status['state']}")

        return status

    def get_query_results(
        self,
        query_execution_id: str,
        max_results: int = 1000,
        next_token: str | None = None,
    ) -> dict[str, Any]:
        """Return one Athena-compatible page of local query results."""
        if not isinstance(max_results, int) or isinstance(max_results, bool):
            raise ValueError("max_results must be an integer.")

        if not 1 <= max_results <= 1000:
            raise ValueError("max_results must be between 1 and 1000.")

        execution = self._get_execution(query_execution_id)

        if execution["state"] != "SUCCEEDED":
            raise AthenaQueryError(
                f"Cannot retrieve results for query in state {execution['state']}."
            )

        try:
            offset = int(next_token) if next_token is not None else 0
        except (TypeError, ValueError) as exc:
            raise ValueError("Next token must be a non-negative integer.") from exc

        if offset < 0:
            raise ValueError("Next token must be a non-negative integer.")

        columns = execution["columns"]
        rows = execution["rows"]

        # Athena includes column names as the first result row.
        all_rows = [
            tuple(column["Name"] for column in columns),
            *rows,
        ]

        page = all_rows[offset : offset + max_results]

        formatted_rows = []
        for row in page:
            formatted_cells = []
            for value in row:
                if value is None:
                    formatted_cells.append({})
                elif hasattr(value, "isoformat"):
                    formatted_cells.append({"VarCharValue": value.isoformat()})
                else:
                    formatted_cells.append({"VarCharValue": str(value)})

            formatted_rows.append({"Data": formatted_cells})

        result_set: dict[str, Any] = {
            "ResultSetMetadata": {
                "ColumnInfo": [
                    {
                        "Name": column["Name"],
                        "Type": column["Type"],
                    }
                    for column in columns
                ]
            },
            "Rows": formatted_rows,
        }

        response: dict[str, Any] = {
            "UpdateCount": 0,
            "ResultSet": result_set,
        }

        next_offset = offset + len(page)
        if next_offset < len(all_rows):
            response["NextToken"] = str(next_offset)

        return response

    def _get_execution(self, query_execution_id: str) -> dict[str, Any]:
        """Look up a previously submitted local query."""
        if not isinstance(query_execution_id, str) or not query_execution_id.strip():
            raise ValueError("Query execution ID must not be empty.")

        execution = self._executions.get(query_execution_id.strip())
        if execution is None:
            raise AthenaQueryError(f"Unknown local query execution ID: {query_execution_id}")

        return execution
