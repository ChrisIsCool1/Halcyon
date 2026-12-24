"""Top-level application window."""

from __future__ import annotations

from collections.abc import Callable
import logging
import os
import shutil
import sys
from pathlib import Path

import customtkinter as ctk
from PIL import Image, ImageTk

from forge_content_manager.constants import APP_NAME, LOG_FILENAME
from forge_content_manager.logging_config import configure_logging
from forge_content_manager.services.content_service import ForgeContentService
from forge_content_manager.models import ForgePaths
from forge_content_manager.services.settings_service import SettingsService
from forge_content_manager.services.script_authoring_service import ScriptAuthoringService
from forge_content_manager.services.documentation_pack import validate_pack
from forge_content_manager.services.help_wiki_service import default_help_root, load_help_wiki
from forge_content_manager.ui.tabs.card_browser_tab import CardBrowserTab
from forge_content_manager.ui.tabs.card_import_tab import CardImportTab
from forge_content_manager.ui.tabs.help_tab import HelpTab
from forge_content_manager.ui.tabs.settings_tab import SettingsTab
from forge_content_manager.ui.tabs.set_manager_tab import SetManagerTab
from forge_content_manager.ui.tabs.script_editor_tab import ScriptEditorTab
from forge_content_manager.ui.dialogs import confirm_action, show_error


