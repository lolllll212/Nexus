#!/usr/bin/env python3
"""
Calculate the average of a column in a CSV file and write the result to a new file.

Usage:
    python calculate_average.py --input data.csv --column value --output average.txt
"""

import argparse
import csv
import sys
from pathlib import Path
from typing import Optional


def read_csv_column(file_path: Path, column_name: str) -> list[float]:
    """
    Read a specific column from a CSV file and return numeric values.

    Args:
        file_path: Path to the CSV file.
        column_name: Name of the column to extract.

    Returns:
        List of float values from the specified column.

    Raises:
        FileNotFoundError: If the CSV file doesn't exist.
        ValueError: If the column doesn't exist or contains non-numeric values.
    """
    if not file_path.exists():
        raise FileNotFoundError(f"CSV file not found: {file_path}")

    values: list[float] = []

    with file_path.open("r", newline="", encoding="utf-8") as csvfile:
        reader = csv.DictReader(csvfile)

        if column_name not in reader.fieldnames:
            raise ValueError(
                f"Column '{column_name}' not found. Available columns: {reader.fieldnames}"
            )

        for row_num, row in enumerate(reader, start=2):  # start=2 accounts for header
            try:
                value = float(row[column_name])
                values.append(value)
            except ValueError as e:
                raise ValueError(
                    f"Non-numeric value in column '{column_name}' at row {row_num}: {row[column_name]}"
                ) from e

    if not values:
        raise ValueError(f"No data rows found in column '{column_name}'")

    return values


def calculate_average(values: list[float]) -> float:
    """
    Calculate the arithmetic mean of a list of numbers.

    Args:
        values: List of numeric values.

    Returns:
        The average (mean) of the values.
    """
    return sum(values) / len(values)


def write_result(output_path: Path, column_name: str, average: float, count: int) -> None:
    """
    Write the average calculation result to a file.

    Args:
        output_path: Path to the output file.
        column_name: Name of the column that was averaged.
        average: The calculated average.
        count: Number of values used in the calculation.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with output_path.open("w", encoding="utf-8") as f:
        f.write(f"Column: {column_name}\n")
        f.write(f"Count: {count}\n")
        f.write(f"Average: {average:.4f}\n")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Calculate the average of a column in a CSV file."
    )
    parser.add_argument(
        "--input", "-i", type=Path, required=True, help="Path to the input CSV file"
    )
    parser.add_argument(
        "--column", "-c", type=str, default="value", help="Column name to average (default: value)"
    )
    parser.add_argument(
        "--output", "-o", type=Path, required=True, help="Path to the output file"
    )

    args = parser.parse_args()

    try:
        values = read_csv_column(args.input, args.column)
        average = calculate_average(values)
        write_result(args.output, args.column, average, len(values))

        print(f"Successfully calculated average of '{args.column}': {average:.4f}")
        print(f"Result written to: {args.output}")
        return 0

    except (FileNotFoundError, ValueError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    except Exception as e:
        print(f"Unexpected error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())