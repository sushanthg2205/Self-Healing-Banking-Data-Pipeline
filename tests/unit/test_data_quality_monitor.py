"""Unit tests for banking data quality monitoring."""

import pandas as pd
import pytest

from src.data_quality.models import QualityRule, Severity
from src.data_quality.monitor import (
    evaluate_rule,
    run_quality_checks,
    summarize_incidents,
)
from src.data_quality.rules import build_default_rules


def make_rule(rule_type, column, **params):
    return QualityRule(
        rule_id="TEST001",
        dataset_name="transactions",
        column=column,
        rule_type=rule_type,
        severity=Severity.HIGH,
        params=params,
        description="Test quality rule",
    )


def test_detects_null_values():
    datasets = {"transactions": pd.DataFrame({"transaction_id": ["T1", None, "T3"]})}

    incident = evaluate_rule(
        make_rule("not_null", "transaction_id"),
        datasets,
    )

    assert incident is not None
    assert incident.affected_rows == 1
    assert incident.severity == Severity.HIGH
    assert incident.status == "OPEN"


def test_detects_duplicate_values():
    datasets = {"transactions": pd.DataFrame({"transaction_id": ["T1", "T2", "T2", "T3"]})}

    incident = evaluate_rule(
        make_rule("unique", "transaction_id"),
        datasets,
    )

    assert incident is not None
    assert incident.affected_rows == 2


def test_detects_invalid_foreign_keys():
    datasets = {
        "transactions": pd.DataFrame({"account_id": ["A1", "A2", "INVALID"]}),
        "accounts": pd.DataFrame({"account_id": ["A1", "A2"]}),
    }

    incident = evaluate_rule(
        make_rule(
            "foreign_key",
            "account_id",
            reference_dataset="accounts",
            reference_column="account_id",
        ),
        datasets,
    )

    assert incident is not None
    assert incident.affected_rows == 1
    assert incident.observed_values == ["INVALID"]


def test_detects_non_positive_amounts():
    datasets = {"transactions": pd.DataFrame({"amount": [100.0, 0.0, -50.0, 200.0]})}

    incident = evaluate_rule(
        make_rule("positive", "amount"),
        datasets,
    )

    assert incident is not None
    assert incident.affected_rows == 2


def test_detects_negative_balances():
    datasets = {"transactions": pd.DataFrame({"balance": [1000.0, 500.0, -10.0]})}

    incident = evaluate_rule(
        make_rule("non_negative", "balance"),
        datasets,
    )

    assert incident is not None
    assert incident.affected_rows == 1


def test_detects_unrecognized_status_values():
    datasets = {
        "transactions": pd.DataFrame({"transaction_status": ["SUCCESS", "FAILED", "UNKNOWN"]})
    }

    incident = evaluate_rule(
        make_rule(
            "accepted_values",
            "transaction_status",
            values=["SUCCESS", "PENDING", "FAILED"],
        ),
        datasets,
    )

    assert incident is not None
    assert incident.affected_rows == 1
    assert incident.observed_values == ["UNKNOWN"]


def test_valid_data_produces_no_incidents():
    datasets = {
        "transactions": pd.DataFrame(
            {
                "transaction_id": ["T1", "T2"],
                "amount": [100.0, 200.0],
                "transaction_status": ["SUCCESS", "PENDING"],
            }
        )
    }

    rules = [
        make_rule("not_null", "transaction_id"),
        make_rule("unique", "transaction_id"),
        make_rule("positive", "amount"),
        make_rule(
            "accepted_values",
            "transaction_status",
            values=["SUCCESS", "PENDING", "FAILED"],
        ),
    ]

    incidents = run_quality_checks(datasets, rules)

    assert incidents == []


def test_incident_can_be_serialized():
    datasets = {"transactions": pd.DataFrame({"amount": [100.0, -20.0]})}

    incident = evaluate_rule(
        make_rule("positive", "amount"),
        datasets,
    )

    assert incident is not None

    serialized = incident.to_dict()

    assert serialized["incident_id"].startswith("INC-")
    assert serialized["severity"] == "HIGH"
    assert serialized["status"] == "OPEN"
    assert serialized["detected_at"]


def test_summarizes_incidents_by_severity():
    datasets = {"transactions": pd.DataFrame({"transaction_id": ["T1", "T1", "T2"]})}

    rules = [
        QualityRule(
            rule_id="TEST001",
            dataset_name="transactions",
            column="transaction_id",
            rule_type="unique",
            severity=Severity.CRITICAL,
        )
    ]

    incidents = run_quality_checks(datasets, rules)
    summary = summarize_incidents(incidents)

    assert summary["total_incidents"] == 1
    assert summary["total_affected_rows"] == 2
    assert summary["severity_counts"]["CRITICAL"] == 1
    assert summary["datasets_affected"] == ["transactions"]


def test_missing_column_raises_clear_error():
    datasets = {"transactions": pd.DataFrame({"amount": [100.0]})}

    with pytest.raises(ValueError, match="Missing column"):
        evaluate_rule(
            make_rule("positive", "missing_column"),
            datasets,
        )


def test_default_rule_ids_are_unique():
    rules = build_default_rules()
    rule_ids = [rule.rule_id for rule in rules]

    assert len(rule_ids) == len(set(rule_ids))
    assert len(rules) == 28