class ForgeContentManagerApp(ctk.CTk):
    """Main application window for Halcyon."""

    def __init__(self, content_service: ForgeContentService, settings_service: SettingsService) -> None:
        """Initialize the root window, persisted settings, and all tab content."""
        super().__init__()
        self._logger = logging.getLogger(self.__class__.__name__)
        self._content_service = content_service
        self._settings_service = settings_service
        self._settings = settings_service.load()
        reference_database = settings_service._paths.settings_file.parent / "script_reference_cards.sqlite3"
        self._documentation_database = settings_service._paths.settings_file.parent / "script_documentation.sqlite3"
        active_documentation = self._documentation_database if self._settings.documentation_pack_source and self._documentation_database.exists() else None
        self._authoring_service = ScriptAuthoringService(self._settings.reference_cards_dir, reference_database, active_documentation)

        self.title(APP_NAME)
        self._set_window_icon()
        self.protocol("WM_DELETE_WINDOW", self._handle_close)
        self.geometry("1360x900")
        self.minsize(1180, 760)
        ctk.set_appearance_mode(self._settings.appearance_mode)
        ctk.set_default_color_theme("blue")

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        header = ctk.CTkFrame(self, corner_radius=0)
        header.grid(row=0, column=0, sticky="ew")
        header.grid_columnconfigure(0, weight=1)

        title_row = ctk.CTkFrame(header, fg_color="transparent")
        title_row.grid(row=0, column=0, sticky="w", padx=24, pady=(14, 4))

        logo_path = self._asset_path("logo.png")
        logo_source = Image.open(logo_path)
        self._logo_image = ctk.CTkImage(
            light_image=logo_source,
            dark_image=logo_source,
            size=(40, 45),
        )
        logo = ctk.CTkLabel(title_row, text="", image=self._logo_image)
        logo.grid(row=0, column=0, padx=(0, 12))

        title = ctk.CTkLabel(
            title_row,
            text=APP_NAME,
            font=ctk.CTkFont(size=30, weight="bold"),
        )
        title.grid(row=0, column=1, sticky="w")

        subtitle = ctk.CTkLabel(
            header,
            text="Manage Forge custom sets, scripts, images, packages, and backups.",
            font=ctk.CTkFont(size=14),
        )
        subtitle.grid(row=1, column=0, sticky="w", padx=24, pady=(0, 16))

        self.tabview = ctk.CTkTabview(
            self,
            segmented_button_selected_hover_color=("#2559b5", "#2559b5"),
            command=self._handle_tab_changed,
        )
        self.tabview.grid(row=1, column=0, sticky="nsew", padx=18, pady=(0, 18))

        for tab_name in ("Sets", "Import", "Cards", "Script Editor", "Settings", "Help"):
            self.tabview.add(tab_name)
            self.tabview.tab(tab_name).grid_columnconfigure(0, weight=1)
            self.tabview.tab(tab_name).grid_rowconfigure(0, weight=1)

        self.set_manager_tab = SetManagerTab(
            master=self.tabview.tab("Sets"),
            content_service=self._content_service,
            on_sets_changed=self.refresh_data_views,
        )
        self.set_manager_tab.grid(row=0, column=0, sticky="nsew")

        self.card_import_tab = CardImportTab(
            master=self.tabview.tab("Import"),
            content_service=self._content_service,
            on_import_complete=self._handle_import_complete,
            on_edit_script=self._handle_edit_import_script,
            on_show_script_editor=self._show_script_editor,
        )
        self.card_import_tab.grid(row=0, column=0, sticky="nsew")

        self.card_browser_tab = CardBrowserTab(
            master=self.tabview.tab("Cards"),
            content_service=self._content_service,
            on_cards_changed=self.refresh_data_views,
            on_edit_script=self._handle_edit_card_script,
            on_show_script_editor=self._show_script_editor,
        )
        self.card_browser_tab.grid(row=0, column=0, sticky="nsew")

        self.script_editor_tab = ScriptEditorTab(
            master=self.tabview.tab("Script Editor"),
            content_service=self._content_service,
            authoring_service=self._authoring_service,
            on_import_complete=self._handle_import_complete,
        )
        self.script_editor_tab.grid(row=0, column=0, sticky="nsew")

        self.settings_tab = SettingsTab(
            master=self.tabview.tab("Settings"),
            settings_service=self._settings_service,
            current_settings=self._settings,
            on_appearance_changed=self._handle_appearance_mode_change,
            on_forge_paths_changed=self._handle_forge_paths_changed,
            on_reference_cards_changed=self._handle_reference_cards_changed,
            on_documentation_pack_imported=self._handle_documentation_pack_imported,
            on_documentation_pack_reset=self._handle_documentation_pack_reset,
        )
        self.settings_tab.grid(row=0, column=0, sticky="nsew")

        self.help_tab = HelpTab(
            master=self.tabview.tab("Help"),
            groups=load_help_wiki(default_help_root()),
        )
        self.help_tab.grid(row=0, column=0, sticky="nsew")

        self.refresh_data_views()

    @staticmethod
    def _asset_path(filename: str) -> Path:
        """Resolve an asset from either the source tree or a PyInstaller bundle."""
        bundle_root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[3]))
        return bundle_root / filename

    def _set_window_icon(self) -> None:
        """Set the title-bar and taskbar icon from the bundled application logo."""
        try:
            icon_source = Image.open(self._asset_path("logo.png"))
            self._window_icon = ImageTk.PhotoImage(icon_source)
            self.iconphoto(True, self._window_icon)
        except (OSError, RuntimeError) as exc:
            self._logger.warning("Could not load application window icon: %s", exc)

    def refresh_data_views(self) -> None:
        """Refresh all data-driven tabs after content has changed."""
        self.set_manager_tab.refresh()
        self.card_import_tab.refresh_sets()
        self.card_browser_tab.refresh()
        self.script_editor_tab.refresh_sets()

    def _handle_close(self) -> None:
        """Close the application unless a card or its script has unsaved changes."""
        if self.card_browser_tab.has_unsaved_changes() or self.script_editor_tab.has_unsaved_edit():
            if not confirm_action("Unsaved Changes", "Discard your unsaved changes and close the application?"):
                return
        self.destroy()

    def _handle_tab_changed(self) -> None:
        """Dismiss Script Editor completion when navigating between tabs."""
        self.script_editor_tab.dismiss_completion()

    def _show_script_editor(self) -> None:
        """Switch to the Script Editor with the caret ready for typing."""
        self.tabview.set("Script Editor")
        self.script_editor_tab.editor.focus_set()

    def _handle_edit_import_script(self, title: str, script_text: str, on_finish: Callable[[str | None], bool]) -> bool:
        """Edit an import entry's script, returning to the Import tab when finished."""
        return self._edit_script_for_tab("Import", "Confirm", title, script_text, on_finish)

    def _handle_edit_card_script(self, title: str, script_text: str, on_finish: Callable[[str | None], bool]) -> bool:
        """Edit an installed card's script, returning to the Cards tab when finished."""
        return self._edit_script_for_tab("Cards", "Save Changes", title, script_text, on_finish)

    def _edit_script_for_tab(
        self, tab_name: str, confirm_label: str, title: str, script_text: str, on_finish: Callable[[str | None], bool]
    ) -> bool:
        """Open a tab's script in the Script Editor and return to that tab afterward.

        Args:
            tab_name: Tab to show when editing finishes.
            confirm_label: Text for the button that accepts the edited script.
            title: Name of the edited item.
            script_text: Current script text.
            on_finish: Receives the result and returns whether it was accepted.

        Returns:
            Whether editing started.
        """

        def finish(edited_text: str | None) -> bool:
            accepted = on_finish(edited_text)
            if accepted:
                self.tabview.set(tab_name)
            return accepted

        started = self.script_editor_tab.begin_edit(title, script_text, confirm_label, finish)
        if started:
            self._show_script_editor()
        return started

    def _handle_import_complete(self) -> None:
        """Refresh dependent views after a successful import workflow."""
        self.refresh_data_views()
        self.tabview.set("Cards")

    def _handle_appearance_mode_change(self, appearance_mode: str) -> None:
        """Apply and persist a new appearance mode selection."""
        self._settings.appearance_mode = appearance_mode  # type: ignore[assignment]
        self._settings_service.save(self._settings)
        ctk.set_appearance_mode(appearance_mode)
        self._logger.info("Appearance mode changed to %s", appearance_mode)

    def _handle_forge_paths_changed(self, paths: ForgePaths) -> bool:
        """Apply a new Forge folder configuration to every content tab."""
        try:
            configure_logging(paths.logs_dir / LOG_FILENAME)
            self._content_service.reconfigure(paths)
        except OSError as exc:
            show_error("Forge Paths", f"Could not use the selected folder:\n{exc}")
            return False
        self._settings_service.set_paths(paths)
        self.refresh_data_views()
        self._logger.info("Forge paths changed")
        return True

    def _handle_reference_cards_changed(self, directory) -> None:
        """Apply the optional Script Editor reference-card location."""
        self._authoring_service.set_reference_cards_dir(directory)
        self.script_editor_tab.refresh_reference_cards()

    def _handle_documentation_pack_imported(self, source: Path) -> bool:
        """Validate and atomically install a user-selected documentation pack."""
        try:
            validate_pack(source)
            temporary = self._documentation_database.with_suffix(".building.sqlite3")
            self._documentation_database.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, temporary)
            validate_pack(temporary)
            os.replace(temporary, self._documentation_database)
        except (OSError, ValueError) as exc:
            show_error("Documentation Pack", str(exc))
            return False
        self._settings.documentation_pack_source = source
        self._settings_service.save(self._settings)
        self._authoring_service.set_documentation_path(self._documentation_database)
        self.script_editor_tab._handle_editor_change()
        return True

    def _handle_documentation_pack_reset(self) -> None:
        """Return to the documentation bundled with the application."""
        self._settings.documentation_pack_source = None
        self._settings_service.save(self._settings)
        self._authoring_service.set_documentation_path(None)
        self.script_editor_tab._handle_editor_change()

