"""Candidate generation for Navi Customizer and patch-card combinations."""

from __future__ import annotations

import re
import unicodedata
from copy import deepcopy
from typing import Dict, Iterable, List, Sequence, Tuple

from .effects import effect_record_label

def normalize(value: object) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).lower()
    text = text.replace("チャージショット", "cs")
    text = text.replace("溜め", "ため")
    text = text.replace("ファースト", "f")
    return re.sub(r"[\s・_]+", "", text)


def trait_matches(query: str, traits: Iterable[object]) -> bool:
    expected = normalize(query)
    if not expected:
        return False
    normalized_traits = [normalize(value) for value in traits if value]
    if expected in normalized_traits:
        return True
    if any(character.isdigit() for character in expected):
        return False
    return any(
        len(expected) >= 4
        and len(candidate) >= 4
        and (expected in candidate or candidate in expected)
        for candidate in normalized_traits
    )


def record_traits(record: dict) -> List[str]:
    values = list(record.get("traits") or [])
    if record.get("name"):
        values.append(record["name"])
    return [str(value) for value in values if value]


def matching_programs(query: str, programs: Sequence[dict]) -> List[dict]:
    return [program for program in programs if trait_matches(query, record_traits(program))]


def _program_combinations(
    abilities: Sequence[str], programs: Sequence[dict], maximum: int = 36
) -> Tuple[List[Tuple[dict, ...]], List[str]]:
    combinations: List[Tuple[dict, ...]] = [tuple()]
    missing: List[str] = []
    for ability in abilities:
        providers = matching_programs(ability, programs)
        if not providers:
            missing.append(ability)
            continue
        expanded: List[Tuple[dict, ...]] = []
        seen = set()
        for existing in combinations:
            existing_ids = {item.get("id") for item in existing}
            if any(trait_matches(ability, record_traits(item)) for item in existing):
                signature = tuple(sorted(str(item.get("id")) for item in existing))
                if signature not in seen:
                    expanded.append(existing)
                    seen.add(signature)
                continue
            for provider in providers:
                items = existing if provider.get("id") in existing_ids else existing + (provider,)
                signature = tuple(sorted(str(item.get("id")) for item in items))
                if signature in seen:
                    continue
                expanded.append(items)
                seen.add(signature)
                if len(expanded) >= maximum:
                    break
            if len(expanded) >= maximum:
                break
        combinations = expanded or combinations
    ordered = []
    for combination in combinations[:maximum]:
        ordered.append(
            tuple(
                sorted(
                    combination,
                    key=lambda item: (
                        item.get("number") is None,
                        item.get("number") if item.get("number") is not None else 10**9,
                    ),
                )
            )
        )
    return ordered, missing


def _compression_variants(programs: Sequence[dict]) -> List[List[dict]]:
    if not programs:
        return [[]]
    compressible = [bool(program.get("compression_supported", False)) for program in programs]
    modes: List[Tuple[bool, ...]] = [tuple(compressible)]
    for index, supported in enumerate(compressible):
        if supported:
            variant = list(compressible)
            variant[index] = False
            modes.append(tuple(variant))
    modes.append(tuple(False for _ in programs))

    output: List[List[dict]] = []
    seen = set()
    for mode in modes:
        if mode in seen:
            continue
        seen.add(mode)
        items = []
        for program, compressed in zip(programs, mode):
            item = deepcopy(program)
            item["compressed"] = bool(compressed)
            items.append(item)
        output.append(items)
    return output


def _card_cover(card: dict, abilities: Sequence[str], charge_shot: str) -> int:
    mask = 0
    traits = record_traits(card)
    for index, ability in enumerate(abilities):
        if trait_matches(ability, traits):
            mask |= 1 << index
    if charge_shot and trait_matches(charge_shot, [card.get("charge_shot", "")] + traits):
        mask |= 1 << len(abilities)
    return mask


def _valid_card_addition(version: int, state: dict, card: dict) -> bool:
    if card.get("id") in state["ids"]:
        return False
    if version == 4:
        address = card.get("address")
        return not address or address not in state["addresses"]
    capacity = int(card.get("capacity_mb") or 0)
    return state["capacity"] + capacity <= 80


