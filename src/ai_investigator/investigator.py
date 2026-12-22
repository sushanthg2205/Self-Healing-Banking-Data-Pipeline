"""Provider-based investigation engine for banking data quality incidents."""

from typing import Any

from src.ai_investigator.models import Investigation
from src.ai_investigator.providers import (
    DeterministicInvestigationProvider,
    InvestigationProvider,
)

REQUIRED_INCIDENT_FIELDS = {
    "incident_id",
    "dataset_name",
    "rule_id",
    "severity",
    "affected_rows",
    "total_rows",
    "message",
    "observed_values",
    "evidence",
}


class BankingIncidentInvestigator:
    """Investigate incidents using deterministic or AI-powered providers."""

    def __init__(
        self,
        provider: InvestigationProvider | None = None,
    ) -> None:
        """Initialize with the supplied provider or the local default."""
        self.provider = provider or DeterministicInvestigationProvider()

    def investigate(self, incident: dict[str, Any]) -> Investigation:
        """Produce an evidence-based investigation for one incident."""
        missing = REQUIRED_INCIDENT_FIELDS - incident.keys()

        if missing:
            raise ValueError(f"Incident is missing required fields: {sorted(missing)}")

        affected_rows = int(incident["affected_rows"])
        total_rows = int(incident["total_rows"])

        if affected_rows < 0 or total_rows < 0:
            raise ValueError("Incident row counts cannot be negative.")

        if affected_rows > total_rows:
            raise ValueError("Affected rows cannot exceed total rows.")

        rule_id = str(incident["rule_id"])

        evidence = {
            "incident_message": incident["message"],
            "observed_values": incident["observed_values"],
            "rule_evidence": incident["evidence"],
            "affected_rows": affected_rows,
            "total_rows": total_rows,
            "affected_percentage": (
                round(affected_rows / total_rows * 100, 6) if total_rows else 0.0
            ),
        }

        findings = self.provider.investigate(incident, evidence)

        return Investigation(
            incident_id=str(incident["incident_id"]),
            dataset_name=str(incident["dataset_name"]),
            rule_id=rule_id,
            severity=str(incident["severity"]).upper(),
            root_cause=findings["root_cause"],
            explanation=findings["explanation"],
            confidence=findings["confidence"],
            business_impact=findings["business_impact"],
            technical_impact=findings["technical_impact"],
            recommended_actions=list(findings["recommended_actions"]),
            evidence=evidence,
            investigation_method=self.provider.method,
        )

    def investigate_many(
        self,
        incidents: list[dict[str, Any]],
    ) -> list[Investigation]:
        """Investigate multiple incidents independently."""
        return [self.investigate(incident) for incident in incidents]
