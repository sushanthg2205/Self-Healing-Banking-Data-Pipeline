import json
from io import BytesIO
from unittest.mock import MagicMock

import pandas as pd
import pytest
from botocore.exceptions import ClientError

from config.settings import Settings
from src.storage.factory import create_storage_provider
from src.storage.providers import LocalStorageProvider, S3StorageProvider


def make_settings(
    app_env="local",
    bucket=None,
):
    return Settings(
        app_env=app_env,
        project_name="test-project",
        aws_region="ap-south-1",
        aws_profile=None,
        s3_bucket_name=bucket,
        glue_database_name="test_lakehouse",
        bedrock_model_id=None,
        bedrock_region="ap-south-1",
        log_level="INFO",
    )


def test_local_provider_writes_and_reads_parquet(tmp_path):
    provider = LocalStorageProvider()
    path = tmp_path / "nested" / "sample.parquet"
    original = pd.DataFrame({"account_id": ["A001", "A002"], "balance": [100, 200]})

    provider.write_parquet(original, path)
    result = provider.read_parquet(path)

    pd.testing.assert_frame_equal(result, original)


def test_local_provider_writes_and_reads_json(tmp_path):
    provider = LocalStorageProvider()
    path = tmp_path / "nested" / "manifest.json"
    original = {"dataset": "customers", "row_count": 100}

    provider.write_json(original, path)

    assert provider.read_json(path) == original


def test_local_provider_checks_file_existence(tmp_path):
    provider = LocalStorageProvider()
    path = tmp_path / "sample.json"

    assert provider.exists(path) is False

    provider.write_json({"valid": True}, path)

    assert provider.exists(path) is True


def test_local_provider_rejects_missing_parquet(tmp_path):
    provider = LocalStorageProvider()

    with pytest.raises(FileNotFoundError):
        provider.read_parquet(tmp_path / "missing.parquet")


def test_local_provider_rejects_non_object_json(tmp_path):
    provider = LocalStorageProvider()
    path = tmp_path / "invalid.json"
    path.write_text(json.dumps(["not", "an", "object"]), encoding="utf-8")

    with pytest.raises(ValueError, match="JSON object"):
        provider.read_json(path)


def test_s3_provider_writes_and_reads_parquet():
    client = MagicMock()
    provider = S3StorageProvider("test-bucket", client=client)
    original = pd.DataFrame({"account_id": ["A001"], "balance": [500]})

    provider.write_parquet(original, "banking/accounts.parquet")

    uploaded = client.put_object.call_args.kwargs["Body"]
    client.get_object.return_value = {"Body": BytesIO(uploaded)}

    result = provider.read_parquet("banking/accounts.parquet")

    pd.testing.assert_frame_equal(result, original)
    assert client.put_object.call_args.kwargs["Bucket"] == "test-bucket"
    assert client.put_object.call_args.kwargs["Key"] == "banking/accounts.parquet"


def test_s3_provider_writes_and_reads_json():
    client = MagicMock()
    provider = S3StorageProvider("test-bucket", client=client)
    original = {"dataset": "transactions", "row_count": 250}

    provider.write_json(original, "banking/manifest.json")

    uploaded = client.put_object.call_args.kwargs["Body"]
    client.get_object.return_value = {"Body": BytesIO(uploaded)}

    assert provider.read_json("banking/manifest.json") == original


def test_s3_provider_checks_object_existence():
    client = MagicMock()
    provider = S3StorageProvider("test-bucket", client=client)

    assert provider.exists("banking/data.parquet") is True

    client.head_object.side_effect = ClientError(
        {"Error": {"Code": "404", "Message": "Not Found"}},
        "HeadObject",
    )

    assert provider.exists("banking/missing.parquet") is False


@pytest.mark.parametrize(
    "invalid_key",
    ["", "../secret.json", "banking/../secret.json", "./manifest.json"],
)
def test_s3_provider_rejects_invalid_object_keys(invalid_key):
    provider = S3StorageProvider("test-bucket", client=MagicMock())

    with pytest.raises(ValueError):
        provider.exists(invalid_key)


