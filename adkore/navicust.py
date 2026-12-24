"""Editable Navi Customizer shapes and 5x5 board placement."""

from __future__ import annotations

import re
from copy import deepcopy
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

from .effects import color_limit_bug, layout_part_bug
from .repository import default_user_dir, read_json, write_json_atomic


Cell = Tuple[int, int]


SAMPLE_PATTERNS: Tuple[Tuple[Cell, ...], ...] = (
    ((0, 0), (1, 0), (0, 1)),
    ((0, 0), (1, 0), (2, 0)),
    ((0, 0), (1, 0), (2, 0), (1, 1)),
    ((0, 0), (1, 0), (0, 1), (1, 1)),
    ((0, 0), (0, 1), (0, 2), (1, 2)),
    ((0, 0), (1, 0), (1, 1), (2, 1)),
)


def shape_key(program: dict) -> str:
    return "exe{}:{}".format(program.get("version"), program.get("name", ""))


def normalize_shape(cells: Iterable[Sequence[int]]) -> List[List[int]]:
    unique = {(int(cell[0]), int(cell[1])) for cell in cells}
    if not unique:
        raise ValueError("形状には1マス以上必要です。")
    min_x = min(cell[0] for cell in unique)
    min_y = min(cell[1] for cell in unique)
    normalized = sorted((x - min_x, y - min_y) for x, y in unique)
    if any(x < 0 or y < 0 or x >= 5 or y >= 5 for x, y in normalized):
        raise ValueError("形状は5×5以内で指定してください。")
    return [[x, y] for x, y in normalized]


def infer_part_type(name: str) -> str:
    compact = re.sub(r"\s+", "", str(name)).upper()
    if re.search(r"(?:HP|アタック|ラピッド|チャージ)[+＋]\d+", compact):
        return "plus"
    return "program"


def sample_shape(program: dict) -> dict:
    name = str(program.get("name", ""))
    seed = sum((index + 1) * ord(character) for index, character in enumerate(name))
    normal = list(SAMPLE_PATTERNS[seed % len(SAMPLE_PATTERNS)])
    compressed = list(normal)
    if program.get("compression_supported") and len(compressed) > 1:
        compressed = compressed[:-1]
    return {
        "part_type": infer_part_type(name),
        "normal": normalize_shape(normal),
        "compressed": normalize_shape(compressed),
        "sample": True,
    }


class NaviCustShapeStore:
    def __init__(self, user_dir: Optional[Path] = None) -> None:
        self.user_dir = Path(user_dir) if user_dir else default_user_dir()
        self.path = self.user_dir / "navicust_shapes.json"
        self.payload: dict = {}
        self.reload()

    def reload(self) -> None:
        self.payload = read_json(self.path, {"schema_version": 1, "shapes": {}})

    def get(self, program: dict) -> dict:
        custom = self.payload.get("shapes", {}).get(shape_key(program))
        if not custom:
            return sample_shape(program)
        result = deepcopy(custom)
        result["normal"] = normalize_shape(result.get("normal") or [(0, 0)])
        result["compressed"] = normalize_shape(result.get("compressed") or result["normal"])
        result["part_type"] = result.get("part_type") or infer_part_type(program.get("name", ""))
        result["sample"] = False
        return result

    def save(
        self,
        program: dict,
        normal: Iterable[Sequence[int]],
        compressed: Iterable[Sequence[int]],
        part_type: str,
    ) -> dict:
        if part_type not in ("program", "plus"):
            raise ValueError("パーツ種別が不正です。")
        record = {
            "part_type": part_type,
            "normal": normalize_shape(normal),
            "compressed": normalize_shape(compressed),
        }
        self.payload.setdefault("shapes", {})[shape_key(program)] = record
        write_json_atomic(self.path, self.payload)
        self.reload()
        return self.get(program)

    def reset(self, program: dict) -> dict:
        shapes = self.payload.setdefault("shapes", {})
        shapes.pop(shape_key(program), None)
        write_json_atomic(self.path, self.payload)
        self.reload()
        return self.get(program)


