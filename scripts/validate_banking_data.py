import duckdb

from config.data_config import BANKING_DATA_DIR, DATASET_SIZES


def main():
    connection = duckdb.connect(":memory:")
    failures = []

    print("=" * 75)
    print("BANKING DATA QUALITY VALIDATION")
    print("=" * 75)

    paths = {
        name: (BANKING_DATA_DIR / name / f"{name}.parquet").as_posix() for name in DATASET_SIZES
    }

    # 1. Validate row counts.
    print("\n1. DATASET ROW COUNTS")

    for name, expected in DATASET_SIZES.items():
        actual = connection.execute(
            "SELECT COUNT(*) FROM read_parquet(?)",
            [paths[name]],
        ).fetchone()[0]

        status = "PASS" if actual == expected else "FAIL"

        print(f"{name:20} Expected: {expected:>10,} Actual: {actual:>10,} [{status}]")

        if actual != expected:
            failures.append(f"{name}: incorrect row count")

    # 2. Validate primary keys.
    print("\n2. PRIMARY KEY VALIDATION")

    primary_keys = {
        "branches": "branch_id",
        "customers": "customer_id",
        "accounts": "account_id",
        "transactions": "transaction_id",
        "loans": "loan_id",
        "payments": "payment_id",
    }

    for name, column in primary_keys.items():
        query = f"""
            SELECT
                COUNT(*) - COUNT({column}) AS null_count,
                COUNT(*) - COUNT(DISTINCT {column}) AS duplicate_count
            FROM read_parquet(?)
        """

        nulls, duplicates = connection.execute(query, [paths[name]]).fetchone()

        passed = nulls == 0 and duplicates == 0

        print(
            f"{name:20} NULLs: {nulls:>6,} "
            f"Duplicates: {duplicates:>6,} "
            f"[{'PASS' if passed else 'FAIL'}]"
        )

        if not passed:
            failures.append(f"{name}: primary key validation failed")

    # 3. Validate foreign keys.
    print("\n3. FOREIGN KEY VALIDATION")

    relationships = [
        ("customers", "branch_id", "branches", "branch_id"),
        ("accounts", "customer_id", "customers", "customer_id"),
        ("accounts", "branch_id", "branches", "branch_id"),
        ("transactions", "account_id", "accounts", "account_id"),
        ("loans", "customer_id", "customers", "customer_id"),
        ("loans", "account_id", "accounts", "account_id"),
        ("payments", "transaction_id", "transactions", "transaction_id"),
    ]

    for child, child_column, parent, parent_column in relationships:
        query = f"""
            SELECT COUNT(*)
            FROM read_parquet(?) child
            LEFT JOIN read_parquet(?) parent
                ON child.{child_column} = parent.{parent_column}
            WHERE parent.{parent_column} IS NULL
        """

        invalid = connection.execute(query, [paths[child], paths[parent]]).fetchone()[0]

        passed = invalid == 0

        relationship = f"{child}.{child_column} -> {parent}.{parent_column}"

        print(f"{relationship:55} Invalid: {invalid:>6,} [{'PASS' if passed else 'FAIL'}]")

        if not passed:
            failures.append(f"{relationship}: invalid foreign keys")

    # 4. Validate monetary values.
    print("\n4. MONETARY VALUE VALIDATION")

    amount_checks = [
        ("accounts", "balance", "> 0"),
        ("transactions", "amount", "> 0"),
        ("loans", "principal_amount", "> 0"),
        ("loans", "outstanding_amount", ">= 0"),
        ("payments", "payment_amount", "> 0"),
    ]

    for dataset, column, condition in amount_checks:
        invalid = connection.execute(
            f"""
            SELECT COUNT(*)
            FROM read_parquet(?)
            WHERE {column} IS NULL OR NOT ({column} {condition})
            """,
            [paths[dataset]],
        ).fetchone()[0]

        passed = invalid == 0

        print(f"{dataset}.{column:35} Invalid: {invalid:>6,} [{'PASS' if passed else 'FAIL'}]")

        if not passed:
            failures.append(f"{dataset}.{column}: invalid monetary values")

    # 5. Validate payment-to-transaction amount reconciliation.
    print("\n5. PAYMENT RECONCILIATION")

    mismatches = connection.execute(
        """
        SELECT COUNT(*)
        FROM read_parquet(?) p
        INNER JOIN read_parquet(?) t
            ON p.transaction_id = t.transaction_id
        WHERE ABS(p.payment_amount - t.amount) > 0.001
        """,
        [paths["payments"], paths["transactions"]],
    ).fetchone()[0]

    print(f"Payment amount mismatches: {mismatches:,} [{'PASS' if mismatches == 0 else 'FAIL'}]")

    if mismatches:
        failures.append("Payment-to-transaction reconciliation failed")

    # 6. Final result.
    print("\n" + "=" * 75)

    if failures:
        print(f"VALIDATION FAILED: {len(failures)} issue(s)")
        for failure in failures:
            print(f"- {failure}")
        raise SystemExit(1)

    print("ALL BANKING DATA QUALITY CHECKS PASSED")
    print("Total records validated: 1,500,500")
    print("=" * 75)

    connection.close()


if __name__ == "__main__":
    main()
