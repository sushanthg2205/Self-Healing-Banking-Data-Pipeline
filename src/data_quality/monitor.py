"""Banking data quality monitoring and incident detection."""

import logging
from typing import Any

import pandas as pd

from src.data_quality.models import QualityIncident, QualityRule
from src.data_quality.rules import build_default_rules

logger = logging.getLogger(__name__)


def evaluate_rule(
    rule: QualityRule,
    datasets: dict[str, pd.DataFrame],
) -> QualityIncident | None:
    """Evaluate one rule and return an incident when it fails."""

    if rule.dataset_name not in datasets:
        raise ValueError(f"Dataset not supplied for rule {rule.rule_id}: {rule.dataset_name}")

    dataframe = datasets[rule.dataset_name]

    if rule.column not in dataframe.columns:
        raise ValueError(
            f"Missing column '{rule.column}' in "
            f"dataset '{rule.dataset_name}' for rule {rule.rule_id}"
        )

    series = dataframe[rule.column]
    invalid_mask: pd.Series
    rule_type = rule.rule_type

    if rule_type == "not_null":
        invalid_mask = series.isna()

    elif rule_type == "unique":
        invalid_mask = series.duplicated(keep=False)

    elif rule_type == "foreign_key":
        reference_dataset = rule.params["reference_dataset"]
        reference_column = rule.params["reference_column"]

        if reference_dataset not in datasets:
            raise ValueError(f"Reference dataset not supplied: {reference_dataset}")

        reference_dataframe = datasets[reference_dataset]

        if reference_column not in reference_dataframe.columns:
            raise ValueError(
                f"Missing reference column '{reference_column}' in dataset '{reference_dataset}'"
            )

        valid_values = set(reference_dataframe[reference_column].dropna().tolist())

        invalid_mask = series.notna() & ~series.isin(valid_values)

    elif rule_type in {"positive", "non_negative"}:
        numeric_values = pd.to_numeric(series, errors="coerce")

        invalid_mask = series.notna() & numeric_values.isna()

        if rule_type == "positive":
            invalid_mask = invalid_mask | (numeric_values <= 0)
        else:
            invalid_mask = invalid_mask | (numeric_values < 0)

    elif rule_type == "accepted_values":
        accepted_values = rule.params["values"]
        invalid_mask = series.notna() & ~series.isin(accepted_values)

    else:
        raise ValueError(f"Unsupported quality rule type: {rule_type}")

    affected_rows = int(invalid_mask.sum())

    if affected_rows == 0:
        return None

    observed_values = series[invalid_mask].head(5).tolist()

    message = (
        f"Rule {rule.rule_id} failed for {rule.dataset_name}.{rule.column}: "
        f"{affected_rows} of {len(dataframe)} rows violated the rule."
    )

    incident = QualityIncident(
        dataset_name=rule.dataset_name,
        rule_id=rule.rule_id,
        rule_type=rule.rule_type,
        severity=rule.severity,
        affected_rows=affected_rows,
        total_rows=len(dataframe),
        message=message,
        observed_values=observed_values,
        evidence={
            "column": rule.column,
            "sample_values": observed_values,
            "affected_rows": affected_rows,
            "total_rows": len(dataframe),
            "rule_description": rule.description,
        },
    )

    logger.warning(
        "Data quality incident: id=%s dataset=%s rule=%s severity=%s affected_rows=%s",
        incident.incident_id,
        incident.dataset_name,
        incident.rule_id,
        incident.severity.value,
        incident.affected_rows,
    )

    return incident


def run_quality_checks(
    datasets: dict[str, pd.DataFrame],
    rules: list[QualityRule] | None = None,
) -> list[QualityIncident]:
    """Run configured data quality rules across banking datasets."""

    active_rules = rules if rules is not None else build_default_rules()
    incidents = []

    logger.info(
        "Starting banking data quality checks: datasets=%s rules=%s",
        len(datasets),
        len(active_rules),
    )

    for rule in active_rules:
        if rule.dataset_name not in datasets:
            continue

        incident = evaluate_rule(rule, datasets)

        if incident is not None:
            incidents.append(incident)

    logger.info(
        "Data quality checks completed: rules=%s incidents=%s",
        len(active_rules),
        len(incidents),
    )

    return incidents


def summarize_incidents(
    incidents: list[QualityIncident],
) -> dict[str, Any]:
    """Create a summary of detected quality incidents."""

    severity_counts = {
        severity: sum(incident.severity.value == severity for incident in incidents)
        for severity in ("CRITICAL", "HIGH", "MEDIUM", "LOW")
    }

    affected_rows = sum(incident.affected_rows for incident in incidents)

    return {
        "total_incidents": len(incidents),
        "total_affected_rows": affected_rows,
        "severity_counts": severity_counts,
        "datasets_affected": sorted({incident.dataset_name for incident in incidents}),
    }
