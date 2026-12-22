"""Validate authenticated human approval callback events."""

import json
from typing import Any


class ApprovalEventValidationError(ValueError):
    """Raised when an approval callback event is invalid."""


class ApprovalEventValidator:
    """Validate API Gateway JWT-authorized approval decisions."""

    REQUIRED_GROUP = "banking_recovery_approver"
    MAX_FIELD_LENGTH = 500
    VALID_DECISIONS = {"APPROVED", "REJECTED"}

    @classmethod
    def validate(cls, event: Any) -> dict[str, str]:
        """Validate the request and extract the authenticated reviewer."""
        if not isinstance(event, dict):
            raise ApprovalEventValidationError("Approval event must be a dictionary.")

        request_context = event.get("requestContext")

        if not isinstance(request_context, dict):
            raise ApprovalEventValidationError("Authenticated request context is required.")

        authorizer = request_context.get("authorizer")

        if not isinstance(authorizer, dict):
            raise ApprovalEventValidationError("JWT authorizer information is required.")

        jwt = authorizer.get("jwt")

        if not isinstance(jwt, dict):
            raise ApprovalEventValidationError("JWT claims are missing.")

        claims = jwt.get("claims")

        if not isinstance(claims, dict):
            raise ApprovalEventValidationError("JWT claims must be a dictionary.")

        actor = claims.get("sub")

        if not isinstance(actor, str) or not actor.strip():
            raise ApprovalEventValidationError("Authenticated reviewer identity is missing.")

        groups = claims.get("cognito:groups", claims.get("groups", []))

        if isinstance(groups, str):
            groups = [group.strip() for group in groups.split(",")]

        if not isinstance(groups, list) or cls.REQUIRED_GROUP not in groups:
            raise ApprovalEventValidationError(
                "Reviewer is not authorized to approve banking repairs."
            )

        body = event.get("body")

        if isinstance(body, str):
            try:
                body = json.loads(body)
            except json.JSONDecodeError as error:
                raise ApprovalEventValidationError(
                    "Request body must contain valid JSON."
                ) from error

        if not isinstance(body, dict):
            raise ApprovalEventValidationError("Request body must be a JSON object.")

        normalized = {}

        for field in ("workflow_id", "repair_id", "decision", "reason"):
            value = body.get(field)

            if not isinstance(value, str):
                raise ApprovalEventValidationError(f"Field {field!r} must be a string.")

            value = value.strip()

            if not value:
                raise ApprovalEventValidationError(f"Field {field!r} must not be empty.")

            if len(value) > cls.MAX_FIELD_LENGTH:
                raise ApprovalEventValidationError(
                    f"Field {field!r} exceeds {cls.MAX_FIELD_LENGTH} characters."
                )

            normalized[field] = value

        decision = normalized["decision"].upper()

        if decision not in cls.VALID_DECISIONS:
            raise ApprovalEventValidationError("Decision must be APPROVED or REJECTED.")

        normalized["decision"] = decision
        normalized["actor"] = actor.strip()

        return normalized
