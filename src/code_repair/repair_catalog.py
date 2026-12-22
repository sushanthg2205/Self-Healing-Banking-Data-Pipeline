"""Known repair strategies for banking data quality incidents."""

from typing import Any

REPAIR_CATALOG: dict[str, dict[str, Any]] = {
    "CU004": {
        "repair_type": "REFERENTIAL_INTEGRITY",
        "title": "Investigate customer-to-branch references",
        "target_files": [
            "src/generators/customer_generator.py",
            "src/lakehouse/silver/transformation.py",
        ],
        "proposed_change": (
            "Review customer branch assignment and Silver foreign-key "
            "validation. Ensure customer records reference authoritative "
            "branch identifiers."
        ),
        "risk_level": "HIGH",
        "rationale": (
            "Invalid branch references can break customer-to-branch "
            "relationships and downstream branch analytics."
        ),
        "manual_review_steps": [
            "Inspect the affected customer records and source branch identifiers.",
            "Verify branch identifiers against the authoritative branch dataset.",
            "Review customer branch assignment and ingestion ordering.",
            "Add or strengthen a regression test for invalid branch references.",
        ],
        "prohibited_actions": [
            "Do not invent a replacement branch identifier.",
            "Do not silently remove affected customer records.",
            "Do not disable foreign-key validation.",
        ],
    },
    "CU005": {
        "repair_type": "SOURCE_FIELD_COMPLETENESS",
        "title": "Investigate missing customer email values",
        "target_files": [
            "src/generators/customer_generator.py",
            "src/lakehouse/silver/transformation.py",
        ],
        "proposed_change": (
            "Review source email extraction, field mapping, and null handling. "
            "Preserve missing values for quarantine or authoritative recovery."
        ),
        "risk_level": "MEDIUM",
        "rationale": (
            "Missing email values can affect customer communication and "
            "downstream completeness requirements."
        ),
        "manual_review_steps": [
            "Inspect the original customer record.",
            "Confirm whether email is mandatory in the source data contract.",
            "Review source-to-target email field mapping.",
            "Add tests for missing and valid email values.",
        ],
        "prohibited_actions": [
            "Do not generate fake customer email addresses.",
            "Do not use another customer's email as a replacement.",
            "Do not discard customer records to hide the violation.",
        ],
    },
    "AC005": {
        "repair_type": "FINANCIAL_BALANCE_VALIDATION",
        "title": "Investigate negative account balances",
        "target_files": [
            "src/generators/account_generator.py",
            "src/lakehouse/silver/transformation.py",
        ],
        "proposed_change": (
            "Review account balance generation, debit-credit calculations, "
            "and overdraft business rules. Enforce the approved account "
            "balance contract without changing source financial values."
        ),
        "risk_level": "CRITICAL",
        "rationale": (
            "Incorrect account balances can affect financial reporting, "
            "reconciliation, and customer account statements."
        ),
        "manual_review_steps": [
            "Reconcile the affected balance with the authoritative ledger.",
            "Review account transaction history and balance calculations.",
            "Confirm whether the account permits an overdraft.",
            "Add tests for approved overdraft and non-overdraft account rules.",
        ],
        "prohibited_actions": [
            "Do not replace negative balances with zero.",
            "Do not change financial amounts without ledger reconciliation.",
            "Do not assume every account prohibits overdrafts.",
        ],
    },
    "TR004": {
        "repair_type": "TRANSACTION_AMOUNT_VALIDATION",
        "title": "Investigate invalid transaction amounts",
        "target_files": [
            "src/generators/transaction_generator.py",
            "src/lakehouse/silver/transformation.py",
        ],
        "proposed_change": (
            "Review transaction amount parsing, numeric conversion, and "
            "source validation. Ensure invalid values are quarantined."
        ),
        "risk_level": "CRITICAL",
        "rationale": (
            "Invalid transaction amounts can distort transaction totals "
            "and financial reconciliation."
        ),
        "manual_review_steps": [
            "Compare affected transactions with authoritative source records.",
            "Review amount parsing and transformation logic.",
            "Check the treatment of reversals and adjustments.",
            "Add tests for zero, negative, null, and valid transaction amounts.",
        ],
        "prohibited_actions": [
            "Do not replace invalid amounts with arbitrary positive values.",
            "Do not silently discard transactions.",
            "Do not change reversal semantics without business approval.",
        ],
    },
    "TR005": {
        "repair_type": "TRANSACTION_STATUS_MAPPING",
        "title": "Investigate unrecognized transaction statuses",
        "target_files": [
            "src/generators/transaction_generator.py",
            "src/lakehouse/silver/transformation.py",
            "src/data_quality/rules.py",
        ],
        "proposed_change": (
            "Review transaction status normalization and source-system "
            "status mapping. Update accepted values only after confirming "
            "the source contract and obtaining business approval."
        ),
        "risk_level": "HIGH",
        "rationale": (
            "Unrecognized transaction statuses can distort success and failure reporting."
        ),
        "manual_review_steps": [
            "Verify the observed status with the source-system owner.",
            "Inspect status mapping and normalization logic.",
            "Confirm the approved transaction status catalogue.",
            "Add tests for every approved status and unknown values.",
        ],
        "prohibited_actions": [
            "Do not convert every unknown status to SUCCESS.",
            "Do not automatically expand accepted values without approval.",
            "Do not discard unknown transaction outcomes.",
        ],
    },
    "PA002": {
        "repair_type": "PAYMENT_IDEMPOTENCY",
        "title": "Investigate duplicate payment identifiers",
        "target_files": [
            "src/generators/payment_generator.py",
            "src/lakehouse/silver/transformation.py",
        ],
        "proposed_change": (
            "Review payment identifier generation, ingestion retry behavior, "
            "and idempotency controls. Preserve duplicate evidence for "
            "source-level reconciliation."
        ),
        "risk_level": "CRITICAL",
        "rationale": (
            "Duplicate payment identifiers can inflate payment counts and "
            "amounts and make payment records ambiguous."
        ),
        "manual_review_steps": [
            "Trace duplicate identifiers to their source records and batches.",
            "Compare transaction references, amounts, and timestamps.",
            "Review retry and replay behavior.",
            "Add tests for duplicate events and idempotent ingestion.",
        ],
        "prohibited_actions": [
            "Do not delete duplicate payment records automatically.",
            "Do not generate replacement payment IDs without source approval.",
            "Do not weaken the payment uniqueness rule.",
        ],
    },
    "PA004": {
        "repair_type": "PAYMENT_AMOUNT_VALIDATION",
        "title": "Investigate invalid payment amounts",
        "target_files": [
            "src/generators/payment_generator.py",
            "src/lakehouse/silver/transformation.py",
        ],
        "proposed_change": (
            "Review payment amount mapping, numeric conversion, and "
            "refund or reversal representation. Preserve invalid records "
            "until authoritative reconciliation is complete."
        ),
        "risk_level": "CRITICAL",
        "rationale": (
            "Invalid payment amounts can affect payment totals and "
            "transaction-to-payment reconciliation."
        ),
        "manual_review_steps": [
            "Compare payment amounts with authoritative payment records.",
            "Review amount parsing and transformation logic.",
            "Confirm how refunds and reversals are represented.",
            "Add tests for valid, zero, negative, and malformed amounts.",
        ],
        "prohibited_actions": [
            "Do not replace invalid payment amounts with assumed values.",
            "Do not delete payment records automatically.",
            "Do not change refund or reversal amounts without reconciliation.",
        ],
    },
    "PA005": {
        "repair_type": "PAYMENT_STATUS_MAPPING",
        "title": "Investigate unrecognized payment statuses",
        "target_files": [
            "src/generators/payment_generator.py",
            "src/lakehouse/silver/transformation.py",
            "src/data_quality/rules.py",
        ],
        "proposed_change": (
            "Review payment status normalization and source-system mapping. "
            "Change the accepted status contract only after business approval."
        ),
        "risk_level": "HIGH",
        "rationale": (
            "Unrecognized payment statuses can make payment completion "
            "and failure metrics inaccurate."
        ),
        "manual_review_steps": [
            "Verify the observed status with the source payment system.",
            "Review payment status mapping and normalization.",
            "Confirm the approved payment status catalogue.",
            "Add tests for accepted and unknown payment statuses.",
        ],
        "prohibited_actions": [
            "Do not convert unknown statuses to SUCCESS.",
            "Do not change accepted statuses without approval.",
            "Do not discard unknown payment outcomes.",
        ],
    },
}


def get_repair_knowledge(rule_id: str) -> dict[str, Any]:
    """Return repair guidance or a conservative fallback for unknown rules."""
    if rule_id in REPAIR_CATALOG:
        return REPAIR_CATALOG[rule_id]

    return {
        "repair_type": "MANUAL_INVESTIGATION",
        "title": f"Investigate quality rule {rule_id}",
        "target_files": [],
        "proposed_change": (
            "Inspect the quality rule, source data contract, and affected "
            "pipeline transformations before proposing a code change."
        ),
        "risk_level": "HIGH",
        "rationale": (
            "No rule-specific repair strategy is configured. A safe "
            "automated code change cannot be inferred from the available evidence."
        ),
        "manual_review_steps": [
            "Inspect the incident and investigation evidence.",
            "Identify the authoritative source-system contract.",
            "Locate the responsible pipeline transformation.",
            "Create a regression test before proposing a repair.",
        ],
        "prohibited_actions": [
            "Do not generate or apply an unverified code change.",
            "Do not alter source financial records.",
            "Do not disable the failing quality rule.",
        ],
    }
