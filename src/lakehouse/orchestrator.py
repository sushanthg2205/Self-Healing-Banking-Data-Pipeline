"""End-to-end orchestration for the banking lakehouse."""

import logging
import time
from datetime import UTC, datetime

from src.lakehouse.bronze.ingestion import (
    create_batch_id,
    run_bronze_ingestion,
)
from src.lakehouse.gold.analytics import run_gold_analytics
from src.lakehouse.silver.transformation import run_silver_transformation
from src.storage.factory import create_storage_provider
from src.storage.providers import StorageProvider

logger = logging.getLogger(__name__)


class PipelineExecutionError(RuntimeError):
    """Raised when a lakehouse stage fails."""

    def __init__(self, message: str, summary: dict):
        super().__init__(message)
        self.summary = summary


def _count_stage_rows(stage_name: str, results: list[dict]) -> int:
    """Calculate the output row count for a pipeline stage."""
    if stage_name == "bronze":
        return sum(item.get("row_count", 0) for item in results)

    if stage_name == "silver":
        return sum(item.get("silver_rows", 0) for item in results)

    if stage_name == "gold":
        return sum(item.get("row_count", 0) for item in results)

    return 0


def run_lakehouse_pipeline(
    batch_id: str | None = None,
    storage_provider: StorageProvider | None = None,
) -> dict:
    """Run Bronze, Silver, and Gold with one batch ID and storage provider."""
    current_batch_id = batch_id or create_batch_id()
    provider = storage_provider if storage_provider is not None else create_storage_provider()
    pipeline_started = time.perf_counter()

    summary = {
        "pipeline_name": "self-healing-banking-lakehouse",
        "batch_id": current_batch_id,
        "status": "running",
        "started_at": datetime.now(UTC).isoformat(),
        "completed_at": None,
        "duration_seconds": None,
        "stages": {},
        "total_output_rows": 0,
        "error": None,
    }

    stages = [
        ("bronze", run_bronze_ingestion),
        ("silver", run_silver_transformation),
        ("gold", run_gold_analytics),
    ]

    logger.info(
        "Starting lakehouse pipeline: batch=%s, provider=%s",
        current_batch_id,
        type(provider).__name__,
    )

    for stage_name, stage_function in stages:
        stage_started = time.perf_counter()

        stage_summary = {
            "status": "running",
            "started_at": datetime.now(UTC).isoformat(),
            "completed_at": None,
            "duration_seconds": None,
            "output_rows": 0,
            "output_tables_or_datasets": 0,
            "error": None,
        }

        summary["stages"][stage_name] = stage_summary

        logger.info("Starting stage: %s", stage_name)

        try:
            results = stage_function(
                batch_id=current_batch_id,
                storage_provider=provider,
            )
            output_rows = _count_stage_rows(stage_name, results)

            stage_summary.update(
                {
                    "status": "success",
                    "completed_at": datetime.now(UTC).isoformat(),
                    "duration_seconds": round(time.perf_counter() - stage_started, 3),
                    "output_rows": output_rows,
                    "output_tables_or_datasets": len(results),
                }
            )

            summary["total_output_rows"] += output_rows

            logger.info(
                "Stage completed: %s, rows=%s",
                stage_name,
                output_rows,
            )

        except Exception as exc:
            stage_summary.update(
                {
                    "status": "failed",
                    "completed_at": datetime.now(UTC).isoformat(),
                    "duration_seconds": round(time.perf_counter() - stage_started, 3),
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )

            summary.update(
                {
                    "status": "failed",
                    "completed_at": datetime.now(UTC).isoformat(),
                    "duration_seconds": round(time.perf_counter() - pipeline_started, 3),
                    "error": stage_summary["error"],
                }
            )

            logger.exception("Pipeline failed at stage: %s", stage_name)

            raise PipelineExecutionError(
                f"Pipeline failed during {stage_name}: {exc}",
                summary,
            ) from exc

    summary.update(
        {
            "status": "success",
            "completed_at": datetime.now(UTC).isoformat(),
            "duration_seconds": round(time.perf_counter() - pipeline_started, 3),
        }
    )

    print("\nEND-TO-END LAKEHOUSE PIPELINE SUMMARY")
    print("=" * 78)
    print(f"Batch ID: {current_batch_id}")
    print(f"Status: {summary['status'].upper()}")
    print("-" * 78)

    for stage_name, stage in summary["stages"].items():
        print(
            f"{stage_name.upper():<12}"
            f" Status={stage['status']:<8}"
            f" Outputs={stage['output_tables_or_datasets']:>4}"
            f" Rows={stage['output_rows']:>12,}"
            f" Duration={stage['duration_seconds']:>8.3f}s"
        )

    print("-" * 78)
    print(f"Total output rows across layers: {summary['total_output_rows']:,}")
    print(f"Total duration: {summary['duration_seconds']:.3f} seconds")
    print("=" * 78)
    print("LAKEHOUSE PIPELINE COMPLETED SUCCESSFULLY")

    return summary


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )

    try:
        run_lakehouse_pipeline()
    except PipelineExecutionError as exc:
        print("\nLAKEHOUSE PIPELINE FAILED")
        print(f"Reason: {exc}")
        raise SystemExit(1) from exc
