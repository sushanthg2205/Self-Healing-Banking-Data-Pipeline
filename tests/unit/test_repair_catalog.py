"""Tests for the banking repair strategy catalogue."""

from src.code_repair.repair_catalog import (
    REPAIR_CATALOG,
    get_repair_knowledge,
)


def test_catalog_contains_all_eight_known_incident_rules():
    expected = {
        "CU004",
        "CU005",
        "AC005",
        "TR004",
        "TR005",
        "PA002",
        "PA004",
        "PA005",
    }

    assert expected.issubset(REPAIR_CATALOG)


def test_known_rule_returns_repair_strategy():
    knowledge = get_repair_knowledge("CU004")

    assert knowledge["repair_type"] == "REFERENTIAL_INTEGRITY"
    assert knowledge["target_files"]
    assert knowledge["manual_review_steps"]
    assert knowledge["prohibited_actions"]


def test_financial_rules_have_critical_risk():
    for rule_id in ("AC005", "TR004", "PA002", "PA004"):
        knowledge = get_repair_knowledge(rule_id)
        assert knowledge["risk_level"] == "CRITICAL"


def test_unknown_rule_returns_safe_fallback():
    knowledge = get_repair_knowledge("UNKNOWN999")

    assert knowledge["repair_type"] == "MANUAL_INVESTIGATION"
    assert knowledge["target_files"] == []
    assert knowledge["risk_level"] == "HIGH"
    assert knowledge["prohibited_actions"]


def test_repair_catalog_does_not_allow_automatic_changes():
    for knowledge in REPAIR_CATALOG.values():
        assert knowledge["proposed_change"]
        assert knowledge["manual_review_steps"]
        assert knowledge["prohibited_actions"]
