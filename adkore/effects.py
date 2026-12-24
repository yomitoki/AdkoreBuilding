"""Resolve NaviCust and patch-card effects, drawbacks, and bugs."""

from __future__ import annotations

import re
import unicodedata
from copy import deepcopy
from typing import List


def _compact(value: object) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(value or ""))).lower()


def is_bug_stopper(value: object) -> bool:
    return "バグストッパー" in _compact(value)


_MOVEMENT_BUG = {
    "スーパーアーマー",
    "ファーストバリア",
    "シールド",
    "リフレクト",
    "カワリミマジック",
    "アンダーシャツ",
    "ボディパック",
    "ソウルクリーナー",
}
_KOKORO_BUG = {"ユーモアセンス", "リズミカルポエム", "ダンディズム", "ソウルタイム+1"}
_PANEL_BUG = {"フロートシューズ", "エアシューズ", "スリップランナー", "オートランニング", "セルフリカバリー"}
_CUSTOM_BUG = {
    "カスタム1",
    "カスタム2",
    "メガフォルダ1",
    "メガフォルダ2",
    "ギガフォルダ1",
    "サーチシャッフル",
    "ナンバーオープン",
    "フォルダパック1",
    "フォルダパック2",
}
_ENCOUNTER_BUG = {"シノビダッシュ", "オイルボディ", "アイムフィッシュ", "バッテリーモード", "ジャングルランド"}
_RESULT_BUG = {"コレクターズアイ", "ミリオネア"}
_BUSTER_BUG = {"アタック+1", "ラピッド+1", "チャージ+1", "アタックMAX", "ラピッドMAX", "チャージMAX", "バスターパック", "バスターMAX"}
_SUPPORT_BUG = {"ラッシュサポート", "ビートサポート", "タンゴサポート"}


def navicust_bug_spec(version: int, program_name: str) -> dict:
    """Return the battle effect of a placement bug caused by one part.

    EXE5/6 names and effects follow the verified category lists. EXE3/4 use
    their corresponding broader category names where the later games differ.
    """

    name = str(program_name or "")
    compact = _compact(name)
    if name in _MOVEMENT_BUG:
        if version == 4:
            return {"name": "プレイヤー操作バグ", "effect": "混乱または前後への強制移動が発生"}
        return {"name": "移動バグ", "effect": "移動時に障害物をすり抜けてエリア端まで移動"}
    if name in _KOKORO_BUG:
        return {"name": "ココロバグ", "effect": "ココロウインドウがランダムに変化"}
    if name in _PANEL_BUG:
        return {"name": "パネルバグ", "effect": "移動前のパネルが確率でヒビ等に変化"}
    if name in _CUSTOM_BUG:
        if version == 6:
            return {"name": "カスタムオープンバグ", "effect": "ターン経過でカスタム画面の選択枚数が減少"}
        return {"name": "カスタムダメージバグ", "effect": "カスタム画面へ移るたびにHPが減少"}
    if name in _ENCOUNTER_BUG:
        return {"name": "エンカウントバグ", "effect": "フィールドのエンカウント率が最大化"}
    if name in _RESULT_BUG:
        return {"name": "リザルトバグ", "effect": "リザルトの入手データがゼニーのみになる"}
    if name in _BUSTER_BUG:
        return {"name": "バスター空撃ちバグ", "effect": "バスターが確率で空撃ちまたはCS暴発になる"}
    if re.fullmatch(r"HP\+\d+", compact, re.IGNORECASE):
        if version == 5:
            return {"name": "ダメージHPバグ", "effect": "のけぞるたびにバトルHPバグのレベルが上昇"}
        return {"name": "バトルHPバグ", "effect": "バトル中にHPが徐々に減少"}
    if name in _SUPPORT_BUG:
        return {"name": "サポートバグ", "effect": "組み込んだサポート系プログラムが発動しない"}
    return {"name": "ナビカスバグ", "effect": "{}の配置ルール違反によるバグが発生".format(name or "パーツ")}


def layout_part_bug(version: int, placement: dict, rule: str, trigger: str) -> dict:
    spec = navicust_bug_spec(version, str(placement.get("name") or ""))
    return {
        "code": "{}:{}".format(rule, placement.get("program_id") or placement.get("index")),
        "source_type": "ナビカス",
        "source_name": placement.get("name") or "不明なパーツ",
        "name": spec["name"],
        "effect": spec["effect"],
        "trigger": trigger,
        "suppressible": True,
    }


def color_limit_bug(version: int, color_count: int) -> dict:
    if version in (5, 6):
        level = 1 if color_count == 5 else 2
        name = "ステータスバグ Lv{}".format(level)
        effect = "バトル開始時から一定時間、混乱・ブラインド等の状態がランダムに発生"
    else:
        name = "色数バグ"
        effect = "使用可能な4色を超えたことによるナビカスバグが発生"
    return {
        "code": "color_limit",
        "source_type": "ナビカス",
        "source_name": "全体",
        "name": name,
        "effect": effect,
        "trigger": "使用色が{}色（上限4色）".format(color_count),
        "suppressible": True,
    }


