"""Collect, persist, filter, and aggregate operational metrics."""

import json
import math
import threading
from pathlib import Path
from typing import Any

from config.settings import RECOVERY_DATA_DIR
from src.monitoring.models import MetricPoint


class MetricsCollector:
    """Persist operational metrics as JSON Lines."""

    def __init__(self, metrics_path: Path | str | None = None) -> None:
        self.metrics_path = Path(
            metrics_path
            if metrics_path is not None
            else RECOVERY_DATA_DIR / "monitoring" / "metrics.jsonl"
        )
        self.metrics_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def record_metric(self, metric: MetricPoint) -> dict[str, Any]:
        """Persist an existing MetricPoint."""
        if not isinstance(metric, MetricPoint):
            raise TypeError("metric must be a MetricPoint instance.")

        record = metric.to_dict()
        serialized = json.dumps(
            record,
            ensure_ascii=False,
            sort_keys=True,
            allow_nan=False,
        )

        with self._lock:
            with self.metrics_path.open("a", encoding="utf-8") as file:
                file.write(serialized + "\n")
                file.flush()

        return record

    def record(
        self,
        metric_name: str,
        value: int | float,
        unit: str = "count",
        dimensions: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Create and persist a metric point."""
        metric = MetricPoint(
            metric_name=metric_name,
            value=value,
            unit=unit,
            dimensions=dimensions if dimensions is not None else {},
        )
        return self.record_metric(metric)

    def read_metrics(
        self,
        metric_name: str | None = None,
        dimensions: dict[str, str] | None = None,
    ) -> list[dict[str, Any]]:
        """Read metrics with optional name and dimension filters."""
        if metric_name is not None and (
            not isinstance(metric_name, str) or not metric_name.strip()
        ):
            raise ValueError("metric_name must be a non-empty string.")

        if dimensions is not None:
            if not isinstance(dimensions, dict):
                raise ValueError("dimensions must be a dictionary.")

            if any(
                not isinstance(key, str)
                or not key.strip()
                or not isinstance(value, str)
                or not value.strip()
                for key, value in dimensions.items()
            ):
                raise ValueError("Dimension keys and values must be non-empty strings.")

        if not self.metrics_path.exists():
            return []

        records = []

        with self._lock:
            with self.metrics_path.open("r", encoding="utf-8") as file:
                for line_number, line in enumerate(file, start=1):
                    if not line.strip():
                        continue

                    try:
                        record = json.loads(line)
                    except json.JSONDecodeError as error:
                        raise ValueError(f"Invalid metrics JSON at line {line_number}.") from error

                    if metric_name and record.get("metric_name") != metric_name:
                        continue

                    if dimensions and any(
                        record.get("dimensions", {}).get(key) != value
                        for key, value in dimensions.items()
                    ):
                        continue

                    records.append(record)

        return records

    def aggregate_metric(
        self,
        metric_name: str,
        dimensions: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Calculate summary statistics for one metric and dimension filter."""
        records = self.read_metrics(
            metric_name=metric_name,
            dimensions=dimensions,
        )

        if not records:
            raise ValueError(f"No records found for metric '{metric_name}'.")

        units = {record["unit"] for record in records}
        if len(units) != 1:
            raise ValueError(
                "Cannot aggregate metrics with different units. "
                "Filter the records to a single unit."
            )

        dimension_sets = {
            json.dumps(record.get("dimensions", {}), sort_keys=True) for record in records
        }
        if len(dimension_sets) != 1:
            raise ValueError(
                "Cannot aggregate different dimension groups together. "
                "Provide dimensions that identify one group."
            )

        values = [float(record["value"]) for record in records]
        total = math.fsum(values)

        return {
            "metric_name": metric_name,
            "unit": next(iter(units)),
            "dimensions": records[0].get("dimensions", {}),
            "count": len(values),
            "sum": total,
            "average": total / len(values),
            "minimum": min(values),
            "maximum": max(values),
        }

    def count(self) -> int:
        """Return the number of stored metric records."""
        return len(self.read_metrics())
