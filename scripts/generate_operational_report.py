"""CLI for generating an operational monitoring report."""

import argparse
import json
import logging
from pathlib import Path

from src.monitoring.operational_report import OperationalMonitoringReport


def build_parser() -> argparse.ArgumentParser:
    """Build command-line arguments."""
    parser = argparse.ArgumentParser(
        description="Generate a consolidated banking operations report."
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional output JSON path.",
    )
    return parser


def main() -> None:
    """Generate and display an operational monitoring report."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    args = build_parser().parse_args()

    generator = OperationalMonitoringReport()
    report = generator.generate_report(output_path=args.output)

    print("\n" + "=" * 65)
    print("OPERATIONAL MONITORING REPORT")
    print("=" * 65)
    print("Report ID:", report["report_id"])
    print("Generated at:", report["generated_at"])
    print("\nSUMMARY")
    print("-" * 65)

    for name, value in report["summary"].items():
        print(f"{name.replace('_', ' ').title():38} {value:>10}")

    print("\nRECORD BREAKDOWN")
    print("-" * 65)

    for source, count in report["source_counts"].items():
        print(f"{source.title():38} {count:>10}")

    print("\nMETRIC AGGREGATES")
    print("-" * 65)

    if report["metrics"]["aggregates"]:
        print(
            json.dumps(
                report["metrics"]["aggregates"],
                indent=2,
            )
        )
    else:
        print("No metric points recorded.")

    print("\nReport saved to:")
    print(report["output_path"])


if __name__ == "__main__":
    main()
