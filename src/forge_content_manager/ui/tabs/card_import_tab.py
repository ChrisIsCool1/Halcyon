"""Card import tab implementation."""

from __future__ import annotations

from collections.abc import Callable

import customtkinter as ctk

from forge_content_manager.services.content_service import ForgeContentService
from forge_content_manager.ui.dialogs import ProgressDialog, show_error, show_info
from forge_content_manager.ui.widgets import CardImportEntryFrame


class CardImportTab(ctk.CTkFrame):
    """Batch import tab for custom card scripts and associated images."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        content_service: ForgeContentService,
        on_import_complete: Callable[[], None],
        on_edit_script: Callable[[str, str, Callable[[str | None], bool]], bool],
        on_show_script_editor: Callable[[], None],
    ) -> None:
        """Build the batch import layout and initial empty card list.

        Args:
            master: Parent CustomTkinter widget.
            content_service: Service used to list sets and import cards.
            on_import_complete: Callback invoked after a successful import.
            on_edit_script: Opens a script in the Script Editor, given the entry
                title, the script text, and a callback that receives the
                confirmed text or ``None`` when editing is cancelled. Returns
                whether editing started.
            on_show_script_editor: Returns to the edit already in progress.
        """
        super().__init__(master)
        self._content_service = content_service
        self._on_import_complete = on_import_complete
        self._on_edit_script = on_edit_script
        self._on_show_script_editor = on_show_script_editor
        self._entry_frames: list[CardImportEntryFrame] = []
        self._editing_entry: CardImportEntryFrame | None = None

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        description = ctk.CTkLabel(
            self,
            text="Add cards or tokens to a set. Give each item a Forge script and optional images, then select Import All.",
            text_color=("gray40", "gray65"),
        )
        description.grid(row=0, column=0, sticky="w", padx=16, pady=(12, 0))

        toolbar = ctk.CTkFrame(self)
        toolbar.grid(row=1, column=0, sticky="ew", padx=16, pady=8)
        toolbar.grid_columnconfigure(1, weight=1)

        set_label = ctk.CTkLabel(toolbar, text="Destination Set")
        set_label.grid(row=0, column=0, sticky="w", padx=(12, 8), pady=12)

        self.set_menu = ctk.CTkOptionMenu(toolbar, values=["No sets available"])
        self.set_menu.grid(row=0, column=1, sticky="w", padx=8, pady=12)

        add_button = ctk.CTkButton(toolbar, text="Add Item", command=self.add_card_entry, width=120)
        add_button.grid(row=0, column=2, padx=8, pady=12)

        import_button = ctk.CTkButton(toolbar, text="Import All", command=self.import_all, width=120)
        import_button.grid(row=0, column=3, padx=(8, 12), pady=12)

        self.scrollable = ctk.CTkScrollableFrame(self)
        self.scrollable.grid(row=2, column=0, sticky="nsew", padx=16, pady=(0, 16))
        self.scrollable.grid_columnconfigure(0, weight=1)

        self.refresh_sets()
        self.add_card_entry()

    def refresh_sets(self) -> None:
        """Reload the destination set options from the current Forge sets."""
        sets = self._content_service.list_sets()
        if not sets:
            self.set_menu.configure(values=["No sets available"])
            self.set_menu.set("No sets available")
            return
        values = [f"{record.name} [{record.code}]" for record in sets]
        self.set_menu.configure(values=values)
        current_value = self.set_menu.get()
        if current_value not in values:
            self.set_menu.set(values[0])

    def add_card_entry(self) -> None:
        """Append a new card import entry frame to the tab."""
        entry = CardImportEntryFrame(
            self.scrollable,
            index=len(self._entry_frames) + 1,
            on_remove=self.remove_card_entry,
            on_edit_script=self.edit_entry_script,
        )
        entry.grid(row=len(self._entry_frames), column=0, sticky="ew", padx=4, pady=8)
        self._entry_frames.append(entry)

    def remove_card_entry(self, entry: CardImportEntryFrame) -> None:
        """Remove a card import entry frame and reflow the remaining list."""
        if len(self._entry_frames) == 1:
            show_error("Cannot Remove", "At least one card entry must remain visible.")
            return
        if entry is self._editing_entry:
            self._show_edit_in_progress()
            return
        self._entry_frames.remove(entry)
        entry.destroy()
        for index, frame in enumerate(self._entry_frames, start=1):
            frame.grid_configure(row=index - 1)
            frame.set_index(index)

    def edit_entry_script(self, entry: CardImportEntryFrame) -> None:
        """Open an entry's script in the Script Editor, or return to it if already open."""
        if entry is self._editing_entry:
            self._on_show_script_editor()
            return
        if self._editing_entry is not None:
            self._show_edit_in_progress()
            return
        if self._on_edit_script(entry.title, entry.get_script(), self._finish_script_edit):
            self._editing_entry = entry
            entry.set_script_editing(True)

    def _finish_script_edit(self, script_text: str | None) -> bool:
        """Unlock the edited entry and apply its script unless editing was cancelled."""
        entry = self._editing_entry
        if entry is None:
            return True
        self._editing_entry = None
        entry.set_script_editing(False)
        if script_text is not None:
            entry.set_script(script_text)
        return True

    def _show_edit_in_progress(self) -> None:
        """Explain that the open Script Editor session must be finished first."""
        show_error("Script Being Edited", f"Confirm or cancel the script for {self._editing_entry.title} in the Script Editor first.")

    def import_all(self) -> None:
        """Validate the card entry list and import all entries into the selected set."""
        if self._editing_entry is not None:
            self._show_edit_in_progress()
            return
        sets = self._content_service.list_sets()
        if not sets:
            show_error("No Sets", "Create a destination set before importing cards.")
            return
        selected_label = self.set_menu.get()
        selected_set = next((record for record in sets if selected_label == f"{record.name} [{record.code}]"), None)
        if selected_set is None:
            show_error("Set Selection", "Select a valid destination set.")
            return
        cards = [entry.get_value() for entry in self._entry_frames]
        if any(not card.script_text.strip() for card in cards):
            show_error("Missing Script", "Each card entry must include Forge script text.")
            return
        progress_dialog = ProgressDialog(self, "Importing Content")
        try:
            summary = self._content_service.import_cards(
                destination_set=selected_set,
                cards=cards,
                progress_callback=progress_dialog.update_progress,
            )
        except Exception as exc:
            progress_dialog.destroy()
            show_error("Import Failed", str(exc))
            return
        progress_dialog.destroy()
        detail_lines = [
            f"Imported: {summary.imported_count}",
            f"Failed: {summary.failed_count}",
        ]
        for result in summary.results:
            if result.success and result.warnings:
                detail_lines.append(f"{result.card_name}: imported with warnings: {'; '.join(result.warnings)}")
            elif result.success:
                detail_lines.append(f"{result.card_name}: imported")
            else:
                detail_lines.append(f"{result.card_name}: failed: {result.error}")
        show_info("Import Summary", "\n".join(detail_lines))
        if summary.imported_count > 0:
            self._on_import_complete()
