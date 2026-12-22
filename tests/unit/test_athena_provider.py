"""Tests for the Athena query provider and factory."""

from types import SimpleNamespace

import pytest

import src.storage.athena as athena_module
from src.storage.athena import AthenaQueryError, AwsAthenaProvider
from src.storage.athena_factory import create_athena_provider


class FakeAthenaClient:
    """Fake Athena client that records requests and returns controlled responses."""

    def __init__(self):
        self.start_requests = []
        self.execution_requests = []
        self.result_requests = []
        self.execution_responses = []
        self.results_response = {
            "ResultSet": {
                "Rows": [
                    {"Data": [{"VarCharValue": "customer_id"}]},
                    {"Data": [{"VarCharValue": "CUST001"}]},
                ]
            }
        }

    def start_query_execution(self, **kwargs):
        self.start_requests.append(kwargs)
        return {"QueryExecutionId": "query-001"}

    def get_query_execution(self, **kwargs):
        self.execution_requests.append(kwargs)

        if self.execution_responses:
            response = self.execution_responses.pop(0)
            return {"QueryExecution": response}

        return {
            "QueryExecution": {
                "Status": {"State": "SUCCEEDED"},
                "Statistics": {"EngineExecutionTimeInMillis": 100},
            }
        }

    def get_query_results(self, **kwargs):
        self.result_requests.append(kwargs)
        return self.results_response


def make_provider(client=None, **overrides):
    """Create a provider with safe test configuration."""
    settings = {
        "region_name": "ap-south-1",
        "database_name": "banking_lakehouse",
        "catalog_name": "AwsDataCatalog",
        "workgroup": "primary",
        "results_location": "s3://test-bucket/athena-results/",
        "client": client or FakeAthenaClient(),
    }
    settings.update(overrides)
    return AwsAthenaProvider(**settings)


