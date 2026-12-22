"""Local and Amazon S3 storage providers."""

import json
from io import BytesIO
from pathlib import Path
from typing import Any, Protocol

import boto3
import pandas as pd
from botocore.exceptions import ClientError


class StorageProvider(Protocol):
    """Common interface for lakehouse storage backends."""

    def read_parquet(self, path: str | Path) -> pd.DataFrame: ...

    def write_parquet(
        self,
        dataframe: pd.DataFrame,
        path: str | Path,
        compression: str = "zstd",
    ) -> None: ...

    def read_json(self, path: str | Path) -> dict[str, Any]: ...

    def write_json(self, data: dict[str, Any], path: str | Path) -> None: ...

    def exists(self, path: str | Path) -> bool: ...

    def list_directories(self, prefix: str | Path) -> list[str]: ...


class LocalStorageProvider:
    """Store Parquet and JSON files on the local filesystem."""

    def _path(self, path: str | Path) -> Path:
        return Path(path)

    def read_parquet(self, path: str | Path) -> pd.DataFrame:
        source = self._path(path)

        if not source.is_file():
            raise FileNotFoundError(f"Parquet file not found: {source}")

        return pd.read_parquet(source)

    def write_parquet(
        self,
        dataframe: pd.DataFrame,
        path: str | Path,
        compression: str = "zstd",
    ) -> None:
        target = self._path(path)
        target.parent.mkdir(parents=True, exist_ok=True)

        dataframe.to_parquet(
            target,
            index=False,
            compression=compression,
        )

    def read_json(self, path: str | Path) -> dict[str, Any]:
        source = self._path(path)

        if not source.is_file():
            raise FileNotFoundError(f"JSON file not found: {source}")

        with source.open("r", encoding="utf-8") as file:
            result = json.load(file)

        if not isinstance(result, dict):
            raise ValueError(f"Expected a JSON object in: {source}")

        return result

    def write_json(self, data: dict[str, Any], path: str | Path) -> None:
        if not isinstance(data, dict):
            raise TypeError("JSON data must be a dictionary.")

        target = self._path(path)
        target.parent.mkdir(parents=True, exist_ok=True)

        with target.open("w", encoding="utf-8") as file:
            json.dump(data, file, indent=4, allow_nan=False)

    def exists(self, path: str | Path) -> bool:
        return self._path(path).is_file()

    def list_directories(self, prefix: str | Path) -> list[str]:
        """List immediate child directory names under a local directory."""
        directory = self._path(prefix)

        if not directory.exists():
            return []

        if not directory.is_dir():
            raise NotADirectoryError(f"Expected a directory: {directory}")

        return sorted(child.name for child in directory.iterdir() if child.is_dir())


