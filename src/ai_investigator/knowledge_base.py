"""Evidence-based root-cause guidance for banking quality rules."""

from typing import Any

ROOT_CAUSE_KNOWLEDGE: dict[str, dict[str, Any]] = {
    "CU004": {
        "root_cause": "Customer records reference a branch that does not exist.",
        "explanation": (
            "The customer branch_id value does not match any branch_id in the "
            "branches dataset. This may result from an invalid source-system "
            "reference, an incomplete branch load, or an incorrect identifier "
            "during ingestion."
        ),
        "confidence": "HIGH",
        "business_impact": (
            "Customer-to-branch reporting and branch-level customer analytics "
            "may be inaccurate. Downstream processes relying on valid branch "
            "relationships may fail."
        ),
        "technical_impact": ("Referential integrity between customers and branches is violated."),
        "recommended_actions": [
            "Verify the invalid branch identifier against the source banking system.",
            "Confirm that the referenced branch exists in the authoritative branch feed.",
            "Check whether branch ingestion completed before customer ingestion.",
            "Correct the source reference or quarantine the affected customer record.",
            "Rerun the customer foreign-key quality rule after correction.",
        ],
    },
    "CU005": {
        "root_cause": "Customer email data is missing.",
        "explanation": (
            "At least one customer record has a null email value. This may be "
            "caused by incomplete source data, optional source fields, or a "
            "mapping issue during ingestion."
        ),
        "confidence": "HIGH",
        "business_impact": (
            "Customer communication and notification workflows may be unable "
            "to contact affected customers through email."
        ),
        "technical_impact": ("The customer dataset contains incomplete contact information."),
        "recommended_actions": [
            "Inspect the corresponding customer record in the source system.",
            "Check whether the source email field is optional or incorrectly mapped.",
            "Recover missing values only from an authoritative source.",
            "Keep unresolved records flagged rather than inventing email addresses.",
            "Rerun the customer not-null quality rule.",
        ],
    },
    "AC005": {
        "root_cause": "One or more account balances are negative.",
        "explanation": (
            "The account balance validation detected a value below zero. "
            "Possible causes include an incorrect balance calculation, a "
            "duplicate debit, a missing credit, or an unsupported overdraft "
            "business rule."
        ),
        "confidence": "MEDIUM",
        "business_impact": (
            "Account balance reporting and financial reconciliation may be "
            "incorrect. The issue should be checked before downstream financial "
            "reports are consumed."
        ),
        "technical_impact": (
            "The account balance violates the configured non-negative balance rule."
        ),
        "recommended_actions": [
            "Compare the account balance with the authoritative core banking ledger.",
            "Review the account transaction history and debit-credit calculations.",
            "Check for duplicate postings or missing reversal transactions.",
            "Confirm whether the account product permits an overdraft.",
            "Correct the balance only after reconciliation with the source ledger.",
        ],
    },
    "TR004": {
        "root_cause": "A transaction has a zero or negative transaction amount.",
        "explanation": (
            "The transaction amount must be greater than zero, but the quality "
            "rule found a value that does not satisfy this constraint. "
            "Potential causes include source validation gaps, incorrect "
            "transformation logic, or malformed transaction records."
        ),
        "confidence": "HIGH",
        "business_impact": (
            "Transaction totals, payment reconciliation, and financial analytics may be distorted."
        ),
        "technical_impact": (
            "The transaction amount violates the configured positive-value constraint."
        ),
        "recommended_actions": [
            "Inspect the original transaction in the source system.",
            "Review amount parsing, casting, and transformation logic.",
            "Check whether reversals or adjustments require a separate transaction type.",
            "Do not replace the amount with an assumed value.",
            "Quarantine the invalid transaction until its authoritative amount is verified.",
        ],
    },
    "TR005": {
        "root_cause": "A transaction contains an unrecognized transaction status.",
        "explanation": (
            "The observed transaction status is outside the accepted values "
            "SUCCESS, PENDING, and FAILED. This may indicate a new source-system "
            "status, inconsistent casing, or an incorrect status mapping."
        ),
        "confidence": "HIGH",
        "business_impact": (
            "Transaction success and failure reporting may be inaccurate. "
            "Operational teams may misinterpret transaction outcomes."
        ),
        "technical_impact": (
            "The transaction status does not conform to the pipeline's accepted-value contract."
        ),
        "recommended_actions": [
            "Verify the status against the source system's transaction-status catalogue.",
            "Check for new status values introduced by the source application.",
            "Review status normalization and mapping logic.",
            "Update the accepted-value contract only after business approval.",
            "Rerun transaction status validation.",
        ],
    },
    "PA002": {
        "root_cause": "Payment records contain duplicate payment identifiers.",
        "explanation": (
            "The payment_id uniqueness rule detected repeated identifiers. "
            "Possible causes include duplicate source events, replayed ingestion "
            "batches, missing idempotency controls, or an incorrect identifier "
            "mapping."
        ),
        "confidence": "HIGH",
        "business_impact": (
            "Duplicate payment records may inflate payment counts and amounts, "
            "affecting financial reporting and reconciliation."
        ),
        "technical_impact": (
            "Payment primary-key uniqueness is violated, making individual "
            "payment records ambiguous."
        ),
        "recommended_actions": [
            "Trace duplicate payment identifiers to their source records and ingestion batches.",
            "Compare transaction references, timestamps, and payment amounts.",
            "Check whether an ingestion retry replayed previously processed events.",
            "Introduce or verify idempotency controls using the authoritative payment identifier.",
            "Do not delete duplicate records until the source-of-truth record is identified.",
            "Rerun payment uniqueness validation after correction.",
        ],
    },
    "PA004": {
        "root_cause": "A payment has a zero or negative payment amount.",
        "explanation": (
            "The payment amount must be greater than zero, but the quality "
            "rule detected an invalid value. Potential causes include incorrect "
            "amount mapping, malformed source records, or an unhandled refund "
            "or reversal representation."
        ),
        "confidence": "HIGH",
        "business_impact": (
            "Payment totals and transaction-to-payment reconciliation may be incorrect."
        ),
        "technical_impact": (
            "The payment amount violates the configured positive-value constraint."
        ),
        "recommended_actions": [
            "Compare the payment amount with the authoritative payment record.",
            "Review payment amount parsing and transformation logic.",
            "Check whether refunds and reversals are represented in the correct dataset.",
            "Preserve the original source record for audit purposes.",
            "Quarantine the invalid payment until its amount is verified.",
        ],
    },
    "PA005": {
        "root_cause": "A payment contains an unrecognized payment status.",
        "explanation": (
            "The observed payment status is outside the accepted values "
            "SUCCESS, PENDING, and FAILED. This may indicate a new source "
            "status, inconsistent status formatting, or an incorrect mapping."
        ),
        "confidence": "HIGH",
        "business_impact": (
            "Payment completion and failure metrics may be inaccurate, "
            "potentially affecting operational reconciliation."
        ),
        "technical_impact": ("The payment status violates the configured accepted-value contract."),
        "recommended_actions": [
            "Verify the payment status against the source payment system.",
            "Check whether the source introduced a new status value.",
            "Review status normalization and mapping logic.",
            "Obtain business approval before changing accepted status values.",
            "Rerun payment status validation.",
        ],
    },
}


def get_root_cause_knowledge(rule_id: str) -> dict[str, Any]:
    """Return rule-specific guidance or a safe generic fallback."""
    if rule_id in ROOT_CAUSE_KNOWLEDGE:
        return ROOT_CAUSE_KNOWLEDGE[rule_id]

    return {
        "root_cause": f"Data quality rule {rule_id} was violated.",
        "explanation": (
            "The quality monitor detected a violation, but no rule-specific "
            "root-cause guidance is configured. Further source-system and "
            "transformation investigation is required."
        ),
        "confidence": "LOW",
        "business_impact": (
            "The downstream impact cannot be determined from the available incident evidence alone."
        ),
        "technical_impact": ("The affected dataset does not satisfy its configured quality rule."),
        "recommended_actions": [
            "Inspect the incident evidence and affected dataset.",
            "Compare the affected records with the authoritative source system.",
            "Review the transformation and ingestion logic for the affected field.",
            "Add rule-specific investigation guidance after confirming the cause.",
        ],
    }
