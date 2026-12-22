"""Athena query provider for AWS-backed lakehouse analytics."""

import time
from typing import Any, Protocol

import boto3


class AthenaQueryError(RuntimeError):
    """Raised when an Athena query fails or cannot be completed."""


class AthenaProvider(Protocol):
    """Common interface for Athena query operations."""

    def start_query(
        self,
        sql: str,
        database_name: str | None = None,
        catalog_name: str | None = None,
    ) -> str: ...

    def get_query_execution(self, query_execution_id: str) -> dict[str, Any]: ...

    def get_query_results(
        self,
        query_execution_id: str,
        max_results: int = 1000,
        next_token: str | None = None,
    ) -> dict[str, Any]: ...


class AwsAthenaProvider:
    """Execute and monitor SQL queries using Amazon Athena."""

    TERMINAL_STATES = {"SUCCEEDED", "FAILED", "CANCELLED"}

    def __init__(
        self,
        region_name: str,
        database_name: str,
        catalog_name: str = "AwsDataCatalog",
        workgroup: str = "primary",
        results_location: str | None = None,
        client: Any | None = None,
    ) -> None:
        if not isinstance(region_name, str) or not region_name.strip():
            raise ValueError("An AWS region is required.")

        if not isinstance(database_name, str) or not database_name.strip():
            raise ValueError("An Athena database name is required.")

        if not isinstance(catalog_name, str) or not catalog_name.strip():
            raise ValueError("An Athena catalog name is required.")

        if not isinstance(workgroup, str) or not workgroup.strip():
            raise ValueError("An Athena workgroup is required.")

        if results_location is not None:
            if (
                not isinstance(results_location, str)
                or not results_location.startswith("s3://")
                or results_location.rstrip("/") == "s3:"
            ):
                raise ValueError("Athena results location must be a valid S3 URI.")

        self.region_name = region_name.strip()
        self.database_name = database_name.strip()
        self.catalog_name = catalog_name.strip()
        self.workgroup = workgroup.strip()
        self.results_location = results_location.rstrip("/") + "/" if results_location else None
        self._client = client

    @property
    def client(self) -> Any:
        """Create the Athena client only when an operation is requested."""
        if self._client is None:
            self._client = boto3.client(
                "athena",
                region_name=self.region_name,
            )

        return self._client

    def start_query(
        self,
        sql: str,
        database_name: str | None = None,
        catalog_name: str | None = None,
    ) -> str:
        """Submit a SQL query and return its execution ID."""
        if not isinstance(sql, str) or not sql.strip():
            raise ValueError("SQL query must not be empty.")

        database = database_name or self.database_name
        catalog = catalog_name or self.catalog_name

        if not isinstance(database, str) or not database.strip():
            raise ValueError("Athena database name must not be empty.")

        if not isinstance(catalog, str) or not catalog.strip():
            raise ValueError("Athena catalog name must not be empty.")

        request = {
            "QueryString": sql.strip(),
            "QueryExecutionContext": {
                "Database": database.strip(),
                "Catalog": catalog.strip(),
            },
            "WorkGroup": self.workgroup,
        }

        if self.results_location:
            request["ResultConfiguration"] = {
                "OutputLocation": self.results_location,
            }

        response = self.client.start_query_execution(**request)
        query_execution_id = response.get("QueryExecutionId")

        if not isinstance(query_execution_id, str) or not query_execution_id:
            raise AthenaQueryError("Athena did not return a query execution ID.")

        return query_execution_id

    def get_query_execution(self, query_execution_id: str) -> dict[str, Any]:
        """Return the full Athena query execution metadata."""
        if not isinstance(query_execution_id, str) or not query_execution_id.strip():
            raise ValueError("Query execution ID must not be empty.")

        response = self.client.get_query_execution(QueryExecutionId=query_execution_id.strip())
        execution = response.get("QueryExecution")

        if not isinstance(execution, dict):
            raise AthenaQueryError("Athena returned an invalid query execution response.")

        return execution

    def get_query_status(self, query_execution_id: str) -> dict[str, Any]:
        """Return a normalized query status and execution details."""
        execution = self.get_query_execution(query_execution_id)
        status = execution.get("Status", {})

        return {
            "query_execution_id": query_execution_id,
            "state": status.get("State", "UNKNOWN"),
            "reason": status.get("StateChangeReason"),
            "submitted_at": status.get("SubmissionDateTime"),
            "completed_at": status.get("CompletionDateTime"),
            "statistics": execution.get("Statistics", {}),
        }

    def wait_for_query(
        self,
        query_execution_id: str,
        timeout_seconds: float = 300,
        poll_interval_seconds: float = 1,
    ) -> dict[str, Any]:
        """Wait for a query to reach a terminal state within the timeout."""
        if timeout_seconds <= 0:
            raise ValueError("Query timeout must be greater than zero.")

        if poll_interval_seconds <= 0:
            raise ValueError("Poll interval must be greater than zero.")

        deadline = time.monotonic() + timeout_seconds

        while True:
            # Do not start another status request after the deadline.
            if time.monotonic() >= deadline:
                raise TimeoutError(
                    f"Athena query {query_execution_id} did not finish "
                    f"within {timeout_seconds} seconds."
                )

            result = self.get_query_status(query_execution_id)
            state = result["state"]

            # A response received after the deadline cannot count as success.
            if time.monotonic() >= deadline:
                raise TimeoutError(
                    f"Athena query {query_execution_id} did not finish "
                    f"within {timeout_seconds} seconds."
                )

            if state == "SUCCEEDED":
                return result

            if state in {"FAILED", "CANCELLED"}:
                reason = result.get("reason") or "No failure reason was provided."
                raise AthenaQueryError(
                    f"Athena query {query_execution_id} ended with state {state}: {reason}"
                )

            if state not in {"QUEUED", "RUNNING"}:
                raise AthenaQueryError(f"Athena query returned unexpected state: {state}")

            remaining = deadline - time.monotonic()

            if remaining <= 0:
                raise TimeoutError(
                    f"Athena query {query_execution_id} did not finish "
                    f"within {timeout_seconds} seconds."
                )

            time.sleep(min(poll_interval_seconds, remaining))

    def get_query_results(
        self,
        query_execution_id: str,
        max_results: int = 1000,
        next_token: str | None = None,
    ) -> dict[str, Any]:
        """Retrieve one page of Athena query results."""
        if not isinstance(query_execution_id, str) or not query_execution_id.strip():
            raise ValueError("Query execution ID must not be empty.")

        if not isinstance(max_results, int) or not 1 <= max_results <= 1000:
            raise ValueError("max_results must be an integer between 1 and 1000.")

        request = {
            "QueryExecutionId": query_execution_id.strip(),
            "MaxResults": max_results,
        }

        if next_token is not None:
            if not isinstance(next_token, str) or not next_token.strip():
                raise ValueError("Next token must be a non-empty string.")
            request["NextToken"] = next_token

        return self.client.get_query_results(**request)
