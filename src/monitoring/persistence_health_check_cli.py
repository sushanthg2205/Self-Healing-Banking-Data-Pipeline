"""Command-line interface for persistence health checks."""

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from src.monitoring.persistence_health_check_report import (
    PersistenceHealthCheckReportError,
    PersistenceHealthCheckReportRunner,
)

EXIT_CODES = {
    "CLEAN": 0,
    "ISSUES_FOUND": 1,
    "RECONCILIATION_ERROR": 2,
}


def build_parser() -> argparse.ArgumentParser:
    """Build command-line arguments."""
    parser = argparse.ArgumentParser(
        description=(
            "Run read-only reconciliation of workflow and repair "
            "DynamoDB metadata against S3 documents."
        )
    )

    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Directory for timestamped JSON health-check reports.",
    )

    return parser


def main(
    argv: Sequence[str] | None = None,
    runner: PersistenceHealthCheckReportRunner | None = None,
) -> int:
    """Execute a health check and return a process exit code."""
    args = build_parser().parse_args(argv)

    try:
        report_runner = (
            runner
            if runner is not None
            else PersistenceHealthCheckReportRunner(
                output_dir=args.output_dir,
            )
        )

        result = report_runner.run_and_save()
        status = result.get("status")

        if status not in EXIT_CODES:
            raise PersistenceHealthCheckReportError(
                f"Health check returned an unsupported status: {status!r}"
            )

        print(
            json.dumps(
                {
                    "report_id": result["report_id"],
                    "status": status,
                    "read_only": result.get("read_only"),
                    "summary": result.get("summary", {}),
                    "output_path": result.get("output_path"),
                },
                indent=2,
                ensure_ascii=False,
            )
        )

        return EXIT_CODES[status]

    except PersistenceHealthCheckReportError as error:
        print(f"HEALTH CHECK FAILED: {error}", file=sys.stderr)
        return 3
    except Exception as error:
        print(
            f"UNEXPECTED HEALTH CHECK ERROR: {type(error).__name__}: {error}",
            file=sys.stderr,
        )
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