def _card_states(
    version: int,
    abilities: Sequence[str],
    charge_shot: str,
    cards: Sequence[dict],
    maximum: int = 48,
) -> List[dict]:
    relevant = []
    for card in cards:
        cover = _card_cover(card, abilities, charge_shot)
        if cover:
            relevant.append((card, cover))
    relevant.sort(
        key=lambda item: (
            -bin(item[1]).count("1"),
            int(item[0].get("capacity_mb") or 0),
            item[0].get("name", ""),
        )
    )

    initial = {"mask": 0, "cards": tuple(), "ids": frozenset(), "capacity": 0, "addresses": frozenset()}
    states: Dict[tuple, List[dict]] = {(0, tuple() if version == 4 else None): [initial]}
    for card, cover in relevant:
        additions: List[dict] = []
        for bucket in list(states.values()):
            for state in list(bucket):
                if not _valid_card_addition(version, state, card):
                    continue
                address = card.get("address")
                additions.append(
                    {
                        "mask": state["mask"] | cover,
                        "cards": state["cards"] + (card,),
                        "ids": state["ids"] | {card.get("id")},
                        "capacity": state["capacity"] + int(card.get("capacity_mb") or 0),
                        "addresses": state["addresses"] | ({address} if address else set()),
                    }
                )
        for state in additions:
            key = (
                state["mask"],
                tuple(sorted(state["addresses"])) if version == 4 else None,
            )
            bucket = states.setdefault(key, [])
            signature = tuple(sorted(str(value) for value in state["ids"]))
            if any(tuple(sorted(str(value) for value in item["ids"])) == signature for item in bucket):
                continue
            bucket.append(state)
            bucket.sort(key=lambda item: (len(item["cards"]), item["capacity"]))
            del bucket[6:]

        if len(states) > 2500:
            ranked_keys = sorted(
                states,
                key=lambda key: (
                    -bin(key[0]).count("1"),
                    min(len(item["cards"]) for item in states[key]),
                    min(item["capacity"] for item in states[key]),
                ),
            )[:1500]
            states = {key: states[key] for key in ranked_keys}

    flattened = [state for bucket in states.values() for state in bucket]
    flattened.sort(
        key=lambda item: (
            -bin(item["mask"]).count("1"),
            len(item["cards"]),
            item["capacity"],
        )
    )
    return flattened[:maximum]


def _candidate_notes(version: int, rule_class: str, has_programs: bool) -> List[str]:
    notes = []
    if has_programs:
        if version == 4:
            notes.append("EXE4は圧縮なしとして出力します。")
        else:
            notes.append("圧縮候補を優先し、圧縮なし候補も併記します。")
    if rule_class == "シニア":
        notes.append("CSはスタイル／ソウル／クロス等の本体設定として扱います。")
    return notes


def generate_candidates(
    version: int,
    rule_class: str,
    charge_shot: str,
    abilities: Sequence[str],
    programs: Sequence[dict],
    patch_cards: Sequence[dict],
    maximum: int = 80,
) -> List[dict]:
    requested = list(dict.fromkeys(value.strip() for value in abilities if value.strip()))
    charge_shot = charge_shot.strip()
    use_cards = version >= 4 and rule_class == "マスターズ"
    if version < 3:
        return []

    candidates: List[dict] = []
    if use_cards:
        states = _card_states(version, requested, charge_shot, patch_cards)
    else:
        states = [{"mask": 0, "cards": tuple(), "capacity": 0, "addresses": frozenset()}]

    for card_state in states:
        residual = [
            ability
            for index, ability in enumerate(requested)
            if not (card_state["mask"] & (1 << index))
        ]
        program_sets, program_missing = _program_combinations(residual, programs)
        cs_missing = bool(
            use_cards
            and charge_shot
            and not (card_state["mask"] & (1 << len(requested)))
        )
        for program_set in program_sets:
            covered_by_programs = [
                ability
                for ability in residual
                if any(trait_matches(ability, record_traits(program)) for program in program_set)
            ]
            covered_by_cards = [
                ability
                for index, ability in enumerate(requested)
                if card_state["mask"] & (1 << index)
            ]
            missing = list(program_missing)
            if cs_missing:
                missing.append("CS: {}".format(charge_shot))
            for navicust in _compression_variants(program_set):
                candidate = {
                    "id": "",
                    "version": version,
                    "rule_class": rule_class,
                    "charge_shot": charge_shot or None,
                    "charge_shot_verified": not cs_missing,
                    "navicust": navicust,
                    "patch_cards": [deepcopy(card) for card in card_state["cards"]],
                    "card_capacity_mb": card_state.get("capacity", 0),
                    "card_addresses": sorted(card_state.get("addresses", [])),
                    "covered_abilities": list(dict.fromkeys(covered_by_cards + covered_by_programs)),
                    "missing": list(dict.fromkeys(missing)),
                    "complete": not missing,
                    "notes": _candidate_notes(version, rule_class, bool(program_set)),
                }
                candidates.append(candidate)

    def ranking(item: dict) -> tuple:
        uncompressed = sum(1 for program in item["navicust"] if not program.get("compressed"))
        return (
            0 if item["complete"] else 1,
            len(item["missing"]),
            uncompressed,
            len(item["navicust"]),
            len(item["patch_cards"]),
            item.get("card_capacity_mb", 0),
        )

    candidates.sort(key=ranking)
    unique = []
    seen = set()
    for candidate in candidates:
        signature = (
            tuple((item.get("id"), item.get("compressed")) for item in candidate["navicust"]),
            tuple(item.get("id") for item in candidate["patch_cards"]),
            tuple(candidate["missing"]),
        )
        if signature in seen:
            continue
        seen.add(signature)
        candidate["id"] = "candidate-{:03d}".format(len(unique) + 1)
        unique.append(candidate)
        if len(unique) >= maximum:
            break
    return unique


