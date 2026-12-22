"""Generate repair proposals from the latest banking investigation report."""

import argparse
import logging
from pathlib import Path

from config.logging_config import configure_logging
from config.settings import RECOVERY_DATA_DIR
from src.code_repair.patch_generator import RepairProposalGenerator


def find_latest_report(report_dir: Path) -> Path:
    """Find the most recently modified investigation report."""
    reports = sorted(
        report_dir.glob("*.json"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )

    if not reports:
        raise FileNotFoundError(f"No investigation reports found in: {report_dir}")

    return reports[0]


def main() -> None:
    """Run repair proposal generation."""
    parser = argparse.ArgumentParser(
        description="Generate controlled banking code repair proposals."
    )
    parser.add_argument(
        "--report-path",
        type=Path,
        default=None,
        help="Optional path to a specific investigation report.",
    )
    args = parser.parse_args()

    configure_logging()
    logger = logging.getLogger(__name__)

    investigation_dir = RECOVERY_DATA_DIR / "investigations"
    report_path = args.report_path or find_latest_report(investigation_dir)

    generator = RepairProposalGenerator()

    proposals, output_path = generator.generate_from_report(report_path)

    print("\n" + "=" * 65)
    print("BANKING CODE REPAIR PROPOSAL GENERATION")
    print("=" * 65)
    print(f"Investigation report : {report_path}")
    print(f"Total proposals      : {len(proposals)}")
    print(f"Output file          : {output_path}")
    print("Approval required    : YES")
    print("Source files modified: NO")
    print("\nPROPOSAL SUMMARY")
    print("-" * 65)

    for proposal in proposals:
        print(
            f"{proposal.repair_id} | "
            f"{proposal.rule_id} | "
            f"{proposal.dataset_name} | "
            f"{proposal.risk_level} | "
            f"{proposal.status.value}"
        )

    print("=" * 65)
    print("REPAIR PROPOSALS GENERATED SUCCESSFULLY")
    print("No source code was modified or executed.")
    print("=" * 65)

    logger.info("Generated %s repair proposals.", len(proposals))


if __name__ == "__main__":
    main()