def rotate_shape(cells: Iterable[Sequence[int]]) -> List[List[List[int]]]:
    current = [(int(cell[0]), int(cell[1])) for cell in cells]
    variants: List[List[List[int]]] = []
    seen = set()
    for _ in range(4):
        normalized = normalize_shape(current)
        signature = tuple((cell[0], cell[1]) for cell in normalized)
        if signature not in seen:
            variants.append(normalized)
            seen.add(signature)
        current = [(-y, x) for x, y in current]
    return variants


def allowed_cells(version: int, allow_exe6_overhang: bool) -> Set[Cell]:
    cells = {(x, y) for x in range(5) for y in range(5)}
    if version == 6 and allow_exe6_overhang:
        cells.update({(x, -1) for x in range(5)})
        cells.update({(x, 5) for x in range(5)})
        cells.update({(-1, y) for y in range(5)})
        cells.update({(5, y) for y in range(5)})
    return cells


def _placement_options(
    item: dict,
    shape: dict,
    version: int,
    allow_exe6_overhang: bool,
) -> List[dict]:
    allowed = allowed_cells(version, allow_exe6_overhang)
    selected = shape["compressed"] if item.get("compressed") else shape["normal"]
    options = []
    for rotation, variant in enumerate(rotate_shape(selected)):
        width = max(cell[0] for cell in variant) + 1
        height = max(cell[1] for cell in variant) + 1
        min_coord = -1 if version == 6 and allow_exe6_overhang else 0
        max_coord = 5 if version == 6 and allow_exe6_overhang else 4
        for top in range(min_coord, max_coord - height + 2):
            for left in range(min_coord, max_coord - width + 2):
                cells = {(left + cell[0], top + cell[1]) for cell in variant}
                if not cells.issubset(allowed):
                    continue
                touches_line = any(y == 2 for _x, y in cells)
                if shape["part_type"] == "program" and not touches_line:
                    continue
                if shape["part_type"] == "plus" and touches_line:
                    continue
                outside = sum(1 for x, y in cells if not (0 <= x < 5 and 0 <= y < 5))
                center_distance = sum(abs(x - 2) + abs(y - 2) for x, y in cells)
                options.append(
                    {
                        "cells": cells,
                        "rotation": rotation * 90,
                        "outside": outside,
                        "score": (outside, rotation != 0, center_distance, top, left),
                    }
                )
    options.sort(key=lambda option: option["score"])
    return options


def _adjacent_same_color(cells: Set[Cell], color: str, occupied: Dict[Cell, dict]) -> bool:
    for x, y in cells:
        for neighbor in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
            existing = occupied.get(neighbor)
            if existing and existing.get("color") == color and neighbor not in cells:
                return True
    return False


def _same_color_adjacency_indices(placements: Sequence[dict]) -> Set[int]:
    occupied: Dict[Cell, int] = {}
    for index, placement in enumerate(placements):
        for x, y in placement.get("cells", []):
            occupied[(int(x), int(y))] = index
    affected: Set[int] = set()
    for index, placement in enumerate(placements):
        color = str(placement.get("color") or "")
        if not color:
            continue
        for x, y in placement.get("cells", []):
            for neighbor in ((int(x) - 1, int(y)), (int(x) + 1, int(y)), (int(x), int(y) - 1), (int(x), int(y) + 1)):
                other_index = occupied.get(neighbor)
                if other_index is None or other_index == index:
                    continue
                if str(placements[other_index].get("color") or "") == color:
                    affected.update((index, other_index))
    return affected


