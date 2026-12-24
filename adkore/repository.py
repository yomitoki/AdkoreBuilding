"""Load bundled reference data and user-maintained additions."""

from __future__ import annotations

import json
import os
import shutil
from copy import deepcopy
from pathlib import Path
from typing import Dict, Iterable, List, Optional


VERSIONS = tuple(range(1, 7))


def project_root() -> Path:
    return Path(__file__).resolve().parent.parent


def default_user_dir() -> Path:
    override = os.environ.get("ADKORE_USER_DATA_DIR")
    if override:
        return Path(override)
    root = os.environ.get("APPDATA")
    return (Path(root) if root else Path.home()) / "AdkoreBuilding"


def empty_custom_data() -> dict:
    keys = {str(version): [] for version in VERSIONS}
    return {
        "schema_version": 1,
        "chips": deepcopy(keys),
        "programs": deepcopy(keys),
        "patch_cards": deepcopy(keys),
    }


def read_json(path: Path, fallback: Optional[dict] = None) -> dict:
    if not path.exists():
        if fallback is None:
            raise FileNotFoundError(str(path))
        return deepcopy(fallback)
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def write_json_atomic(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    if path.exists():
        try:
            shutil.copy2(str(path), str(path.with_suffix(path.suffix + ".bak")))
        except OSError:
            pass
    temporary.replace(path)


def validate_build_payload(payload: object) -> dict:
    """Validate and normalize a build imported from JSON."""

    if not isinstance(payload, dict):
        raise ValueError("構築JSONのルートはオブジェクトである必要があります。")
    try:
        version = int(payload.get("version", 0))
    except (TypeError, ValueError):
        raise ValueError("作品番号が不正です。")
    if version not in VERSIONS:
        raise ValueError("作品番号は1～6で指定してください。")

    folder = payload.get("folder", [])
    if not isinstance(folder, list) or any(not isinstance(item, dict) for item in folder):
        raise ValueError("folderはチップ情報の配列である必要があります。")
    normalized_folder = []
    for item in folder:
        if not str(item.get("id") or "").strip():
            raise ValueError("folder内のチップにidがありません。")
        current = deepcopy(item)
        try:
            current["quantity"] = max(0, int(current.get("quantity", 0)))
        except (TypeError, ValueError):
            raise ValueError("folder内の枚数が不正です。")
        normalized_folder.append(current)

    abilities = payload.get("abilities", [])
    if not isinstance(abilities, list):
        raise ValueError("abilitiesは配列である必要があります。")
    selected_candidate = payload.get("selected_candidate")
    if selected_candidate is not None and not isinstance(selected_candidate, dict):
        raise ValueError("selected_candidateが不正です。")

    default_rule = "シニア" if version >= 4 else "通常"
    allowed_rules = ("シニア", "マスターズ") if version >= 4 else ("通常",)
    rule_class = str(payload.get("rule_class") or default_rule)
    if rule_class not in allowed_rules:
        rule_class = default_rule

    result = deepcopy(payload)
    result.update(
        {
            "name": str(payload.get("name") or "読み込んだ構築").strip() or "読み込んだ構築",
            "version": version,
            "rule_class": rule_class,
            "charge_shot": str(payload.get("charge_shot") or ""),
            "abilities": [str(value) for value in abilities if str(value).strip()],
            "folder": normalized_folder,
            "selected_candidate": deepcopy(selected_candidate),
            "notes": str(payload.get("notes") or ""),
        }
    )
    return result


def merge_by_id(base: Iterable[dict], additions: Iterable[dict]) -> List[dict]:
    merged: Dict[str, dict] = {}
    order: List[str] = []
    for record in list(base) + list(additions):
        record_id = str(record.get("id") or "").strip()
        if not record_id:
            continue
        if record_id not in merged:
            order.append(record_id)
        merged[record_id] = dict(record)
    return [merged[record_id] for record_id in order]


class DataRepository:
    def __init__(self, resource_dir: Optional[Path] = None, user_dir: Optional[Path] = None) -> None:
        self.resource_dir = Path(resource_dir) if resource_dir else project_root() / "data"
        self.user_dir = Path(user_dir) if user_dir else default_user_dir()
        self.custom_path = self.user_dir / "custom_data.json"
        self.reference: dict = {}
        self.patch_data: dict = {}
        self.custom: dict = {}
        self.reload()

    def ensure_custom_file(self) -> None:
        if not self.custom_path.exists():
            write_json_atomic(self.custom_path, empty_custom_data())

    def reload(self) -> None:
        self.reference = read_json(self.resource_dir / "reference_data.json")
        self.patch_data = read_json(self.resource_dir / "patch_cards.json")
        self.ensure_custom_file()
        self.custom = read_json(self.custom_path, empty_custom_data())

    def _merged(self, section: str, version: int) -> List[dict]:
        key = str(version)
        if section == "patch_cards":
            base = self.patch_data.get("cards", {}).get(key, [])
        else:
            base = self.reference.get(section, {}).get(key, [])
        custom = self.custom.get(section, {}).get(key, [])
        return merge_by_id(base, custom)

    def chips(self, version: int) -> List[dict]:
        return self._merged("chips", version)

    def programs(self, version: int) -> List[dict]:
        return self._merged("programs", version)

    def patch_cards(self, version: int, include_banned: bool = False) -> List[dict]:
        cards = self._merged("patch_cards", version)
        if include_banned:
            return cards
        return [card for card in cards if not card.get("banned", False)]

    def ability_options(self, version: int, include_cards: bool) -> List[str]:
        values = []
        for program in self.programs(version):
            values.extend(program.get("traits") or [program.get("name", "")])
        if include_cards:
            for card in self.patch_cards(version):
                values.extend(card.get("traits", []))
        ordered = []
        seen = set()
        for value in values:
            text = str(value).strip()
            if not text or text in seen:
                continue
            seen.add(text)
            ordered.append(text)
        return ordered

    def charge_shot_options(self, version: int) -> List[str]:
        values = {
            str(card.get("charge_shot")).strip()
            for card in self.patch_cards(version)
            if card.get("charge_shot")
        }
        return sorted(value for value in values if value)

    def add_custom_chip(
        self,
        version: int,
        name: str,
        code: str,
        chip_class: Optional[str] = None,
        mb: Optional[int] = None,
    ) -> dict:
        name = name.strip()
        code = code.strip().upper()
        if not name or not code:
            raise ValueError("チップ名とコードは必須です。")
        existing_ids = {item.get("id") for item in self.chips(version)}
        serial = 1
        while True:
            record_id = "custom-exe{}-chip-{:04d}".format(version, serial)
            if record_id not in existing_ids:
                break
            serial += 1
        record = {
            "id": record_id,
            "version": version,
            "number": None,
            "name": name,
            "code": code,
            "chip_class": chip_class or None,
            "mb": mb,
            "is_event": False,
            "source": "custom_data.json",
        }
        self.custom.setdefault("chips", {}).setdefault(str(version), []).append(record)
        write_json_atomic(self.custom_path, self.custom)
        self.reload()
        return record

    def delete_custom_chip(self, version: int, record_id: str) -> bool:
        records = self.custom.setdefault("chips", {}).setdefault(str(version), [])
        remaining = [record for record in records if record.get("id") != record_id]
        if len(remaining) == len(records):
            return False
        self.custom["chips"][str(version)] = remaining
        write_json_atomic(self.custom_path, self.custom)
        self.reload()
        return True

    def custom_chips(self, version: Optional[int] = None) -> List[dict]:
        if version is not None:
            return list(self.custom.get("chips", {}).get(str(version), []))
        values: List[dict] = []
        for key in sorted(self.custom.get("chips", {}), key=int):
            values.extend(self.custom["chips"].get(key, []))
        return values


class BuildStore:
    def __init__(self, user_dir: Optional[Path] = None) -> None:
        self.user_dir = Path(user_dir) if user_dir else default_user_dir()
        self.path = self.user_dir / "builds.json"

    def _payload(self) -> dict:
        return read_json(self.path, {"schema_version": 1, "builds": []})

    def list_builds(self) -> List[dict]:
        builds = self._payload().get("builds", [])
        return sorted(builds, key=lambda item: item.get("updated_at", ""), reverse=True)

    def get(self, build_id: str) -> Optional[dict]:
        for build in self._payload().get("builds", []):
            if build.get("id") == build_id:
                return deepcopy(build)
        return None

    def save(self, build: dict) -> dict:
        payload = self._payload()
        records = payload.setdefault("builds", [])
        saved = deepcopy(build)
        replaced = False
        for index, current in enumerate(records):
            if current.get("id") == saved.get("id"):
                records[index] = saved
                replaced = True
                break
        if not replaced:
            records.append(saved)
        write_json_atomic(self.path, payload)
        return deepcopy(saved)

    def delete(self, build_id: str) -> bool:
        payload = self._payload()
        records = payload.setdefault("builds", [])
        remaining = [build for build in records if build.get("id") != build_id]
        if len(remaining) == len(records):
            return False
        payload["builds"] = remaining
        write_json_atomic(self.path, payload)
        return True
