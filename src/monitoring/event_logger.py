"""Structured JSONL event logger for pipeline operations."""

import json
import logging
import threading
from pathlib import Path
from typing import Any

from config.settings import RECOVERY_DATA_DIR
from src.monitoring.models import OperationalEvent


class OperationalEventLogger:
    """Persist structured operational events as JSON Lines."""

    def __init__(
        self,
        log_path: Path | str | None = None,
    ) -> None:
        self.log_path = Path(
            log_path
            if log_path is not None
            else RECOVERY_DATA_DIR / "monitoring" / "operational_events.jsonl"
        )
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._logger = logging.getLogger("banking.operational")

    def log_event(self, event: OperationalEvent) -> dict[str, Any]:
        """Persist one event and emit it to the standard logging system."""
        if not isinstance(event, OperationalEvent):
            raise TypeError("event must be an OperationalEvent instance.")

        record = event.to_dict()
        serialized = json.dumps(
            record,
            ensure_ascii=False,
            sort_keys=True,
            default=str,
        )

        with self._lock:
            with self.log_path.open("a", encoding="utf-8") as file:
                file.write(serialized + "\n")
                file.flush()

        log_method = {
            "INFO": self._logger.info,
            "WARNING": self._logger.warning,
            "ERROR": self._logger.error,
            "CRITICAL": self._logger.critical,
        }[event.severity.value]

        log_method(
            "%s | %s | %s",
            event.event_type,
            event.component,
            event.message,
        )

        return record

    def log(
        self,
        event_type: str,
        component: str,
        message: str,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Create and persist an operational event."""
        event = OperationalEvent(
            event_type=event_type,
            component=component,
            message=message,
            **kwargs,
        )
        return self.log_event(event)

    def read_events(
        self,
        event_type: str | None = None,
        workflow_id: str | None = None,
        batch_id: str | None = None,
        severity: str | None = None,
    ) -> list[dict[str, Any]]:
        """Read persisted events with optional filters."""
        if severity is not None:
            allowed_severities = {"INFO", "WARNING", "ERROR", "CRITICAL"}
            if severity not in allowed_severities:
                raise ValueError("Unsupported event severity.")

        if not self.log_path.exists():
            return []

        records = []

        with self._lock:
            with self.log_path.open("r", encoding="utf-8") as file:
                for line_number, line in enumerate(file, start=1):
                    if not line.strip():
                        continue

                    try:
                        record = json.loads(line)
                    except json.JSONDecodeError as error:
                        raise ValueError(
                            f"Invalid event log JSON at line {line_number}."
                        ) from error

                    if event_type and record.get("event_type") != event_type:
                        continue
                    if workflow_id and record.get("workflow_id") != workflow_id:
                        continue
                    if batch_id and record.get("batch_id") != batch_id:
                        continue
                    if severity and record.get("severity") != severity:
                        continue

                    records.append(record)

        return records

    def count(self) -> int:
        """Return the number of persisted events."""
        return len(self.read_events())