class S3StorageProvider:
    """Store Parquet and JSON objects in an Amazon S3 bucket."""

    def __init__(
        self,
        bucket_name: str,
        region_name: str = "ap-south-1",
        client: Any | None = None,
    ) -> None:
        if not bucket_name or not bucket_name.strip():
            raise ValueError("An S3 bucket name is required.")

        if not region_name or not region_name.strip():
            raise ValueError("An AWS region is required.")

        self.bucket_name = bucket_name.strip()
        self.region_name = region_name.strip()
        self._client = client

    @property
    def client(self) -> Any:
        """Create the boto3 client only when an S3 operation is requested."""
        if self._client is None:
            self._client = boto3.client(
                "s3",
                region_name=self.region_name,
            )

        return self._client

    @staticmethod
    def _validate_bucket_relative_path(path: str | Path, path_type: str) -> str:
        """Convert a path to text and reject URI-style input."""
        value = str(path).strip()

        if not value:
            raise ValueError(f"An S3 {path_type} is required.")

        if "://" in value or value.lower().startswith("s3:"):
            raise ValueError(f"S3 {path_type}s must be bucket-relative, not full URIs.")

        return value

    @classmethod
    def _key(cls, path: str | Path) -> str:
        """Normalize an S3 object key and reject unsafe paths."""
        value = cls._validate_bucket_relative_path(path, "object key")
        key = value.replace("\\", "/").lstrip("/")

        if not key or key.endswith("/"):
            raise ValueError("An S3 object key is required.")

        if any(part in {".", ".."} for part in key.split("/")):
            raise ValueError("S3 object keys must not contain traversal segments.")

        return key

    @classmethod
    def _prefix(cls, path: str | Path) -> str:
        """Normalize an S3 listing prefix and reject unsafe paths."""
        value = str(path).strip()

        if "://" in value or value.lower().startswith("s3:"):
            raise ValueError("S3 listing prefixes must be bucket-relative, not full URIs.")

        prefix = value.replace("\\", "/").strip("/")

        if any(part in {".", ".."} for part in prefix.split("/")):
            raise ValueError("S3 prefixes must not contain traversal segments.")

        return f"{prefix}/" if prefix else ""

    def read_parquet(self, path: str | Path) -> pd.DataFrame:
        key = self._key(path)

        response = self.client.get_object(
            Bucket=self.bucket_name,
            Key=key,
        )

        content = response["Body"].read()
        return pd.read_parquet(BytesIO(content))

    def write_parquet(
        self,
        dataframe: pd.DataFrame,
        path: str | Path,
        compression: str = "zstd",
    ) -> None:
        key = self._key(path)
        buffer = BytesIO()

        dataframe.to_parquet(
            buffer,
            index=False,
            compression=compression,
        )

        self.client.put_object(
            Bucket=self.bucket_name,
            Key=key,
            Body=buffer.getvalue(),
            ContentType="application/vnd.apache.parquet",
        )

    def read_json(self, path: str | Path) -> dict[str, Any]:
        key = self._key(path)

        response = self.client.get_object(
            Bucket=self.bucket_name,
            Key=key,
        )

        content = response["Body"].read()
        result = json.loads(content.decode("utf-8"))

        if not isinstance(result, dict):
            raise ValueError(f"Expected a JSON object in S3 object: {key}")

        return result

    def write_json(self, data: dict[str, Any], path: str | Path) -> None:
        if not isinstance(data, dict):
            raise TypeError("JSON data must be a dictionary.")

        key = self._key(path)
        content = json.dumps(
            data,
            indent=4,
            allow_nan=False,
        ).encode("utf-8")

        self.client.put_object(
            Bucket=self.bucket_name,
            Key=key,
            Body=content,
            ContentType="application/json",
        )

    def exists(self, path: str | Path) -> bool:
        key = self._key(path)

        try:
            self.client.head_object(
                Bucket=self.bucket_name,
                Key=key,
            )
            return True
        except ClientError as error:
            error_code = error.response.get("Error", {}).get("Code", "")

            if error_code in {"404", "NoSuchKey", "NotFound"}:
                return False

            raise

    def list_objects(self, prefix: str | Path) -> list[str]:
        """List all object keys under a prefix using paginated S3 requests."""
        normalized_prefix = self._prefix(prefix)
        object_keys = []
        continuation_token = None

        while True:
            request = {
                "Bucket": self.bucket_name,
                "Prefix": normalized_prefix,
            }

            if continuation_token:
                request["ContinuationToken"] = continuation_token

            response = self.client.list_objects_v2(**request)

            for item in response.get("Contents", []):
                key = item.get("Key")

                if isinstance(key, str) and key.startswith(normalized_prefix):
                    object_keys.append(key)

            if not response.get("IsTruncated", False):
                break

            continuation_token = response.get("NextContinuationToken")

            if not continuation_token:
                raise RuntimeError(
                    "S3 returned a truncated object listing without a continuation token."
                )

        return sorted(object_keys)

    def list_directories(self, prefix: str | Path) -> list[str]:
        """List immediate child prefixes using paginated S3 listing."""
        normalized_prefix = self._prefix(prefix)
        directories = set()
        continuation_token = None

        while True:
            request = {
                "Bucket": self.bucket_name,
                "Prefix": normalized_prefix,
                "Delimiter": "/",
            }

            if continuation_token:
                request["ContinuationToken"] = continuation_token

            response = self.client.list_objects_v2(**request)

            for item in response.get("CommonPrefixes", []):
                child_prefix = item.get("Prefix", "")
                relative_name = child_prefix[len(normalized_prefix) :].rstrip("/")

                if relative_name and "/" not in relative_name:
                    directories.add(relative_name)

            if not response.get("IsTruncated", False):
                break

            continuation_token = response.get("NextContinuationToken")

            if not continuation_token:
                raise RuntimeError("S3 returned a truncated listing without a continuation token.")

        return sorted(directories)
