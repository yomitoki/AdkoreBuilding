"""Build a local patch-card data snapshot from public reference tables.

This script intentionally uses only the Python standard library so that the
snapshot can be refreshed without adding a project dependency.
"""

from __future__ import annotations

import argparse
import json
import re
import unicodedata
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple
from urllib.request import Request, urlopen


SOURCES = {
    4: "https://warewareguide.com/rockmanexe4/kaizou-card/",
    5: "https://exenetbattle.donburako.com/cardlistexe5.html",
    6: "https://exenetbattle.donburako.com/cardlistexe6.html",
}


class TableParser(HTMLParser):
    """Collect top-level rows from the first table accepted by ``selector``."""

    def __init__(self, selector: Callable[[Dict[str, str]], bool]) -> None:
        super().__init__(convert_charrefs=True)
        self.selector = selector
        self.in_target = False
        self.finished = False
        self.table_depth = 0
        self.current_row: Optional[List[List[str]]] = None
        self.current_cell: Optional[List[str]] = None
        self.rows: List[List[List[str]]] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        attributes = {key: value or "" for key, value in attrs}
        if tag == "table":
            if not self.in_target and not self.finished and self.selector(attributes):
                self.in_target = True
                self.table_depth = 1
                return
            if self.in_target:
                self.table_depth += 1
                return
        if not self.in_target:
            return
        if tag == "tr" and self.table_depth == 1:
            self.current_row = []
        elif tag == "td" and self.table_depth == 1 and self.current_row is not None:
            self.current_cell = []

    def handle_endtag(self, tag: str) -> None:
        if not self.in_target:
            return
        if tag == "td" and self.table_depth == 1 and self.current_row is not None:
            self.current_row.append(self.current_cell or [])
            self.current_cell = None
        elif tag == "tr" and self.table_depth == 1 and self.current_row is not None:
            if self.current_row:
                self.rows.append(self.current_row)
            self.current_row = None
        elif tag == "table":
            self.table_depth -= 1
            if self.table_depth == 0:
                self.in_target = False
                self.finished = True

    def handle_data(self, data: str) -> None:
        if not self.in_target or self.current_cell is None:
            return
        value = " ".join(data.split())
        if value:
            self.current_cell.append(value)


def fetch(url: str) -> str:
    request = Request(url, headers={"User-Agent": "AdkoreBuilding data importer/1.0"})
    with urlopen(request, timeout=30) as response:
        payload = response.read()
        charset = response.headers.get_content_charset() or "utf-8"
    return payload.decode(charset, errors="replace")


def normalized(value: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value)).lower()


def find_charge_shot(traits: List[str]) -> Optional[str]:
    for trait in traits:
        compact = normalized(trait)
        if compact.startswith("bため") or compact.startswith("b溜め"):
            return trait
        if "チャージショット" in compact and ("変更" in compact or "で" in compact):
            return trait
    return None


def unique_id(raw_id: str, name: str, seen: Dict[str, int]) -> str:
    base = raw_id.strip() or "card"
    seen[base] = seen.get(base, 0) + 1
    if seen[base] == 1:
        return base
    suffix = re.sub(r"[^0-9A-Za-z一-龠ぁ-んァ-ヶ]+", "-", name).strip("-")
    return "{}-{}".format(base, suffix or seen[base])


def parse_exe5_or_6(version: int, html: str) -> List[dict]:
    parser = TableParser(lambda attrs: "st-tbl1" in attrs.get("class", "").split())
    parser.feed(html)
    cards: List[dict] = []
    seen: Dict[str, int] = {}
    for cells in parser.rows:
        if len(cells) < 5:
            continue
        raw_id = " ".join(cells[0]).strip()
        capacity_text = " ".join(cells[1]).strip()
        name = " ".join(cells[2]).strip()
        if not raw_id or not name:
            continue
        match = re.search(r"(\d+)\s*MB", capacity_text, re.IGNORECASE)
        if not match:
            continue
        parameters = list(dict.fromkeys(cells[3]))
        abilities = list(dict.fromkeys(cells[4]))
        traits = list(dict.fromkeys(parameters + abilities))
        cards.append(
            {
                "id": unique_id(raw_id, name, seen),
                "version": version,
                "name": name,
                "capacity_mb": int(match.group(1)),
                "address": None,
                "parameters": parameters,
                "abilities": abilities,
                "traits": traits,
                "charge_shot": find_charge_shot(traits),
                "banned": False,
                "source_url": SOURCES[version],
            }
        )
    return cards


def parse_exe4(html: str) -> List[dict]:
    parser = TableParser(lambda attrs: attrs.get("id") == "tablepress-3-no-2")
    parser.feed(html)
    cards: List[dict] = []
    seen_rows = set()
    for index, cells in enumerate(parser.rows, start=1):
        if len(cells) < 5:
            continue
        category = " ".join(cells[0]).strip()
        name = " ".join(cells[1]).strip()
        address = " ".join(cells[2]).strip()
        hp = " ".join(cells[3]).strip()
        effect = " ".join(cells[4]).strip()
        signature = (category, name, address, hp, effect)
        if not name or signature in seen_rows:
            continue
        seen_rows.add(signature)
        traits = [item for item in [name, effect] if item]
        if hp and hp != "-":
            traits.append("HP + {}".format(hp))
        charge_shot = None
        match = re.search(r"B(?:溜|ため)め?撃ち[:：](.+)", effect)
        if match:
            charge_shot = "Bため{}".format(match.group(1).strip())
        banned = (
            (address == "0D" and "エアシュート" in effect and "左" in name)
            or "オールガード" in name
            or "チャージフルカスタム" in name
            or "フルカスタム" in effect
        )
        cards.append(
            {
                "id": "exe4-{:03d}".format(index),
                "version": 4,
                "name": name,
                "capacity_mb": None,
                "address": address or None,
                "parameters": ["HP + {}".format(hp)] if hp and hp != "-" else [],
                "abilities": traits,
                "traits": list(dict.fromkeys(traits)),
                "charge_shot": charge_shot,
                "banned": banned,
                "category": category,
                "source_url": SOURCES[4],
            }
        )
    return cards


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    args = parser.parse_args()

    cards: Dict[str, List[dict]] = {}
    for version, url in SOURCES.items():
        html = fetch(url)
        parsed = parse_exe4(html) if version == 4 else parse_exe5_or_6(version, html)
        if not parsed:
            raise RuntimeError("No patch cards parsed for EXE{}".format(version))
        cards[str(version)] = parsed

    payload = {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "sources": {str(key): value for key, value in SOURCES.items()},
        "cards": cards,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {"output": str(args.output), "counts": {key: len(value) for key, value in cards.items()}},
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
