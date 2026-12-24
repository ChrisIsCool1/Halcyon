"""Tests for editing an installed card's script in the Script Editor."""

from __future__ import annotations

import os
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import customtkinter as ctk

from forge_content_manager.main import _build_content_service
from forge_content_manager.models import CardImportInput
from forge_content_manager.services.script_authoring_service import ScriptAuthoringService
from forge_content_manager.ui.tabs import card_browser_tab, script_editor_tab
from forge_content_manager.ui.tabs.card_browser_tab import CardBrowserTab
from forge_content_manager.ui.tabs.script_editor_tab import ScriptEditorTab

SCRIPT = "Name:Test Bolt\nManaCost:R\nTypes:Instant\nOracle:Zap."


class CardScriptEditingTests(unittest.TestCase):
    """Verify card scripts are saved from the Script Editor without losing edits."""

    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        environment = patch.dict(os.environ, {"APPDATA": directory.name, "LOCALAPPDATA": directory.name})
        environment.start()
        self.addCleanup(environment.stop)
        self.service = _build_content_service()
        self.set_record = self.service.create_set(name="Demo", code="DEMO", date_value="2026-01-01", set_type="Custom")
        self.service.import_cards(self.set_record, [CardImportInput(SCRIPT, None, "Common")])
        try:
            self.root = ctk.CTk()
        except tk.TclError as exc:
            self.skipTest(f"No display available: {exc}")
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.editor_tab = ScriptEditorTab(self.root, self.service, ScriptAuthoringService(None), MagicMock())
        self.cards_tab = CardBrowserTab(self.root, self.service, lambda: self.cards_tab.refresh(), self._begin_edit, MagicMock())
        self.cards_tab.tree.selection_set(self.cards_tab.tree.get_children()[0])
        self.cards_tab.show_editor()

    def _begin_edit(self, title, script_text, on_finish) -> bool:
        return self.editor_tab.begin_edit(title, script_text, "Save Changes", on_finish)

    def _type_script(self, text: str) -> None:
        self.editor_tab.editor.delete("1.0", "end")
        self.editor_tab.editor.insert("1.0", text)

    def _installed(self) -> dict[str, str]:
        return {record.name: self.service.load_script(record.script_path) for record in self.service.scan_cards()}

    def test_save_writes_the_card_and_pending_rarity(self) -> None:
        self._type_script("Name:Draft")
        self.cards_tab.rarity_menu.set("Rare")
        self.cards_tab.edit_in_script_editor()
        self.assertEqual(self.editor_tab.editor.get("1.0", "end-1c"), SCRIPT)
        renamed = SCRIPT.replace("Test Bolt", "Better Bolt")
        self._type_script(renamed)
        self.editor_tab.confirm_edit()

        self.assertEqual(self._installed(), {"Better Bolt": renamed})
        self.assertEqual(self.service.get_card_rarity(self.set_record.file_path, "Better Bolt"), "Rare")
        self.assertEqual(self.editor_tab.editor.get("1.0", "end-1c"), "Name:Draft")

    def test_failed_save_keeps_the_edit_open(self) -> None:
        self.cards_tab.edit_in_script_editor()
        self._type_script("Name:Test Bolt")
        with patch.object(card_browser_tab, "show_error") as show_error:
            self.editor_tab.confirm_edit()
        show_error.assert_called_once()
        self.assertTrue(self.editor_tab.has_unsaved_edit())
        self.assertEqual(self.editor_tab.editor.get("1.0", "end-1c"), "Name:Test Bolt")
        self.assertEqual(self._installed(), {"Test Bolt": SCRIPT})

        self._type_script(SCRIPT + "!")
        self.editor_tab.confirm_edit()
        self.assertEqual(self._installed(), {"Test Bolt": SCRIPT + "!"})

    def test_cancel_leaves_the_card_unchanged(self) -> None:
        self.cards_tab.edit_in_script_editor()
        self._type_script("Name:Other")
        with patch.object(script_editor_tab, "confirm_action", return_value=True):
            self.editor_tab.cancel_edit()
        self.assertFalse(self.cards_tab.has_unsaved_changes())
        self.assertEqual(self._installed(), {"Test Bolt": SCRIPT})

    def test_open_edit_blocks_leaving_or_saving_the_card(self) -> None:
        self.cards_tab.edit_in_script_editor()
        with patch.object(card_browser_tab, "show_error") as show_error:
            self.cards_tab.show_table()
            self.assertFalse(self.cards_tab.save_changes())
        self.assertEqual(show_error.call_count, 2)

    def test_only_one_script_can_be_edited_at_a_time(self) -> None:
        self.editor_tab.begin_edit("Import Item 1", "Name:Import", "Confirm", lambda _text: True)
        with patch.object(script_editor_tab, "show_error") as show_error:
            self.cards_tab.edit_in_script_editor()
        show_error.assert_called_once()
        self.assertEqual(self.editor_tab.editor.get("1.0", "end-1c"), "Name:Import")
        self.assertEqual(self.cards_tab.edit_script_button.cget("text"), "Edit in Script Editor")


if __name__ == "__main__":
    unittest.main()
