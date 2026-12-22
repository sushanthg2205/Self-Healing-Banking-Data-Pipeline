"""CLI entry point for lakehouse catalog registration."""

import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config.logging_config import configure_logging  # noqa: E402
from src.lakehouse.catalog_registration import register_lakehouse_catalog  # noqa: E402


def main() -> int:
    configure_logging()

    report = register_lakehouse_catalog()

    print("\nLAKEHOUSE CATALOG REGISTRATION")
    print("=" * 78)
    print(f"Database: {report['database_name']}")
    print(f"Batch ID: {report['batch_id']}")
    print(f"Expected tables: {report['expected_tables']}")
    print(f"Registered tables: {report['registered_tables']}")
    print(f"Failed tables: {report['failed_tables']}")
    print(f"Status: {report['status']}")
    print("-" * 78)

    for item in report["registrations"]:
        print(
            f"{item['layer']:<8} "
            f"{item['table_name']:<35} "
            f"rows={item['row_count']:>10,} "
            f"columns={item['column_count']:>3}"
        )

    if report["failures"]:
        print("\nFAILURES")
        for failure in report["failures"]:
            print(f"{failure['table_name']}: {failure['error']}")

    print("=" * 78)

    output_directory = PROJECT_ROOT / "data" / "catalog" / "reports"
    output_directory.mkdir(parents=True, exist_ok=True)

    report_path = output_directory / f"catalog_registration_{report['batch_id']}.json"
    report_path.write_text(
        json.dumps(report, indent=4, allow_nan=False),
        encoding="utf-8",
    )

    print(f"Registration report: {report_path}")

    return 0 if report["status"] == "SUCCESS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
