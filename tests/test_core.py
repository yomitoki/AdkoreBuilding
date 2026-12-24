from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from adkore.effects import classify_patch_effect, resolve_candidate_effects
from adkore.generator import candidate_description, generate_candidates
from adkore.navicust import NaviCustShapeStore, place_navicust
from adkore.repository import BuildStore, DataRepository, project_root, validate_build_payload
from adkore.storage import RecordingStorageSettings
from adkore.validation import validate_folder


class RepositoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.repository = DataRepository(project_root() / "data", Path(self.temp.name))

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_reference_counts(self) -> None:
        self.assertEqual(680, len(self.repository.chips(1)))
        self.assertEqual(670, len(self.repository.chips(6)))
        self.assertEqual(61, len(self.repository.programs(3)))
        self.assertEqual(64, len(self.repository.programs(6)))
        self.assertGreaterEqual(len(self.repository.patch_cards(4, include_banned=True)), 120)
        self.assertGreaterEqual(len(self.repository.patch_cards(5)), 100)
        self.assertGreaterEqual(len(self.repository.patch_cards(6)), 100)

    def test_excel_order_is_preserved(self) -> None:
        chips = self.repository.chips(1)
        self.assertEqual(
            [(0, "キャノン", "A"), (1, "キャノン", "B"), (2, "キャノン", "C")],
            [(item["number"], item["name"], item["code"]) for item in chips[:3]],
        )
        programs = self.repository.programs(6)
        expected = []
        for program in programs:
            if program["name"] not in expected:
                expected.append(program["name"])
        self.assertEqual(expected, self.repository.ability_options(6, include_cards=False))

    def test_custom_chip_round_trip(self) -> None:
        record = self.repository.add_custom_chip(6, "テストチップ", "*", "standard", 20)
        self.assertTrue(any(item["id"] == record["id"] for item in self.repository.chips(6)))
        self.assertTrue(self.repository.delete_custom_chip(6, record["id"]))
        self.assertFalse(any(item["id"] == record["id"] for item in self.repository.chips(6)))


class GeneratorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.repository = DataRepository(project_root() / "data", Path(self.temp.name))

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_senior_includes_compressed_and_uncompressed(self) -> None:
        candidates = generate_candidates(
            6,
            "シニア",
            "",
            ["スーパーアーマー", "エアシューズ"],
            self.repository.programs(6),
            [],
            maximum=50,
        )
        self.assertTrue(candidates)
        self.assertTrue(candidates[0]["complete"])
        self.assertTrue(all(item["compressed"] for item in candidates[0]["navicust"]))
        self.assertTrue(
            any(
                candidate["navicust"]
                and all(not item["compressed"] for item in candidate["navicust"])
                for candidate in candidates
            )
        )

    def test_candidate_navicust_uses_excel_order(self) -> None:
        candidates = generate_candidates(
            6,
            "シニア",
            "",
            ["エアシューズ", "スーパーアーマー"],
            self.repository.programs(6),
            [],
            maximum=20,
        )
        numbers = [item["number"] for item in candidates[0]["navicust"]]
        self.assertEqual(sorted(numbers), numbers)

    def test_exe4_has_no_compressed_candidates(self) -> None:
        candidates = generate_candidates(
            4,
            "シニア",
            "",
            ["スーパーアーマー"],
            self.repository.programs(4),
            [],
            maximum=20,
        )
        self.assertTrue(candidates)
        self.assertTrue(all(not item["compressed"] for item in candidates[0]["navicust"]))

    def test_masters_combines_patch_cards_and_navicust(self) -> None:
        candidates = generate_candidates(
            6,
            "マスターズ",
            "BためMキャノン",
            ["スーパーアーマー"],
            self.repository.programs(6),
            self.repository.patch_cards(6),
            maximum=80,
        )
        complete = [candidate for candidate in candidates if candidate["complete"]]
        self.assertTrue(complete)
        self.assertTrue(any(candidate["patch_cards"] for candidate in complete))
        self.assertTrue(all(candidate["card_capacity_mb"] <= 80 for candidate in complete))


