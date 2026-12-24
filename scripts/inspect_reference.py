"""Print a compact overview of the Excel reference workbook."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from openpyxl import load_workbook


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("workbook", type=Path)
    parser.add_argument("--rows", type=int, default=20)
    parser.add_argument("--cols", type=int, default=16)
    parser.add_argument("--all", action="store_true", help="Inspect every worksheet")
    args = parser.parse_args()

    workbook = load_workbook(args.workbook, read_only=False, data_only=False)
    for sheet in workbook.worksheets:
        if not args.all and not (
            sheet.title.startswith("チップトレード_")
            or sheet.title.startswith("プログラムトレード_")
        ):
            continue

        print(
            json.dumps(
                {
                    "sheet": sheet.title,
                    "max_row": sheet.max_row,
                    "max_column": sheet.max_column,
                    "merged_ranges": [str(item) for item in sheet.merged_cells.ranges],
                },
                ensure_ascii=False,
            )
        )
        for row in sheet.iter_rows(
            min_row=1,
            max_row=min(args.rows, sheet.max_row),
            min_col=1,
            max_col=min(args.cols, sheet.max_column),
        ):
            values = [cell.value for cell in row]
            if any(value is not None for value in values):
                print(
                    json.dumps(
                        {"row": row[0].row, "values": values},
                        ensure_ascii=False,
                        default=str,
                    )
                )


if __name__ == "__main__":
    main()
