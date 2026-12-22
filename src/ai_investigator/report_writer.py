"""Write structured banking incident investigation reports."""

import json
from pathlib import Path
from typing import Any
from uuid import uuid4

from config.settings import RECOVERY_DATA_DIR
from src.ai_investigator.models import Investigation


class InvestigationReportWriter:
    """Persist investigation reports as JSON files."""

    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root) if root is not None else RECOVERY_DATA_DIR / "investigations"
        self.root.mkdir(parents=True, exist_ok=True)

    def write_report(
        self,
        investigations: list[Investigation],
        batch_id: str,
    ) -> Path:
        """Write one report containing all investigations for a batch."""
        methods = sorted({investigation.investigation_method for investigation in investigations})

        if not methods:
            investigation_method = "unknown"
        elif len(methods) == 1:
            investigation_method = methods[0]
        else:
            investigation_method = "mixed"

        report: dict[str, Any] = {
            "report_id": f"INV-{uuid4().hex[:12].upper()}",
            "batch_id": batch_id,
            "investigation_method": investigation_method,
            "investigation_methods": methods,
            "total_investigations": len(investigations),
            "severity_counts": {},
            "investigations": [investigation.to_dict() for investigation in investigations],
        }

        for investigation in investigations:
            severity = investigation.severity
            report["severity_counts"][severity] = report["severity_counts"].get(severity, 0) + 1

        report_path = self.root / f"{report['report_id']}.json"
        temporary_path = report_path.with_suffix(".json.tmp")

        try:
            temporary_path.write_text(
                json.dumps(
                    report,
                    indent=2,
                    ensure_ascii=False,
                    allow_nan=False,
                ),
                encoding="utf-8",
            )
            temporary_path.replace(report_path)
        finally:
            temporary_path.unlink(missing_ok=True)

        return report_path
