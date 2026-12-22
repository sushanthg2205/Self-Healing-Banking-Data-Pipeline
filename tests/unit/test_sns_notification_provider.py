"""Unit tests for the AWS SNS notification provider."""

import json
from unittest.mock import MagicMock

import pytest

from src.monitoring.models import EventSeverity
from src.monitoring.notification_service import Notification
from src.monitoring.sns_provider import (
    SNSNotificationError,
    SNSNotificationProvider,
)

VALID_TOPIC_ARN = "arn:aws:sns:ap-south-1:123456789012:banking-alerts"


@pytest.fixture
def sns_client():
    """Return a mocked SNS client."""
    client = MagicMock()
    client.publish.return_value = {"MessageId": "sns-message-001"}
    return client


@pytest.fixture
def notification():
    """Return a sample critical banking notification."""
    return Notification(
        notification_type="CRITICAL_INCIDENT",
        recipient="banking-operations",
        subject="Critical banking data incident",
        message="Invalid customer branch reference detected.",
        severity=EventSeverity.CRITICAL,
        metadata={
            "incident_id": "INC-001",
            "dataset_name": "customers",
            "rule_id": "CU004",
        },
    )


@pytest.fixture
def provider(sns_client):
    """Return an SNS provider with a mocked client."""
    return SNSNotificationProvider(
        topic_arn=VALID_TOPIC_ARN,
        sns_client=sns_client,
    )


def test_successful_publish_returns_accepted_response(provider):
    result = provider.send(
        Notification(
            notification_type="INCIDENT",
            recipient="operations",
            subject="Incident detected",
            message="A banking incident occurred.",
        )
    )

    assert result["provider"] == "aws_sns"
    assert result["status"] == "ACCEPTED"
    assert result["accepted"] is True
    assert result["delivered"] is False
    assert result["message_id"] == "sns-message-001"
    assert result["topic_arn"] == VALID_TOPIC_ARN


def test_publish_uses_configured_topic_and_notification_subject(
    provider,
    sns_client,
    notification,
):
    provider.send(notification)

    arguments = sns_client.publish.call_args.kwargs

    assert arguments["TopicArn"] == VALID_TOPIC_ARN
    assert arguments["Subject"] == notification.subject
    assert arguments["Message"]


def test_publish_message_contains_structured_notification_data(
    provider,
    sns_client,
    notification,
):
    provider.send(notification)

    message = json.loads(sns_client.publish.call_args.kwargs["Message"])

    assert message["notification_id"] == notification.notification_id
    assert message["notification_type"] == "CRITICAL_INCIDENT"
    assert message["severity"] == "CRITICAL"
    assert message["metadata"]["incident_id"] == "INC-001"
    assert message["recipient"] == "banking-operations"


def test_publish_includes_message_attributes(
    provider,
    sns_client,
    notification,
):
    provider.send(notification)

    attributes = sns_client.publish.call_args.kwargs["MessageAttributes"]

    assert attributes["notification_type"]["StringValue"] == "CRITICAL_INCIDENT"
    assert attributes["severity"]["StringValue"] == "CRITICAL"
    assert attributes["notification_id"]["StringValue"] == notification.notification_id


def test_publish_truncates_subject_to_sns_limit(provider, sns_client):
    notification = Notification(
        notification_type="INCIDENT",
        recipient="operations",
        subject="A" * 150,
        message="Test notification.",
    )

    provider.send(notification)

    subject = sns_client.publish.call_args.kwargs["Subject"]

    assert len(subject) == 100


def test_invalid_topic_arn_is_rejected(sns_client):
    with pytest.raises(ValueError, match="topic_arn"):
        SNSNotificationProvider(
            topic_arn="invalid-topic-arn",
            sns_client=sns_client,
        )


def test_empty_topic_arn_is_rejected(sns_client):
    with pytest.raises(ValueError, match="topic_arn"):
        SNSNotificationProvider(
            topic_arn=" ",
            sns_client=sns_client,
        )


def test_missing_sns_client_is_rejected():
    with pytest.raises(TypeError, match="sns_client"):
        SNSNotificationProvider(
            topic_arn=VALID_TOPIC_ARN,
            sns_client=None,
        )


def test_client_without_publish_method_is_rejected():
    with pytest.raises(TypeError, match="publish"):
        SNSNotificationProvider(
            topic_arn=VALID_TOPIC_ARN,
            sns_client=object(),
        )


def test_invalid_notification_object_is_rejected(provider):
    with pytest.raises(TypeError, match="Notification"):
        provider.send({"notification_type": "INCIDENT"})


def test_sns_client_error_is_wrapped(provider, sns_client, notification):
    sns_client.publish.side_effect = RuntimeError("SNS service unavailable")

    with pytest.raises(SNSNotificationError, match="failed to publish"):
        provider.send(notification)


def test_sns_client_error_preserves_original_exception(
    provider,
    sns_client,
    notification,
):
    original_error = RuntimeError("Access denied")
    sns_client.publish.side_effect = original_error

    with pytest.raises(SNSNotificationError) as error:
        provider.send(notification)

    assert error.value.__cause__ is original_error


def test_missing_message_id_is_rejected(
    provider,
    sns_client,
    notification,
):
    sns_client.publish.return_value = {}

    with pytest.raises(SNSNotificationError, match="MessageId"):
        provider.send(notification)


def test_empty_message_id_is_rejected(
    provider,
    sns_client,
    notification,
):
    sns_client.publish.return_value = {"MessageId": " "}

    with pytest.raises(SNSNotificationError, match="MessageId"):
        provider.send(notification)


def test_invalid_sns_response_type_is_rejected(
    provider,
    sns_client,
    notification,
):
    sns_client.publish.return_value = "invalid-response"

    with pytest.raises(SNSNotificationError, match="invalid response"):
        provider.send(notification)


def test_non_json_serializable_metadata_is_rejected(
    provider,
    sns_client,
):
    notification = Notification(
        notification_type="INCIDENT",
        recipient="operations",
        subject="Incident",
        message="Test.",
        metadata={"invalid_value": object()},
    )

    with pytest.raises(SNSNotificationError, match="serialized to JSON"):
        provider.send(notification)

    sns_client.publish.assert_not_called()


def test_nan_metadata_is_rejected(provider, sns_client):
    notification = Notification(
        notification_type="INCIDENT",
        recipient="operations",
        subject="Incident",
        message="Test.",
        metadata={"invalid_number": float("nan")},
    )

    with pytest.raises(SNSNotificationError, match="serialized to JSON"):
        provider.send(notification)

    sns_client.publish.assert_not_called()


def test_successful_publish_calls_sns_exactly_once(
    provider,
    sns_client,
    notification,
):
    provider.send(notification)

    sns_client.publish.assert_called_once()
