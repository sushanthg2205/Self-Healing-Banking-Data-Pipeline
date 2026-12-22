import pandas as pd


def validate_primary_key(
    dataframe: pd.DataFrame,
    column: str,
    dataset_name: str,
) -> None:
    if dataframe[column].isna().any():
        raise ValueError(f"{dataset_name}: NULL primary keys found.")

    if dataframe[column].duplicated().any():
        raise ValueError(f"{dataset_name}: Duplicate primary keys found.")


def validate_foreign_key(
    child: pd.DataFrame,
    child_column: str,
    parent: pd.DataFrame,
    parent_column: str,
    relationship_name: str,
) -> None:
    invalid = ~child[child_column].isin(parent[parent_column])

    if invalid.any():
        raise ValueError(f"{relationship_name}: {int(invalid.sum())} invalid foreign keys found.")


def validate_positive_amounts(
    dataframe: pd.DataFrame,
    column: str,
    dataset_name: str,
) -> None:
    if dataframe[column].isna().any():
        raise ValueError(f"{dataset_name}: NULL amounts found.")

    if (dataframe[column] <= 0).any():
        raise ValueError(f"{dataset_name}: Non-positive amounts found.")


def validate_non_negative_amounts(
    dataframe: pd.DataFrame,
    column: str,
    dataset_name: str,
) -> None:
    if dataframe[column].isna().any():
        raise ValueError(f"{dataset_name}: NULL amounts found.")

    if (dataframe[column] < 0).any():
        raise ValueError(f"{dataset_name}: Negative amounts found.")