def classify_patch_effect(value: object) -> dict:
    """Classify one raw patch-card string without discarding its wording."""

    text = str(value or "").strip()
    compact = _compact(text)
    if not text:
        return {"kind": "effect", "suppressible": False}

    # These contain the word "bug" but are attacks/effects applied to the opponent.
    opponent_or_named_effect = (
        "バグストッパー" in compact
        or "バグボム" in compact
        or compact.startswith("csにhpバグ")
    )
    known_behavior_bug = any(
        marker in compact
        for marker in (
            "いどうで",
            "バスターからうち",
            "cs暴発",
            "カスタムダメージ",
        )
    )
    named_bug = "バグ" in compact and not opponent_or_named_effect
    if named_bug or known_behavior_bug:
        return {"kind": "bug", "suppressible": True}

    direct_drawback = bool(re.search(r"(?:^|[^+＋])[-−]\s*\d", text)) or "off" in compact
    direct_drawback = direct_drawback or any(
        marker in compact for marker in ("ダメージこんらん", "ダメージもうもく")
    )
    if direct_drawback:
        return {"kind": "drawback", "suppressible": False}
    return {"kind": "effect", "suppressible": False}


def patch_card_effects(card: dict) -> List[dict]:
    output: List[dict] = []
    seen = set()
    for value in list(card.get("parameters") or []) + list(card.get("abilities") or []):
        text = str(value or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        classification = classify_patch_effect(text)
        output.append(
            {
                "source_type": "改造カード",
                "source_name": card.get("name") or card.get("id") or "不明なカード",
                "text": text,
                "kind": classification["kind"],
                "suppressible": classification["suppressible"],
            }
        )
    return output


def _active_navicust_stopper(candidate: dict) -> bool:
    layout = candidate.get("navicust_layout")
    if layout is None:
        return any(is_bug_stopper(item.get("name")) for item in candidate.get("navicust", []))
    if not layout.get("placed"):
        return False
    for placement in layout.get("placements", []):
        if not is_bug_stopper(placement.get("name")):
            continue
        if placement.get("part_type") == "program" and any(int(cell[1]) == 2 for cell in placement.get("cells", [])):
            return True
    return False


def resolve_candidate_effects(candidate: dict) -> dict:
    """Resolve raw effects into active bugs, suppressed bugs, and drawbacks."""

    effects: List[dict] = []
    drawbacks: List[dict] = []
    patch_bugs: List[dict] = []
    disabled_effects: List[dict] = []
    stopper_sources: List[str] = []

    for program in candidate.get("navicust", []):
        effects.append(
            {
                "source_type": "ナビカス",
                "source_name": program.get("name") or "不明なパーツ",
                "source_id": program.get("id"),
                "text": program.get("name") or "不明なパーツ",
            }
        )
    if _active_navicust_stopper(candidate):
        stopper_sources.append("ナビカス: バグストッパー")

    for card in candidate.get("patch_cards", []):
        for record in patch_card_effects(card):
            if record["kind"] == "bug":
                patch_bugs.append(record)
            elif record["kind"] == "drawback":
                drawbacks.append(record)
            else:
                effects.append(record)
                if is_bug_stopper(record.get("text")):
                    stopper_sources.append("改造カード: {}".format(record["source_name"]))

    layout = candidate.get("navicust_layout") or {}
    line_rule_bugs: List[dict] = []
    disabled_program_ids = set()
    for placement in layout.get("placements", []):
        touches_line = any(int(cell[1]) == 2 for cell in placement.get("cells", []))
        if placement.get("part_type") == "program" and not touches_line:
            disabled_program_ids.add(placement.get("program_id"))
            disabled_effects.append(
                {
                    "source_type": "ナビカス",
                    "source_name": placement.get("name") or "不明なパーツ",
                    "text": "プログラムラインを通っていないため効果なし",
                }
            )
            line_rule_bugs.append(
                layout_part_bug(
                    int(candidate.get("version") or layout.get("version") or 0),
                    placement,
                    "program_off_line",
                    "プログラムパーツがプログラムラインを通っていない",
                )
            )
        elif placement.get("part_type") == "plus" and touches_line:
            line_rule_bugs.append(
                layout_part_bug(
                    int(candidate.get("version") or layout.get("version") or 0),
                    placement,
                    "plus_on_line",
                    "プラスパーツがプログラムラインに触れている",
                )
            )

    if disabled_program_ids:
        effects = [
            item
            for item in effects
            if not (item.get("source_type") == "ナビカス" and item.get("source_id") in disabled_program_ids)
        ]

    bugs = [deepcopy(item) for item in layout.get("bugs", [])] + line_rule_bugs + patch_bugs
    stopper_sources = list(dict.fromkeys(stopper_sources))
    stopper_active = bool(stopper_sources)
    active_bugs = []
    suppressed_bugs = []
    for bug in bugs:
        if stopper_active and bug.get("suppressible", False):
            suppressed_bugs.append(bug)
        else:
            active_bugs.append(bug)

    return {
        "bug_stopper_active": stopper_active,
        "bug_stopper_sources": stopper_sources,
        "bug_stopper_effect": "抑制可能なナビカス／改造カード由来のバグを無効化",
        "effects": effects,
        "drawbacks": drawbacks,
        "active_bugs": active_bugs,
        "suppressed_bugs": suppressed_bugs,
        "disabled_effects": disabled_effects,
        "effective_bug_free": not active_bugs,
    }


def annotate_candidate_effects(candidate: dict) -> dict:
    candidate["effect_summary"] = resolve_candidate_effects(candidate)
    return candidate["effect_summary"]


def effect_record_label(record: dict) -> str:
    source = "{}: {}".format(record.get("source_type", "効果"), record.get("source_name", "不明"))
    if record.get("text"):
        if str(record.get("text")) == str(record.get("source_name")):
            return source
        return "{} → {}".format(source, record["text"])
    detail = record.get("name") or "バグ"
    if record.get("effect"):
        detail = "{}（{}）".format(detail, record["effect"])
    if record.get("trigger"):
        detail = "{} / 条件: {}".format(detail, record["trigger"])
    return "{} → {}".format(source, detail)