def candidate_description(candidate: dict) -> str:
    lines = [
        "判定: {}".format("条件充足" if candidate.get("complete") else "不足あり"),
        "CS: {}".format(candidate.get("charge_shot") or "指定なし"),
        "",
        "ナビカス:",
    ]
    if candidate.get("navicust"):
        for program in candidate["navicust"]:
            mode = "圧縮" if program.get("compressed") else "圧縮なし"
            lines.append("  - {} [{}] ({})".format(program.get("name"), program.get("color", "?"), mode))
    else:
        lines.append("  - なし")
    lines.extend(["", "改造カード:"])
    if candidate.get("patch_cards"):
        for card in candidate["patch_cards"]:
            limit = card.get("address") or "{}MB".format(card.get("capacity_mb", 0))
            lines.append("  - {} ({})".format(card.get("name"), limit))
    else:
        lines.append("  - なし")
    if candidate.get("card_capacity_mb"):
        lines.append("  合計: {}MB / 80MB".format(candidate["card_capacity_mb"]))
    if candidate.get("card_addresses"):
        lines.append("  使用アドレス: {}".format(", ".join(candidate["card_addresses"])))
    layout = candidate.get("navicust_layout")
    if layout:
        lines.extend(
            [
                "",
                "盤面配置: {}".format("配置済み" if layout.get("placed") else "配置不可"),
            ]
        )
        if layout.get("placed"):
            summary = candidate.get("effect_summary") or {}
            if summary.get("active_bugs"):
                bug_status = "発生中"
            elif summary.get("suppressed_bugs"):
                bug_status = "バグストッパーで抑制"
            else:
                bug_status = "基本ルール内"
            lines.append("  構築バグ判定: {}".format(bug_status))
        for warning in layout.get("warnings", []):
            lines.append("  - {}".format(warning))
    summary = candidate.get("effect_summary") or {}
    if summary:
        lines.extend(["", "効果:"])
        if summary.get("effects"):
            lines.extend("  - {}".format(effect_record_label(item)) for item in summary["effects"])
        else:
            lines.append("  - なし")
        if summary.get("bug_stopper_active"):
            lines.extend(
                [
                    "",
                    "バグストッパー: 有効",
                    "  - {}".format(summary.get("bug_stopper_effect")),
                    "  - 発動元: {}".format("、".join(summary.get("bug_stopper_sources", []))),
                ]
            )
        if summary.get("drawbacks"):
            lines.extend(["", "デメリット（バグストッパー対象外）:"])
            lines.extend("  - {}".format(effect_record_label(item)) for item in summary["drawbacks"])
        if summary.get("active_bugs"):
            lines.extend(["", "発生バグ:"])
            lines.extend("  - {}".format(effect_record_label(item)) for item in summary["active_bugs"])
        if summary.get("suppressed_bugs"):
            lines.extend(["", "バグストッパーで抑制済み:"])
            lines.extend("  - {}".format(effect_record_label(item)) for item in summary["suppressed_bugs"])
        if summary.get("disabled_effects"):
            lines.extend(["", "無効な効果（バグストッパーでも復活しません）:"])
            lines.extend("  - {}".format(effect_record_label(item)) for item in summary["disabled_effects"])
    if candidate.get("missing"):
        lines.extend(["", "不足: {}".format(", ".join(candidate["missing"]))])
    if candidate.get("notes"):
        lines.extend(["", "注意:"] + ["  - {}".format(note) for note in candidate["notes"]])
    return "\n".join(lines)
