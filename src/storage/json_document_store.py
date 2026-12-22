"""JSON document storage backed by the existing S3 storage provider."""

import re
from typing import Any

from src.storage.providers import S3StorageProvider


class S3JsonDocumentStore:
    """Store complete JSON documents in an S3 bucket under a controlled prefix."""

    def __init__(
        self,
        storage_provider: S3StorageProvider,
        prefix: str = "banking-recovery",
    ) -> None:
        if not isinstance(storage_provider, S3StorageProvider):
            raise TypeError("storage_provider must be an S3StorageProvider.")

        normalized_prefix = S3StorageProvider._prefix(prefix).rstrip("/")

        self.storage_provider = storage_provider
        self.prefix = normalized_prefix

    @staticmethod
    def _validate_document_id(document_id: str) -> str:
        """Validate a single path-safe document identifier."""
        if not isinstance(document_id, str):
            raise TypeError("document_id must be a string.")

        value = document_id.strip()

        if value in {"", ".", ".."}:
            raise ValueError("document_id must not be empty or a traversal segment.")

        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", value):
            raise ValueError(
                "document_id may contain only letters, numbers, dots, underscores, "
                "and hyphens, and must be at most 128 characters."
            )

        return value

    def _key(self, document_id: str) -> str:
        """Build a safe bucket-relative JSON object key."""
        normalized_id = self._validate_document_id(document_id)
        key = f"{self.prefix}/{normalized_id}.json"
        return S3StorageProvider._key(key)

    def save(self, document_id: str, document: dict[str, Any]) -> str:
        """Write a JSON document and return its bucket-relative S3 key."""
        if not isinstance(document, dict):
            raise TypeError("document must be a dictionary.")

        key = self._key(document_id)
        self.storage_provider.write_json(document, key)
        return key

    def get(self, document_id: str) -> dict[str, Any]:
        """Read a JSON document by its identifier."""
        key = self._key(document_id)
        return self.storage_provider.read_json(key)

    def exists(self, document_id: str) -> bool:
        """Check whether a JSON document exists."""
        key = self._key(document_id)
        return self.storage_provider.exists(key)

    def list_document_keys(self) -> list[str]:
        """List every raw S3 object key under this document-store prefix.

        Unlike list_document_ids(), this method deliberately does not filter
        malformed IDs, nested objects, or non-JSON objects. Reconciliation
        needs visibility into these objects.
        """
        prefix = f"{self.prefix}/"
        keys = self.storage_provider.list_objects(prefix)

        return sorted(set(keys))

    def list_document_ids(self) -> list[str]:
        """List valid JSON document IDs stored directly under this prefix."""
        prefix = f"{self.prefix}/"
        document_ids = []

        for key in self.list_document_keys():
            relative_key = key[len(prefix) :]

            # Only direct JSON documents belong to this document store.
            if "/" in relative_key or not relative_key.endswith(".json"):
                continue

            document_id = relative_key[:-5]

            try:
                normalized_id = self._validate_document_id(document_id)
            except (TypeError, ValueError):
                continue

            document_ids.append(normalized_id)

        return sorted(set(document_ids))

    def delete(self, document_id: str) -> bool:
        """Delete a JSON document, returning whether it existed."""
        key = self._key(document_id)

        if not self.storage_provider.exists(key):
            return False

        self.storage_provider.client.delete_object(
            Bucket=self.storage_provider.bucket_name,
            Key=key,
        )
        return True
