"""Tests for editing an import entry's script in the Script Editor."""

from __future__ import annotations

import tkinter as tk
import unittest
from unittest.mock import MagicMock, patch

import customtkinter as ctk

from forge_content_manager.services.script_authoring_service import ScriptAuthoringService
from forge_content_manager.ui.tabs import card_import_tab, script_editor_tab
from forge_content_manager.ui.tabs.card_import_tab import CardImportTab
from forge_content_manager.ui.tabs.script_editor_tab import ScriptEditorTab


class ImportScriptEditingTests(unittest.TestCase):
    """Verify scripts move between the Import tab and Script Editor without loss."""

    def setUp(self) -> None:
        try:
            self.root = ctk.CTk()
        except tk.TclError as exc:
            self.skipTest(f"No display available: {exc}")
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        content_service = MagicMock()
        content_service.list_sets.return_value = []
        self.content_service = content_service
        self.editor_tab = ScriptEditorTab(self.root, content_service, ScriptAuthoringService(None), MagicMock())
        self.show_editor = MagicMock()
        self.import_tab = CardImportTab(self.root, content_service, MagicMock(), self._begin_edit, self.show_editor)
        self.entry = self.import_tab._entry_frames[0]

    def _begin_edit(self, title, script_text, on_finish) -> bool:
        return self.editor_tab.begin_edit(title, script_text, "Confirm", on_finish)

    def _type_script(self, text: str) -> None:
        self.editor_tab.editor.delete("1.0", "end")
        self.editor_tab.editor.insert("1.0", text)

    def test_confirm_updates_the_entry_and_restores_the_draft(self) -> None:
        self._type_script("Name:Draft")
        self.editor_tab._dirty = True
        self.entry.set_script("Name:Old")

        self.import_tab.edit_entry_script(self.entry)
        self.assertEqual(self.editor_tab.editor.get("1.0", "end-1c"), "Name:Old")
        self._type_script("Name:New\nTypes:Instant")
        self.editor_tab.confirm_edit()

        self.assertEqual(self.entry.get_script(), "Name:New\nTypes:Instant")
        self.assertEqual(self.editor_tab.editor.get("1.0", "end-1c"), "Name:Draft")
        self.assertTrue(self.editor_tab._dirty)

    def test_cancel_guards_changes_and_leaves_the_entry_unchanged(self) -> None:
        self.entry.set_script("Name:Old")
        self.import_tab.edit_entry_script(self.entry)
        self._type_script("Name:New")

        with patch.object(script_editor_tab, "confirm_action", return_value=False):
            self.editor_tab.cancel_edit()
        self.assertEqual(self.editor_tab.editor.get("1.0", "end-1c"), "Name:New")

        with patch.object(script_editor_tab, "confirm_action", return_value=True):
            self.editor_tab.cancel_edit()
        self.assertEqual(self.entry.get_script(), "Name:Old")
        self.entry.set_script("Name:Unlocked")
        self.assertEqual(self.entry.get_script(), "Name:Unlocked")

    def test_open_edit_blocks_conflicting_import_actions(self) -> None:
        self.import_tab.add_card_entry()
        other = self.import_tab._entry_frames[1]
        self.import_tab.edit_entry_script(self.entry)

        with patch.object(card_import_tab, "show_error") as show_error:
            self.import_tab.edit_entry_script(other)
            self.import_tab.remove_card_entry(self.entry)
            self.import_tab.import_all()
        self.assertEqual(show_error.call_count, 3)
        self.assertIn(self.entry, self.import_tab._entry_frames)
        self.content_service.import_cards.assert_not_called()

        self.import_tab.edit_entry_script(self.entry)
        self.show_editor.assert_called_once_with()

    def test_remaining_entries_are_renumbered_after_removal(self) -> None:
        self.import_tab.add_card_entry()
        self.import_tab.remove_card_entry(self.entry)
        self.assertEqual(self.import_tab._entry_frames[0].title, "Import Item 1")


if __name__ == "__main__":
    unittest.main()
