"""Validate events submitted to the banking recovery Lambda handler."""

from typing import Any


class RecoveryEventValidationError(ValueError):
    """Raised when a recovery event is invalid."""


class RecoveryEventValidator:
    """Validate and normalize supported recovery events."""

    ACTIONS = {
        "approve_repair",
        "execute_approved_repairs",
    }

    REQUIRED_FIELDS = {
        "approve_repair": {
            "request_id",
            "action",
            "workflow_id",
            "repair_id",
            "actor",
            "reason",
        },
        "execute_approved_repairs": {
            "request_id",
            "action",
            "workflow_id",
            "actor",
        },
    }

    MAX_FIELD_LENGTH = 500

    @classmethod
    def validate(cls, event: Any) -> dict[str, str]:
        """Validate an event and return its normalized fields."""
        if not isinstance(event, dict):
            raise RecoveryEventValidationError("Recovery event must be a dictionary.")

        action = event.get("action")

        if not isinstance(action, str) or action not in cls.ACTIONS:
            raise RecoveryEventValidationError(f"Unsupported recovery action: {action!r}.")

        required_fields = cls.REQUIRED_FIELDS[action]
        missing_fields = required_fields - event.keys()

        if missing_fields:
            raise RecoveryEventValidationError(
                f"Missing required fields: {sorted(missing_fields)}."
            )

        normalized = {}

        for field in required_fields:
            value = event.get(field)

            if not isinstance(value, str):
                raise RecoveryEventValidationError(f"Field {field!r} must be a string.")

            value = value.strip()

            if not value:
                raise RecoveryEventValidationError(f"Field {field!r} must not be empty.")

            if len(value) > cls.MAX_FIELD_LENGTH:
                raise RecoveryEventValidationError(
                    f"Field {field!r} exceeds {cls.MAX_FIELD_LENGTH} characters."
                )

            normalized[field] = value

        return normalized
