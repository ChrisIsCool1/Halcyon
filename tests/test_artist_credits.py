"""Regression coverage for edition rows that end in an ``@Artist`` credit."""

from __future__ import annotations

import tempfile
import unittest
import warnings
from pathlib import Path
from zipfile import ZipFile

from PIL import Image

from forge_content_manager.models import CardImportInput, CardRecord, ForgePaths, ForgeSetRecord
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

[cards]
4 C Battle Ready @Wenjuinn Png
5 C Battle Ready @Second Artist
6 U Plain Card

[tokens]
1 w_1_1_soldier @Jon McCoy
b_1_1_trooper  @J. Smith
3 g_2_2_bear
"""

TOKEN_SCRIPT = "Name:Soldier Token\nManaCost:no cost\nTypes:Creature Soldier\nPT:1/1\nOracle:\n"


class ArtistCreditTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.paths = ForgePaths(*(self.root / name for name in ("cards", "tokens", "editions", "decks", "images", "token-images", "backups", "logs", "settings.json")))
        ensure_directories(self.paths)
        backup = BackupService(self.paths)
        self.edition = EditionService(self.paths, backup)
        self.package = PackageService(self.paths, backup, self.edition)
        self.service = ForgeContentService(self.paths, backup, self.edition, ImageService(self.paths, backup), self.package)
        self.set_file = self.write_set("Test Set", EDITION)
        self.write(self.paths.custom_cards_dir / "b" / "battle_ready.txt", "Name:Battle Ready\nTypes:Instant\n")
        self.write(self.paths.custom_cards_dir / "p" / "plain_card.txt", "Name:Plain Card\nTypes:Instant\n")
        self.soldier = self.write(self.paths.custom_tokens_dir / "w_1_1_soldier.txt", TOKEN_SCRIPT)
        self.trooper = self.write(self.paths.custom_tokens_dir / "b_1_1_trooper.txt", TOKEN_SCRIPT.replace("Soldier Token", "Trooper Token"))

    def write(self, path: Path, text: str) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
        return path

    def write_set(self, name: str, text: str) -> Path:
        return self.write(self.paths.custom_editions_dir / f"{name}.txt", text)

    def read(self) -> str:
        return self.set_file.read_bytes().decode("utf-8")

    def make_image(self, path: Path) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (2, 2)).save(path)
        return path

    def set_record(self, name: str = "Test Set") -> ForgeSetRecord:
        return next(record for record in self.service.list_sets() if record.name == name)

    def token_record(self, script_name: str) -> CardRecord:
        return next(record for record in self.service.scan_cards() if record.token_script_name == script_name)

    def exported_names(self, archive_path: Path) -> list[str]:
        with ZipFile(archive_path) as archive:
            return archive.namelist()

    def test_set_package_includes_credited_cards_once(self) -> None:
        for name in ("Battle Ready1", "Battle Ready2", "Plain Card"):
            self.make_image(self.paths.card_images_dir / "TST" / f"{name}.fullborder.jpg")

        with warnings.catch_warnings():
            warnings.simplefilter("error")  # zipfile only warns about duplicate names.
            names = self.exported_names(self.package.export_set_package(self.set_file, self.root / "set.forgepkg.zip"))

        self.assertCountEqual(names, [
            "manifest.json", "edition.txt", "cards/b/battle_ready.txt", "cards/p/plain_card.txt",
            "images/Battle Ready1.fullborder.jpg", "images/Battle Ready2.fullborder.jpg", "images/Plain Card.fullborder.jpg",
        ])

    def test_set_package_includes_image_of_credited_card_without_a_script(self) -> None:
        (self.paths.custom_cards_dir / "b" / "battle_ready.txt").unlink()
        self.make_image(self.paths.card_images_dir / "TST" / "Battle Ready.fullborder.jpg")

        names = self.exported_names(self.package.export_set_package(self.set_file, self.root / "set.forgepkg.zip"))

        self.assertEqual(names.count("images/Battle Ready.fullborder.jpg"), 1)

    def test_set_pack_includes_credited_cards_and_tokens_once(self) -> None:
        names = self.exported_names(self.package.export_set_pack([self.set_file], self.root / "pack.zip"))

        self.assertCountEqual(names, [
            "custom/editions/Test Set.txt", "custom/cards/b/battle_ready.txt", "custom/cards/p/plain_card.txt",
            "custom/tokens/w_1_1_soldier.txt", "custom/tokens/b_1_1_trooper.txt",
        ])

    def test_scan_finds_credited_tokens_and_their_images(self) -> None:
        image = self.make_image(self.paths.token_images_dir / "TST" / "1_w_1_1_soldier.jpg")

        tokens = {record.token_script_name: record for record in self.service.scan_cards() if record.content_type == "token"}

        self.assertEqual(set(tokens), {"w_1_1_soldier", "b_1_1_trooper"})
        self.assertEqual(tokens["w_1_1_soldier"].script_path, self.soldier)
        self.assertEqual(tokens["w_1_1_soldier"].image_path, image)

    def test_adding_a_credited_token_reuses_its_row(self) -> None:
        for name in ("w_1_1_soldier", "W_1_1_Soldier", "w_1_1_soldier @Other Artist"):
            with self.subTest(name=name):
                self.assertEqual(self.edition.add_or_update_token(self.set_file, name).collector_number, 1)
                self.assertEqual(self.read(), EDITION)

    def test_removing_a_credited_token_keeps_other_rows(self) -> None:
        self.assertTrue(self.edition.remove_token(self.set_file, "w_1_1_soldier"))

        self.assertEqual(self.read(), EDITION.replace("1 w_1_1_soldier @Jon McCoy\n", ""))

    def test_finds_sets_for_a_credited_token(self) -> None:
        self.assertEqual([record.name for record in self.edition.find_sets_for_token("w_1_1_soldier")], ["Test Set"])
        self.assertEqual(self.edition.find_sets_for_token("w_1_1"), [])

    def test_importing_with_a_credit_keeps_it_out_of_filenames(self) -> None:
        image = self.make_image(self.root / "art.png")
        card = CardImportInput(TOKEN_SCRIPT, image, "Common", content_type="token", token_script_name="r_1_1_goblin @New Artist")

        self.assertEqual(self.service.import_cards(self.set_record(), [card]).imported_count, 1)

        self.assertEqual(self.read(), EDITION + "4 r_1_1_goblin @New Artist\n")
        self.assertTrue((self.paths.custom_tokens_dir / "r_1_1_goblin.txt").exists())
        self.assertTrue((self.paths.token_images_dir / "TST" / "4_r_1_1_goblin.jpg").exists())

    def test_importing_only_a_credit_is_rejected(self) -> None:
        card = CardImportInput(TOKEN_SCRIPT, None, "Common", content_type="token", token_script_name="@New Artist")

        self.assertEqual(self.service.import_cards(self.set_record(), [card]).failed_count, 1)
        self.assertEqual(self.read(), EDITION)

    def test_replacing_a_credited_token_image_uses_its_number(self) -> None:
        source = self.make_image(self.root / "art.png")

        updated = self.service.replace_image(self.token_record("w_1_1_soldier"), source)

        self.assertEqual(updated.image_path, self.paths.token_images_dir / "TST" / "1_w_1_1_soldier.jpg")

    def test_saving_a_credited_token_script_keeps_its_path_and_row(self) -> None:
        saved = self.service.save_script(self.token_record("w_1_1_soldier"), TOKEN_SCRIPT + "# edited\n")

        self.assertEqual(saved.script_path, self.soldier)
        self.assertIn("# edited", self.soldier.read_text(encoding="utf-8"))
        self.assertEqual(self.read(), EDITION)

    def test_deleting_a_credited_token_removes_its_row(self) -> None:
        self.service.delete_card(self.token_record("w_1_1_soldier"))

        self.assertFalse(self.soldier.exists())
        self.assertEqual(self.read(), EDITION.replace("1 w_1_1_soldier @Jon McCoy\n", ""))

    def test_deleting_a_set_backs_up_credited_tokens(self) -> None:
        image = self.make_image(self.paths.token_images_dir / "TST" / "1_w_1_1_soldier.jpg")
        image_bytes = image.read_bytes()

        self.service.delete_set(self.set_record())

        self.assertFalse(self.soldier.exists())
        self.assertFalse(self.trooper.exists())
        self.assertFalse(image.exists())
        (script_backup,) = self.paths.backups_dir.glob("w_1_1_soldier_*.txt")
        self.assertEqual(script_backup.read_text(encoding="utf-8"), TOKEN_SCRIPT)
        (image_backup,) = self.paths.backups_dir.glob("1_w_1_1_soldier_*.jpg")
        self.assertEqual(image_backup.read_bytes(), image_bytes)

    def test_deleting_a_set_keeps_tokens_used_by_another_set(self) -> None:
        for row in ("7 w_1_1_soldier @Different Artist", "w_1_1_soldier @Jon McCoy", "7 W_1_1_Soldier"):
            with self.subTest(row=row):
                self.write_set("Test Set", EDITION)
                self.write_set("Other", f"[metadata]\nCode=OTH\nName=Other\n\n[tokens]\n{row}\n")

                self.service.delete_set(self.set_record())

                self.assertTrue(self.soldier.exists())
                self.assertFalse(self.trooper.exists())
                self.write(self.trooper, TOKEN_SCRIPT)

    def test_deleting_an_uncredited_set_keeps_tokens_credited_elsewhere(self) -> None:
        self.write_set("Other", "[metadata]\nCode=OTH\nName=Other\n\n[tokens]\n7 w_1_1_soldier\n")

        self.service.delete_set(self.set_record("Other"))

        self.assertTrue(self.soldier.exists())


if __name__ == "__main__":
    unittest.main()