def make_aws_settings(**overrides):
    """Create settings for AWS factory tests."""
    values = {
        "app_env": "aws",
        "aws_region": "ap-south-1",
        "aws_profile": None,
        "glue_database_name": "banking_lakehouse",
        "athena_catalog_name": "AwsDataCatalog",
        "athena_workgroup": "primary",
        "athena_results_location": "s3://test-bucket/athena-results/",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


class FakeClock:
    """Deterministic monotonic clock for timeout tests."""

    def __init__(self):
        self.current_time = 0.0

    def monotonic(self):
        return self.current_time

    def sleep(self, seconds):
        self.current_time += seconds


def test_start_query_uses_configured_database_catalog_and_workgroup():
    client = FakeAthenaClient()
    provider = make_provider(client)

    query_id = provider.start_query("SELECT * FROM customers")

    assert query_id == "query-001"
    assert client.start_requests == [
        {
            "QueryString": "SELECT * FROM customers",
            "QueryExecutionContext": {
                "Database": "banking_lakehouse",
                "Catalog": "AwsDataCatalog",
            },
            "WorkGroup": "primary",
            "ResultConfiguration": {"OutputLocation": "s3://test-bucket/athena-results/"},
        }
    ]


def test_start_query_accepts_database_and_catalog_overrides():
    client = FakeAthenaClient()
    provider = make_provider(client)

    provider.start_query(
        "SELECT 1",
        database_name="analytics",
        catalog_name="CustomCatalog",
    )

    context = client.start_requests[0]["QueryExecutionContext"]
    assert context == {
        "Database": "analytics",
        "Catalog": "CustomCatalog",
    }


@pytest.mark.parametrize("sql", ["", " ", None, 123])
def test_start_query_rejects_empty_or_invalid_sql(sql):
    provider = make_provider()

    with pytest.raises(ValueError, match="SQL query"):
        provider.start_query(sql)


def test_start_query_rejects_missing_execution_id():
    class InvalidClient(FakeAthenaClient):
        def start_query_execution(self, **kwargs):
            return {}

    provider = make_provider(InvalidClient())

    with pytest.raises(AthenaQueryError, match="execution ID"):
        provider.start_query("SELECT 1")


def test_get_query_status_returns_normalized_status():
    client = FakeAthenaClient()
    provider = make_provider(client)

    status = provider.get_query_status("query-001")

    assert status["query_execution_id"] == "query-001"
    assert status["state"] == "SUCCEEDED"
    assert status["statistics"]["EngineExecutionTimeInMillis"] == 100
    assert client.execution_requests == [{"QueryExecutionId": "query-001"}]


def test_wait_for_query_returns_when_query_succeeds():
    client = FakeAthenaClient()
    client.execution_responses = [
        {"Status": {"State": "QUEUED"}},
        {"Status": {"State": "RUNNING"}},
        {"Status": {"State": "SUCCEEDED"}},
    ]
    provider = make_provider(client)

    result = provider.wait_for_query(
        "query-001",
        timeout_seconds=5,
        poll_interval_seconds=0.001,
    )

    assert result["state"] == "SUCCEEDED"
    assert len(client.execution_requests) == 3


@pytest.mark.parametrize("state", ["FAILED", "CANCELLED"])
def test_wait_for_query_raises_for_terminal_failure(state):
    client = FakeAthenaClient()
    client.execution_responses = [
        {
            "Status": {
                "State": state,
                "StateChangeReason": "Test failure",
            }
        }
    ]
    provider = make_provider(client)

    with pytest.raises(AthenaQueryError, match="Test failure"):
        provider.wait_for_query("query-001")


def test_wait_for_query_rejects_unexpected_state():
    client = FakeAthenaClient()
    client.execution_responses = [{"Status": {"State": "UNKNOWN"}}]
    provider = make_provider(client)

    with pytest.raises(AthenaQueryError, match="unexpected state"):
        provider.wait_for_query("query-001")


def test_wait_for_query_times_out(monkeypatch):
    """Verify timeout behavior without relying on real operating-system timing."""
    clock = FakeClock()
    monkeypatch.setattr(athena_module, "time", clock)

    client = FakeAthenaClient()
    client.execution_responses = [
        {"Status": {"State": "RUNNING"}},
        {"Status": {"State": "RUNNING"}},
        {"Status": {"State": "RUNNING"}},
    ]
    provider = make_provider(client)

    with pytest.raises(TimeoutError, match="did not finish"):
        provider.wait_for_query(
            "query-001",
            timeout_seconds=0.02,
            poll_interval_seconds=0.01,
        )

    assert len(client.execution_requests) == 2
    assert clock.current_time == pytest.approx(0.02)


def test_wait_for_query_rejects_invalid_timeout():
    provider = make_provider()

    with pytest.raises(ValueError, match="timeout"):
        provider.wait_for_query("query-001", timeout_seconds=0)


def test_wait_for_query_rejects_invalid_poll_interval():
    provider = make_provider()

    with pytest.raises(ValueError, match="Poll interval"):
        provider.wait_for_query("query-001", poll_interval_seconds=0)


def test_get_query_results_returns_result_page():
    client = FakeAthenaClient()
    provider = make_provider(client)

    results = provider.get_query_results("query-001", max_results=100)

    assert results == client.results_response
    assert client.result_requests == [
        {
            "QueryExecutionId": "query-001",
            "MaxResults": 100,
        }
    ]


def test_get_query_results_supports_pagination():
    client = FakeAthenaClient()
    provider = make_provider(client)

    provider.get_query_results(
        "query-001",
        max_results=50,
        next_token="next-page-token",
    )

    assert client.result_requests[0]["NextToken"] == "next-page-token"
    assert client.result_requests[0]["MaxResults"] == 50


@pytest.mark.parametrize("max_results", [0, 1001, -1, "100"])
def test_get_query_results_rejects_invalid_page_size(max_results):
    provider = make_provider()

    with pytest.raises(ValueError, match="max_results"):
        provider.get_query_results(
            "query-001",
            max_results=max_results,
        )


def test_get_query_results_rejects_empty_next_token():
    provider = make_provider()

    with pytest.raises(ValueError, match="Next token"):
        provider.get_query_results(
            "query-001",
            next_token=" ",
        )


def test_provider_normalizes_results_location():
    provider = make_provider(results_location="s3://test-bucket/results")

    assert provider.results_location == "s3://test-bucket/results/"


@pytest.mark.parametrize(
    "location",
    ["", "local/results", "https://example.com/results", "s3://"],
)
def test_provider_rejects_invalid_results_location(location):
    with pytest.raises(ValueError, match="S3 URI"):
        make_provider(results_location=location)


def test_factory_rejects_local_environment():
    settings = SimpleNamespace(app_env="local")

    with pytest.raises(RuntimeError, match="APP_ENV='aws'"):
        create_athena_provider(settings=settings)


def test_factory_requires_athena_results_location():
    settings = make_aws_settings(athena_results_location=None)

    with pytest.raises(ValueError, match="ATHENA_RESULTS_LOCATION"):
        create_athena_provider(settings=settings)


def test_factory_creates_aws_provider_with_injected_client():
    client = FakeAthenaClient()
    settings = make_aws_settings()

    provider = create_athena_provider(
        settings=settings,
        athena_client=client,
    )

    assert isinstance(provider, AwsAthenaProvider)
    assert provider.client is client
    assert provider.database_name == "banking_lakehouse"
    assert provider.catalog_name == "AwsDataCatalog"
    assert provider.workgroup == "primary"
    assert provider.results_location == "s3://test-bucket/athena-results/"
