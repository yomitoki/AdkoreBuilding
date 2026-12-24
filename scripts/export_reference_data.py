"""Export chip and Navi Customizer trade rows from the reference workbook."""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List

from openpyxl import load_workbook


def as_int(value: object, fallback: int) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return fallback


def export_chips(workbook: object, version: int) -> List[dict]:
    title = "チップトレード_exe{}".format(version)
    sheet = workbook[title]
    records: List[dict] = []
    for row_index, row in enumerate(sheet.iter_rows(min_row=2, max_col=3, values_only=True), start=2):
        number, name, code = row
        if name is None or code is None:
            continue
        records.append(
            {
                "id": "exe{}-chip-{}".format(version, as_int(number, row_index - 2)),
                "version": version,
                "number": as_int(number, row_index - 2),
                "name": str(name).strip(),
                "code": str(code).strip(),
                "chip_class": None,
                "mb": None,
                "is_event": False,
                "source": title,
            }
        )
    return records


def export_programs(workbook: object, version: int) -> List[dict]:
    title = "プログラムトレード_exe{}".format(version)
    sheet = workbook[title]
    records: List[dict] = []
    for row_index, row in enumerate(sheet.iter_rows(min_row=2, max_col=3, values_only=True), start=2):
        number, name, color = row
        if name is None or color is None:
            continue
        records.append(
            {
                "id": "exe{}-program-{}".format(version, as_int(number, row_index - 2)),
                "version": version,
                "number": as_int(number, row_index - 2),
                "name": str(name).strip(),
                "color": str(color).strip(),
                "traits": [str(name).strip()],
                "compression_supported": version in (3, 5, 6),
                "source": title,
            }
        )
    return records


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("workbook", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()

    workbook = load_workbook(args.workbook, read_only=True, data_only=False)
    chips: Dict[str, List[dict]] = {}
    programs: Dict[str, List[dict]] = {"1": [], "2": []}
    for version in range(1, 7):
        chips[str(version)] = export_chips(workbook, version)
    for version in range(3, 7):
        programs[str(version)] = export_programs(workbook, version)

    payload = {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_workbook": args.workbook.name,
        "notes": [
            "Trade sheets omit non-tradable chips; merge additions through custom_data.json.",
            "Chip class and MB metadata are not present in the source sheets.",
            "Program geometry is not present in the source sheets.",
        ],
        "chips": chips,
        "programs": programs,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {
                "output": str(args.output),
                "chip_counts": {key: len(value) for key, value in chips.items()},
                "program_counts": {key: len(value) for key, value in programs.items()},
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
