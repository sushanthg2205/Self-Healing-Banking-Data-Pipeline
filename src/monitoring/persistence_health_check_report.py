"""Generate and persist timestamped persistence health-check reports."""

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from config.settings import RECOVERY_DATA_DIR
from src.monitoring.persistence_health_check import (
    PersistenceHealthCheckService,
)


class PersistenceHealthCheckReportError(RuntimeError):
    """Raised when a health-check report cannot be generated or saved."""


class PersistenceHealthCheckReportRunner:
    """Run persistence health checks and save timestamped JSON reports."""

    def __init__(
        self,
        service: PersistenceHealthCheckService | None = None,
        output_dir: str | Path | None = None,
    ) -> None:
        self.service = service if service is not None else PersistenceHealthCheckService()
        self.output_dir = (
            Path(output_dir)
            if output_dir is not None
            else RECOVERY_DATA_DIR / "monitoring" / "persistence_health_checks"
        )

    def run_and_save(self) -> dict[str, Any]:
        """Run reconciliation and atomically persist its combined report."""
        try:
            report = self.service.run()

            if not isinstance(report, dict):
                raise PersistenceHealthCheckReportError(
                    "Health-check service returned an invalid report."
                )

            report_id = report.get("report_id")
            if not isinstance(report_id, str) or not report_id.strip():
                raise PersistenceHealthCheckReportError(
                    "Health-check report has an invalid report_id."
                )

            timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
            destination = self.output_dir / f"persistence_health_{timestamp}_{report_id}.json"
            self.output_dir.mkdir(parents=True, exist_ok=True)

            temporary_path = destination.with_suffix(".json.tmp")

            try:
                with temporary_path.open("w", encoding="utf-8") as file:
                    json.dump(
                        report,
                        file,
                        indent=2,
                        ensure_ascii=False,
                        allow_nan=False,
                    )
                    file.write("\n")
                    file.flush()
                    os.fsync(file.fileno())

                temporary_path.replace(destination)
            finally:
                if temporary_path.exists():
                    temporary_path.unlink()

            result = dict(report)
            result["output_path"] = str(destination.resolve())
            return result

        except PersistenceHealthCheckReportError:
            raise
        except Exception as error:
            raise PersistenceHealthCheckReportError(
                f"Failed to generate or save persistence health-check report: "
                f"{type(error).__name__}: {error}"
            ) from error
