"""AWS SNS notification provider for banking operations."""

import json
import re
from typing import Any

from src.monitoring.notification_service import Notification


class SNSNotificationError(RuntimeError):
    """Raised when an AWS SNS notification cannot be published."""


class SNSNotificationProvider:
    """Publish operational notifications to an Amazon SNS topic."""

    TOPIC_ARN_PATTERN = re.compile(
        r"arn:(?:aws|aws-us-gov|aws-cn):sns:"
        r"[a-z0-9-]+:\d{12}:[A-Za-z0-9_.-]{1,256}"
    )

    def __init__(
        self,
        topic_arn: str,
        sns_client: Any,
    ) -> None:
        if not isinstance(topic_arn, str) or not self.TOPIC_ARN_PATTERN.fullmatch(
            topic_arn.strip()
        ):
            raise ValueError("topic_arn must be a valid Amazon SNS topic ARN.")

        if sns_client is None or not callable(getattr(sns_client, "publish", None)):
            raise TypeError("sns_client must provide a callable publish method.")

        self.topic_arn = topic_arn.strip()
        self.sns_client = sns_client

    @staticmethod
    def _message_payload(notification: Notification) -> str:
        """Build a structured JSON message for SNS subscribers."""
        payload = {
            "notification_id": notification.notification_id,
            "notification_type": notification.notification_type,
            "recipient": notification.recipient,
            "subject": notification.subject,
            "message": notification.message,
            "severity": notification.severity.value,
            "metadata": notification.metadata,
            "created_at": notification.created_at.isoformat(),
        }

        try:
            return json.dumps(
                payload,
                ensure_ascii=False,
                sort_keys=True,
                allow_nan=False,
            )
        except (TypeError, ValueError) as error:
            raise SNSNotificationError(
                "Notification contains metadata that cannot be serialized to JSON."
            ) from error

    def send(self, notification: Notification) -> dict[str, Any]:
        """Publish one notification to the configured SNS topic."""
        if not isinstance(notification, Notification):
            raise TypeError("notification must be a Notification instance.")

        message = self._message_payload(notification)

        subject = notification.subject.strip()[:100]

        try:
            response = self.sns_client.publish(
                TopicArn=self.topic_arn,
                Message=message,
                Subject=subject,
                MessageAttributes={
                    "notification_type": {
                        "DataType": "String",
                        "StringValue": notification.notification_type,
                    },
                    "severity": {
                        "DataType": "String",
                        "StringValue": notification.severity.value,
                    },
                    "notification_id": {
                        "DataType": "String",
                        "StringValue": notification.notification_id,
                    },
                },
            )
        except Exception as error:
            raise SNSNotificationError(
                f"Amazon SNS failed to publish notification {notification.notification_id}."
            ) from error

        if not isinstance(response, dict):
            raise SNSNotificationError("Amazon SNS returned an invalid response.")

        message_id = response.get("MessageId")

        if not isinstance(message_id, str) or not message_id.strip():
            raise SNSNotificationError("Amazon SNS response did not contain a valid MessageId.")

        return {
            "notification_id": notification.notification_id,
            "provider": "aws_sns",
            "status": "ACCEPTED",
            "accepted": True,
            "delivered": False,
            "message_id": message_id,
            "topic_arn": self.topic_arn,
            "message": "Amazon SNS accepted the notification for publishing.",
        }
