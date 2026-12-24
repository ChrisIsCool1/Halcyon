"""Regression coverage for preserving edition file content across edits."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from forge_content_manager.models import CardImportInput, ForgePaths
from forge_content_manager.services.backup_service import BackupService
from forge_content_manager.services.content_service import ForgeContentService
from forge_content_manager.services.edition_service import EditionService
from forge_content_manager.services.forge_paths import ensure_directories
from forge_content_manager.services.image_service import ImageService
from forge_content_manager.services.package_service import PackageService


EDITION = """[metadata]
Code=TST
Date=2026-01-01
Name=Test Set
Type=Custom
Booster=10 Common, 3 Uncommon, 1 RareMythic, 1 BasicLand
Foil=NotSupported
# Old name=Prototype

[cards]
# WHITE
1 C Alpha @Some Artist
2 U Beta
2a U Beta @Second Artist
10 R  Gamma
M1 M Delta

[promo]
5★ R Alpha @Promo Artist

[tokens]
# Duplicated on purpose
1 w_1_1_soldier
b_1_1_trooper @Token Artist

[other]
4 monarch @Other Artist

[CreatureTypes]
Droid:Droids
Chiss:Chiss

[WalkerTypes]
Talya
"""

SCRIPT = "Name:Epsilon\nManaCost:W\nTypes:Creature Droid\nPT:1/1\nOracle:\n"


class EditionPreservationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.paths = ForgePaths(*(root / name for name in ("cards", "tokens", "editions", "decks", "images", "token-images", "backups", "logs", "settings.json")))
        ensure_directories(self.paths)
        backup = BackupService(self.paths)
        self.edition = EditionService(self.paths, backup)
        self.package = PackageService(self.paths, backup, self.edition)
        self.service = ForgeContentService(self.paths, backup, self.edition, ImageService(self.paths, backup), self.package)
        self.set_file = self.paths.custom_editions_dir / "Test Set.txt"
        self.write(EDITION)

    def write(self, text: str) -> None:
        self.set_file.write_bytes(text.encode("utf-8"))

    def read(self, path: Path | None = None) -> str:
        return (path or self.set_file).read_bytes().decode("utf-8")

    def test_unedited_document_round_trips_exactly(self) -> None:
        for text in (EDITION, EDITION.rstrip("\n"), EDITION.replace("\n", "\r\n"), "\ufeff" + EDITION):
            with self.subTest(text=text[:12], length=len(text)):
                self.write(text)
                self.edition.write_document(self.edition.parse_edition_file(self.set_file))
                self.assertEqual(self.read(), text)

    def test_parses_lettered_collector_numbers_and_unnumbered_tokens(self) -> None:
        document = self.edition.parse_edition_text(EDITION)

        self.assertEqual([card.collector_number for card in document.cards], ["1", "2", "2a", "10", "M1"])
        self.assertEqual(
            [(token.collector_number, token.script_name) for token in document.tokens],
            [(1, "w_1_1_soldier"), (None, "b_1_1_trooper @Token Artist")],
        )
        self.assertNotIn("# Old name", document.metadata)

    def test_importing_a_card_only_adds_its_row(self) -> None:
        set_record = self.service.list_sets()[0]
        result = self.service.import_cards(set_record, [CardImportInput(SCRIPT, None, "Rare")])

        self.assertEqual((result.imported_count, result.failed_count), (1, 0))
        self.assertEqual(self.read(), EDITION.replace("M1 M Delta\n", "M1 M Delta\n11 R Epsilon\n"))

    def test_adding_to_a_file_without_a_trailing_newline(self) -> None:
        self.write("[metadata]\nName=Test Set\n[cards]\n1 C Alpha")
        self.edition.add_or_update_card(self.set_file, "Beta", "U")
        self.edition.add_or_update_token(self.set_file, "g_2_2_bear")

        self.assertEqual(self.read(), "[metadata]\nName=Test Set\n[cards]\n1 C Alpha\n2 U Beta\n\n[tokens]\n1 g_2_2_bear\n")

    def test_updating_rarity_only_changes_that_row(self) -> None:
        self.edition.add_or_update_card(self.set_file, "Gamma", "M")

        self.assertEqual(self.read(), EDITION.replace("10 R  Gamma", "10 M Gamma"))

    def test_removing_a_card_keeps_other_collector_numbers(self) -> None:
        self.assertTrue(self.edition.remove_card(self.set_file, "Beta"))

        self.assertEqual(self.read(), EDITION.replace("2 U Beta\n2a U Beta @Second Artist\n", ""))

    def test_removing_an_art_entry_keeps_other_collector_numbers(self) -> None:
        self.edition.remove_card_art_entry(self.set_file, "Beta", 1)

        self.assertEqual(self.read(), EDITION.replace("2 U Beta\n", ""))

    def test_removing_one_of_two_identical_rows_removes_the_selected_one(self) -> None:
        self.write("[cards]\n1 C Alpha\n# between\n1 C Alpha\n")
        self.edition.remove_card_art_entry(self.set_file, "Alpha", 2)

        self.assertEqual(self.read(), "[cards]\n1 C Alpha\n# between\n")

    def test_adding_alternate_art_only_adds_its_row(self) -> None:
        self.edition.add_alternate_art_entries(self.set_file, "Gamma", "R", ["Gamma2"])

        self.assertEqual(self.read(), EDITION.replace("M1 M Delta\n", "M1 M Delta\n11 R Gamma @Gamma2\n"))

    def test_renaming_a_card_keeps_its_credit_and_number(self) -> None:
        self.assertEqual(self.edition.rename_card_references("Beta", "Zeta"), 1)

        self.assertEqual(self.read(), EDITION.replace("Beta", "Zeta"))

    def test_token_edits_avoid_numbers_used_by_other_section(self) -> None:
        self.edition.add_or_update_token(self.set_file, "g_2_2_bear")
        with_token = EDITION.replace("b_1_1_trooper @Token Artist\n", "b_1_1_trooper @Token Artist\n5 g_2_2_bear\n")
        self.assertEqual(self.read(), with_token)

        self.assertTrue(self.edition.remove_token(self.set_file, "g_2_2_bear"))
        self.assertEqual(self.read(), EDITION)

    def test_editing_set_details_preserves_other_content(self) -> None:
        record = self.edition.update_set_metadata(self.set_file, "New Name", "NEW", "2026-02-02", "Custom")

        expected = EDITION.replace("Code=TST", "Code=NEW").replace("Name=Test Set", "Name=New Name").replace("2026-01-01", "2026-02-02")
        self.assertEqual(self.read(record.file_path), expected)

    def test_missing_metadata_fields_are_added_to_the_metadata_section(self) -> None:
        self.write("[metadata]\nName=Test Set\n\n[cards]\n1 C Alpha\n")
        record = self.edition.update_set_metadata(self.set_file, "Test Set", "TST", "2026-01-01", "Custom")

        self.assertEqual(
            self.read(record.file_path),
            "[metadata]\nName=Test Set\nCode=TST\nDate=2026-01-01\nType=Custom\n\n[cards]\n1 C Alpha\n",
        )

    def test_package_import_with_rename_preserves_other_content(self) -> None:
        package_file = Path(self.temp.name) / "set.zip"
        with ZipFile(package_file, "w") as archive:
            archive.writestr("manifest.json", json.dumps({"name": "Test Set", "code": "TST"}))
            archive.writestr("edition.txt", EDITION)
        # Importing derives the file name from the set name, so make sure it collides.
        self.edition.update_set_metadata(self.set_file, "Test Set", "TST", "2026-01-01", "Custom")
        before = set(self.paths.custom_editions_dir.glob("*.txt"))

        summary = self.package.import_set_package(package_file, "rename")

        (imported,) = set(self.paths.custom_editions_dir.glob("*.txt")) - before
        expected = EDITION.replace("Name=Test Set", f"Name={summary.imported_set_name}").replace("Code=TST", f"Code={summary.imported_set_code}")
        self.assertNotEqual(summary.imported_set_name, "Test Set")
        self.assertEqual(self.read(imported), expected)

    def test_new_set_can_be_created_and_filled(self) -> None:
        record = self.edition.create_set("Fresh", "FRS", "2026-03-03")
        self.edition.add_or_update_card(record.file_path, "Alpha", "C")

        self.assertEqual(
            self.read(record.file_path).replace("\r\n", "\n"),
            "[metadata]\nCode=FRS\nName=Fresh\nDate=2026-03-03\nType=Custom\n\n[cards]\n1 C Alpha\n",
        )


if __name__ == "__main__":
    unittest.main()