def test_s3_provider_requires_bucket_name():
    with pytest.raises(ValueError, match="bucket name"):
        S3StorageProvider("")


def test_s3_provider_requires_region():
    with pytest.raises(ValueError, match="region"):
        S3StorageProvider("test-bucket", region_name="")


def test_factory_selects_local_provider():
    provider = create_storage_provider(make_settings())

    assert isinstance(provider, LocalStorageProvider)


def test_factory_selects_s3_provider_with_injected_client():
    client = MagicMock()

    provider = create_storage_provider(
        make_settings(app_env="aws", bucket="test-bucket"),
        s3_client=client,
    )

    assert isinstance(provider, S3StorageProvider)
    assert provider.bucket_name == "test-bucket"
    assert provider.client is client


def test_factory_rejects_aws_mode_without_bucket():
    with pytest.raises(ValueError, match="S3_BUCKET_NAME"):
        create_storage_provider(make_settings(app_env="aws"))


def test_local_provider_lists_immediate_directories(tmp_path):
    provider = LocalStorageProvider()

    (tmp_path / "batch_id=batch_001").mkdir()
    (tmp_path / "batch_id=batch_002").mkdir()
    (tmp_path / "nested" / "child").mkdir(parents=True)

    (tmp_path / "manifest.json").write_text("{}", encoding="utf-8")

    result = provider.list_directories(tmp_path)

    assert result == [
        "batch_id=batch_001",
        "batch_id=batch_002",
        "nested",
    ]


def test_local_provider_returns_empty_for_missing_directory(tmp_path):
    provider = LocalStorageProvider()

    result = provider.list_directories(tmp_path / "missing")

    assert result == []


def test_local_provider_rejects_file_as_directory(tmp_path):
    provider = LocalStorageProvider()
    file_path = tmp_path / "sample.txt"
    file_path.write_text("test", encoding="utf-8")

    with pytest.raises(NotADirectoryError):
        provider.list_directories(file_path)


def test_s3_provider_lists_immediate_directories():
    client = MagicMock()
    client.list_objects_v2.return_value = {
        "CommonPrefixes": [
            {"Prefix": "banking/branches/batch_id=batch_002/"},
            {"Prefix": "banking/branches/batch_id=batch_001/"},
        ],
        "IsTruncated": False,
    }

    provider = S3StorageProvider("test-bucket", client=client)

    result = provider.list_directories("banking/branches")

    assert result == [
        "batch_id=batch_001",
        "batch_id=batch_002",
    ]

    client.list_objects_v2.assert_called_once_with(
        Bucket="test-bucket",
        Prefix="banking/branches/",
        Delimiter="/",
    )


def test_s3_provider_lists_directories_across_pages():
    client = MagicMock()
    client.list_objects_v2.side_effect = [
        {
            "CommonPrefixes": [
                {"Prefix": "banking/customers/batch_id=batch_001/"},
            ],
            "IsTruncated": True,
            "NextContinuationToken": "next-page",
        },
        {
            "CommonPrefixes": [
                {"Prefix": "banking/customers/batch_id=batch_002/"},
            ],
            "IsTruncated": False,
        },
    ]

    provider = S3StorageProvider("test-bucket", client=client)

    result = provider.list_directories("banking/customers")

    assert result == [
        "batch_id=batch_001",
        "batch_id=batch_002",
    ]
    assert client.list_objects_v2.call_count == 2
    assert client.list_objects_v2.call_args_list[1].kwargs["ContinuationToken"] == "next-page"


@pytest.mark.parametrize(
    "invalid_prefix",
    ["../secret", "banking/../secret", "./banking"],
)
def test_s3_provider_rejects_invalid_listing_prefix(invalid_prefix):
    provider = S3StorageProvider("test-bucket", client=MagicMock())

    with pytest.raises(ValueError, match="traversal"):
        provider.list_directories(invalid_prefix)