class StoreAndValidationTests(unittest.TestCase):
    def test_store_save_and_delete(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            store = BuildStore(Path(temporary))
            build = {"id": "one", "name": "test", "updated_at": "2026-01-01"}
            store.save(build)
            self.assertEqual("test", store.get("one")["name"])
            self.assertTrue(store.delete("one"))
            self.assertIsNone(store.get("one"))
            self.assertTrue(store.path.with_suffix(".json.bak").exists())

    def test_basic_folder_validation(self) -> None:
        folder = [{"name": "キャノン", "quantity": 11, "chip_class": None, "mb": None}]
        result = validate_folder(1, folder)
        self.assertTrue(result["errors"])

    def test_imported_build_is_normalized(self) -> None:
        imported = validate_build_payload(
            {
                "name": "読込テスト",
                "version": "6",
                "rule_class": "マスターズ",
                "folder": [{"id": "chip-1", "name": "テスト", "quantity": "2"}],
                "abilities": ["スーパーアーマー"],
                "notes": "メモ",
            }
        )
        self.assertEqual(6, imported["version"])
        self.assertEqual(2, imported["folder"][0]["quantity"])
        self.assertEqual("メモ", imported["notes"])
        with self.assertRaises(ValueError):
            validate_build_payload({"version": 7, "folder": []})


class RecordingStorageTests(unittest.TestCase):
    def test_external_recording_root_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            settings = RecordingStorageSettings(base / "user-data")
            with self.assertRaises(ValueError):
                settings.output_directory("command")

            external = base / "external-drive" / "adkore-recordings"
            self.assertEqual(external, settings.set_root(external))
            self.assertEqual(
                external / "command_recordings",
                settings.output_directory("command"),
            )
            self.assertEqual(external / "video_recordings", settings.output_directory("video"))
            self.assertTrue((base / "user-data" / "settings.json").is_file())

            reloaded = RecordingStorageSettings(base / "user-data")
            self.assertEqual(external, reloaded.root)
            self.assertIn("空き容量", reloaded.status_text())

    def test_recording_root_requires_absolute_path(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            settings = RecordingStorageSettings(Path(temporary) / "user-data")
            with self.assertRaises(ValueError):
                settings.set_root("relative-recordings")


class NaviCustPlacementTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.store = NaviCustShapeStore(Path(self.temp.name))

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _program(self, index: int, name: str, color: str = "R") -> dict:
        return {
            "id": "program-{}".format(index),
            "version": 6,
            "number": index,
            "name": name,
            "color": color,
            "compressed": False,
            "compression_supported": True,
        }

    def test_shape_edit_round_trip_and_line_rules(self) -> None:
        program = self._program(1, "プログラムテスト", "R")
        plus = self._program(2, "HP+100", "B")
        self.store.save(program, [(0, 0), (1, 0)], [(0, 0)], "program")
        self.store.save(plus, [(0, 0)], [(0, 0)], "plus")
        layout = place_navicust(6, [program, plus], self.store, allow_exe6_overhang=False)
        self.assertTrue(layout["placed"])
        program_cells = layout["placements"][0]["cells"]
        plus_cells = layout["placements"][1]["cells"]
        self.assertTrue(any(cell[1] == 2 for cell in program_cells))
        self.assertTrue(all(cell[1] != 2 for cell in plus_cells))
        self.assertFalse(self.store.get(program)["sample"])

    def test_exe6_overhang_extends_program_line(self) -> None:
        colors = ["R", "B", "G", "Y", "R", "B"]
        programs = []
        for index in range(6):
            program = self._program(index, "ライン{}".format(index), colors[index])
            self.store.save(program, [(0, 0)], [(0, 0)], "program")
            programs.append(program)
        normal = place_navicust(6, programs, self.store, allow_exe6_overhang=False)
        expanded = place_navicust(6, programs, self.store, allow_exe6_overhang=True)
        self.assertFalse(normal["placed"])
        self.assertTrue(expanded["placed"])
        self.assertTrue(any(item["outside_cells"] for item in expanded["placements"]))
        self.assertTrue(expanded["bugs"])
        self.assertFalse(expanded["bug_free"])

    def test_bug_stopper_suppresses_layout_bug(self) -> None:
        names = ["バグストッパー", "スーパーアーマー", "シールド", "カスタム1", "HP+100", "アタック+1"]
        colors = ["Y", "R", "B", "G", "Y", "R"]
        programs = []
        for index, (name, color) in enumerate(zip(names, colors)):
            program = self._program(index, name, color)
            self.store.save(program, [(0, 0)], [(0, 0)], "program")
            programs.append(program)
        layout = place_navicust(6, programs, self.store, allow_exe6_overhang=True)
        candidate = {"version": 6, "navicust": programs, "patch_cards": [], "navicust_layout": layout}
        summary = resolve_candidate_effects(candidate)
        self.assertTrue(summary["bug_stopper_active"])
        self.assertFalse(summary["active_bugs"])
        self.assertTrue(summary["suppressed_bugs"])
        self.assertIn("バグストッパーで抑制済み", candidate_description(dict(candidate, effect_summary=summary)))


class EffectResolutionTests(unittest.TestCase):
    def test_patch_effect_classification_separates_bugs_and_drawbacks(self) -> None:
        self.assertEqual("bug", classify_patch_effect("バトルHPバグ (Lv4)")["kind"])
        self.assertEqual("bug", classify_patch_effect("CS暴発 (1/8)")["kind"])
        self.assertEqual("drawback", classify_patch_effect("HP - 80")["kind"])
        self.assertEqual("effect", classify_patch_effect("CSにHPバグ")["kind"])
        self.assertEqual("effect", classify_patch_effect("Bためバグボム")["kind"])

    def test_patch_card_bug_stopper_does_not_remove_direct_drawback(self) -> None:
        candidate = {
            "version": 5,
            "navicust": [],
            "patch_cards": [
                {"name": "修正", "parameters": [], "abilities": ["バグストッパー"]},
                {"name": "テスト", "parameters": ["HP - 80"], "abilities": ["いどうバグ"]},
            ],
            "navicust_layout": {"placed": True, "placements": [], "bugs": []},
        }
        summary = resolve_candidate_effects(candidate)
        self.assertTrue(summary["bug_stopper_active"])
        self.assertEqual(1, len(summary["suppressed_bugs"]))
        self.assertEqual(1, len(summary["drawbacks"]))

    def test_off_line_bug_stopper_is_disabled(self) -> None:
        candidate = {
            "version": 6,
            "navicust": [{"id": "stopper", "name": "バグストッパー"}],
            "patch_cards": [],
            "navicust_layout": {
                "placed": True,
                "version": 6,
                "bugs": [],
                "placements": [
                    {
                        "program_id": "stopper",
                        "name": "バグストッパー",
                        "part_type": "program",
                        "cells": [[0, 0]],
                    }
                ],
            },
        }
        summary = resolve_candidate_effects(candidate)
        self.assertFalse(summary["bug_stopper_active"])
        self.assertTrue(summary["disabled_effects"])
        self.assertTrue(summary["active_bugs"])
        self.assertFalse(summary["effects"])


if __name__ == "__main__":
    unittest.main()
