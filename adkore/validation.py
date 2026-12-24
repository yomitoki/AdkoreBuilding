"""Folder-level checks that are possible with the available metadata."""

from __future__ import annotations

from collections import Counter
from typing import Dict, Iterable, List


def folder_total(folder: Iterable[dict]) -> int:
    return sum(max(0, int(item.get("quantity", 0))) for item in folder)


def validate_folder(version: int, folder: List[dict]) -> Dict[str, List[str]]:
    errors: List[str] = []
    warnings: List[str] = []
    total = folder_total(folder)
    if total > 30:
        errors.append("フォルダが30枚を超えています（{}枚）。".format(total))
    elif total < 30:
        warnings.append("フォルダは作成途中です（{}/30枚）。".format(total))

    by_name = Counter()
    for item in folder:
        by_name[str(item.get("name", ""))] += max(0, int(item.get("quantity", 0)))

    if version == 1:
        for name, quantity in by_name.items():
            if quantity > 10:
                errors.append("EXE1では同名チップ「{}」は10枚までです。".format(name))
    elif version == 2:
        for name, quantity in by_name.items():
            if quantity > 5:
                errors.append("EXE2では同名チップ「{}」は5枚までです。".format(name))
    elif version in (3, 4, 5):
        for name, quantity in by_name.items():
            if quantity > 4:
                errors.append("EXE{}では同名スタンダード「{}」は4枚までです。".format(version, name))
    elif version == 6:
        for item in folder:
            mb = item.get("mb")
            if mb is None:
                continue
            mb_value = int(mb)
            allowed = 5 if mb_value <= 19 else 4 if mb_value <= 29 else 3 if mb_value <= 39 else 2 if mb_value <= 49 else 1
            if by_name[str(item.get("name", ""))] > allowed:
                errors.append(
                    "EXE6の容量別制限: 「{}」({}MB) は{}枚までです。".format(
                        item.get("name"), mb_value, allowed
                    )
                )

    known_classes = [str(item.get("chip_class") or "").lower() for item in folder]
    mega_total = sum(
        int(item.get("quantity", 0))
        for item, chip_class in zip(folder, known_classes)
        if chip_class in ("mega", "メガ")
    )
    giga_total = sum(
        int(item.get("quantity", 0))
        for item, chip_class in zip(folder, known_classes)
        if chip_class in ("giga", "ギガ")
    )
    if mega_total > 5:
        errors.append("メガクラスが基本上限5枚を超えています。")
    if giga_total > 1:
        errors.append("ギガクラスが基本上限1枚を超えています。")

    if any(item.get("chip_class") is None for item in folder):
        warnings.append("元データにクラス情報がないため、メガ／ギガ上限は一部未検証です。")
    if version == 6 and any(item.get("mb") is None for item in folder):
        warnings.append("元データにMB情報がないため、EXE6の同名枚数上限は一部未検証です。")
    return {"errors": list(dict.fromkeys(errors)), "warnings": list(dict.fromkeys(warnings))}