def test_s3_provider_rejects_truncated_response_without_token():
    client = MagicMock()
    client.list_objects_v2.return_value = {
        "CommonPrefixes": [],
        "IsTruncated": True,
    }

    provider = S3StorageProvider("test-bucket", client=client)

    with pytest.raises(RuntimeError, match="continuation token"):
        provider.list_directories("banking")


@pytest.mark.parametrize(
    "invalid_path",
    [
        "s3://test-bucket/data.parquet",
        "S3://test-bucket/data.parquet",
        "s3:bucket/data.parquet",
    ],
)
def test_s3_provider_rejects_full_uris_as_object_keys(invalid_path):
    provider = S3StorageProvider("test-bucket", client=MagicMock())

    with pytest.raises(ValueError, match="bucket-relative"):
        provider.exists(invalid_path)


@pytest.mark.parametrize(
    "invalid_prefix",
    [
        "s3://test-bucket/banking",
        "S3://test-bucket/banking",
        "s3:bucket/banking",
    ],
)
def test_s3_provider_rejects_full_uris_as_listing_prefixes(invalid_prefix):
    provider = S3StorageProvider("test-bucket", client=MagicMock())

    with pytest.raises(ValueError, match="bucket-relative"):
        provider.list_directories(invalid_prefix)


def test_s3_provider_normalizes_windows_style_object_keys():
    provider = S3StorageProvider("test-bucket", client=MagicMock())

    assert (
        provider._key(r"banking-lakehouse\bronze\banking\customers\data.parquet")
        == "banking-lakehouse/bronze/banking/customers/data.parquet"
    )


def test_s3_provider_normalizes_windows_style_listing_prefixes():
    provider = S3StorageProvider("test-bucket", client=MagicMock())

    assert (
        provider._prefix(r"banking-lakehouse\bronze\banking") == "banking-lakehouse/bronze/banking/"
    )


def test_s3_provider_accepts_empty_root_listing_prefix():
    provider = S3StorageProvider("test-bucket", client=MagicMock())

    assert provider._prefix("") == ""


def test_s3_provider_lists_objects():
    client = MagicMock()
    client.list_objects_v2.return_value = {
        "Contents": [
            {"Key": "banking-recovery/workflows/wfdoc-002.json"},
            {"Key": "banking-recovery/workflows/wfdoc-001.json"},
        ],
        "IsTruncated": False,
    }

    provider = S3StorageProvider("test-bucket", client=client)

    result = provider.list_objects("banking-recovery/workflows")

    assert result == [
        "banking-recovery/workflows/wfdoc-001.json",
        "banking-recovery/workflows/wfdoc-002.json",
    ]

    client.list_objects_v2.assert_called_once_with(
        Bucket="test-bucket",
        Prefix="banking-recovery/workflows/",
    )


def test_s3_provider_lists_objects_across_pages():
    client = MagicMock()
    client.list_objects_v2.side_effect = [
        {
            "Contents": [
                {"Key": "banking-recovery/wfdoc-001.json"},
            ],
            "IsTruncated": True,
            "NextContinuationToken": "next-page",
        },
        {
            "Contents": [
                {"Key": "banking-recovery/wfdoc-002.json"},
            ],
            "IsTruncated": False,
        },
    ]

    provider = S3StorageProvider("test-bucket", client=client)

    result = provider.list_objects("banking-recovery")

    assert result == [
        "banking-recovery/wfdoc-001.json",
        "banking-recovery/wfdoc-002.json",
    ]

    assert client.list_objects_v2.call_count == 2
    assert client.list_objects_v2.call_args_list[1].kwargs["ContinuationToken"] == "next-page"


def test_s3_provider_rejects_truncated_object_listing_without_token():
    client = MagicMock()
    client.list_objects_v2.return_value = {
        "Contents": [],
        "IsTruncated": True,
    }

    provider = S3StorageProvider("test-bucket", client=client)

    with pytest.raises(RuntimeError, match="continuation token"):
        provider.list_objects("banking-recovery")


def test_s3_provider_rejects_invalid_object_listing_prefix():
    provider = S3StorageProvider("test-bucket", client=MagicMock())

    with pytest.raises(ValueError, match="traversal"):
        provider.list_objects("../outside")