def _solve(
    prepared: List[dict],
    strict_colors: bool,
    step_limit: int = 250000,
) -> Optional[List[dict]]:
    prepared = sorted(prepared, key=lambda item: (len(item["options"]), -item["area"], item["index"]))
    occupied: Dict[Cell, dict] = {}
    result: List[dict] = []
    steps = [0]

    def visit(position: int) -> bool:
        if position >= len(prepared):
            return True
        if steps[0] >= step_limit:
            return False
        current = prepared[position]
        for option in current["options"]:
            steps[0] += 1
            cells = option["cells"]
            if any(cell in occupied for cell in cells):
                continue
            if strict_colors and _adjacent_same_color(cells, current["item"].get("color", ""), occupied):
                continue
            placement = {
                "index": current["index"],
                "program_id": current["item"].get("id"),
                "name": current["item"].get("name"),
                "color": current["item"].get("color"),
                "compressed": bool(current["item"].get("compressed")),
                "part_type": current["shape"]["part_type"],
                "sample_shape": bool(current["shape"].get("sample")),
                "rotation": option["rotation"],
                "cells": [[x, y] for x, y in sorted(cells, key=lambda cell: (cell[1], cell[0]))],
                "outside_cells": option["outside"],
            }
            result.append(placement)
            marker = {"color": current["item"].get("color", ""), "id": current["item"].get("id")}
            for cell in cells:
                occupied[cell] = marker
            if visit(position + 1):
                return True
            for cell in cells:
                occupied.pop(cell, None)
            result.pop()
        return False

    if visit(0):
        return sorted(result, key=lambda placement: placement["index"])
    return None


def place_navicust(
    version: int,
    items: Sequence[dict],
    shape_store: NaviCustShapeStore,
    allow_exe6_overhang: bool = True,
) -> dict:
    if not items:
        return {
            "placed": True,
            "bug_free": True,
            "version": version,
            "allow_exe6_overhang": bool(version == 6 and allow_exe6_overhang),
            "placements": [],
            "bugs": [],
            "warnings": [],
        }
    prepared = []
    for index, item in enumerate(items):
        shape = shape_store.get(item)
        options = _placement_options(item, shape, version, allow_exe6_overhang)
        selected = shape["compressed"] if item.get("compressed") else shape["normal"]
        if not options:
            return {
                "placed": False,
                "bug_free": False,
                "version": version,
                "allow_exe6_overhang": bool(version == 6 and allow_exe6_overhang),
                "placements": [],
                "bugs": [],
                "warnings": ["{}をプログラムライン規則内に配置できません。".format(item.get("name"))],
            }
        prepared.append(
            {
                "index": index,
                "item": item,
                "shape": shape,
                "area": len(selected),
                "options": options,
            }
        )

    colors = {str(item.get("color")) for item in items if item.get("color")}
    warnings = []
    bugs = []
    placements = _solve(prepared, strict_colors=True)
    if placements is None:
        placements = _solve(prepared, strict_colors=False)
    if placements is None:
        return {
            "placed": False,
            "bug_free": False,
            "version": version,
            "allow_exe6_overhang": bool(version == 6 and allow_exe6_overhang),
            "placements": [],
            "bugs": [],
            "warnings": ["現在の形状では盤面へ配置できません。形状を編集してください。"],
        }
    if len(colors) > 4:
        warnings.append("使用色が4色を超えるため、色数バグが発生します。")
        bugs.append(color_limit_bug(version, len(colors)))
    adjacent_indices = _same_color_adjacency_indices(placements)
    if adjacent_indices:
        warnings.append("同色パーツが隣接しているため、該当パーツ由来のバグが発生します。")
        for index in sorted(adjacent_indices):
            bugs.append(
                layout_part_bug(
                    version,
                    placements[index],
                    "same_color_adjacency",
                    "同色パーツ同士が隣接",
                )
            )
    outside_placements = [placement for placement in placements if placement["outside_cells"]]
    if outside_placements:
        warnings.append("EXE6の1マスはみ出しを使用しているため、該当パーツ由来のバグが発生します。")
        for placement in outside_placements:
            bugs.append(
                layout_part_bug(
                    version,
                    placement,
                    "exe6_overhang",
                    "ナビカス領域から{}マスはみ出し".format(placement["outside_cells"]),
                )
            )
    sample_names = [placement["name"] for placement in placements if placement["sample_shape"]]
    if sample_names:
        warnings.append("サンプル形状を使用: {}".format("、".join(dict.fromkeys(sample_names))))
    return {
        "placed": True,
        "bug_free": not bugs,
        "version": version,
        "allow_exe6_overhang": bool(version == 6 and allow_exe6_overhang),
        "placements": placements,
        "bugs": bugs,
        "warnings": warnings,
    }
