"""Reusable customtkinter widgets for the Forge content manager UI."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
import subprocess
import sys
from tkinter import Menu, messagebox
from tkinter import filedialog

import customtkinter as ctk

from forge_content_manager.constants import RARITY_LABELS
from forge_content_manager.models import CardImportInput


def bind_file_location_context_menu(
    tree,
    file_column: str,
    path_for_item: Callable[[str], Path | None],
) -> None:
    """Add a right-click menu to a Treeview file-path column."""
    menu = Menu(tree, tearoff=False)

    def show_menu(event) -> None:
        item = tree.identify_row(event.y)
        column = tree.identify_column(event.x)
        if not item or tree.identify_region(event.x, event.y) != "cell" or column != file_column:
            return
        path = path_for_item(item)
        if path is None:
            return
        _show_file_location_menu(tree, menu, path, event)

    tree.bind("<Button-3>", show_menu)


def bind_file_location_context_menu_to_widget(widget, path: Path) -> None:
    """Add the standard right-click file-location menu to a widget."""
    menu = Menu(widget, tearoff=False)
    widget.bind(
        "<Button-3>",
        lambda event: _show_file_location_menu(widget, menu, path, event),
    )


def _show_file_location_menu(widget, menu: Menu, path: Path, event) -> None:
    """Display the shared file-location menu at a widget event's pointer."""
    menu.delete(0, "end")
    menu.add_command(label="Open File Location", command=lambda: _open_file_location(widget, path))
    try:
        menu.tk_popup(event.x_root, event.y_root)
    finally:
        menu.grab_release()


def _open_file_location(widget, path: Path) -> None:
    """Open the containing folder and select the file where supported."""
    try:
        if sys.platform == "win32":
            subprocess.Popen(["explorer.exe", "/select,", str(path)])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path.parent)])
    except OSError as exc:
        messagebox.showerror("Open File Location Failed", str(exc), parent=widget.winfo_toplevel())


class LabeledValue(ctk.CTkFrame):
    """Compact read-only value display used in settings and overview panels."""

    def __init__(self, master: ctk.CTkBaseClass, label: str, value: str) -> None:
        """Create a two-line value display."""
        super().__init__(master)
        self.grid_columnconfigure(0, weight=1)
        caption = ctk.CTkLabel(self, text=label, font=ctk.CTkFont(size=12, weight="bold"))
        caption.grid(row=0, column=0, sticky="w", padx=12, pady=(10, 2))
        self._value_label = ctk.CTkLabel(self, text=value, justify="left", wraplength=240)
        self._value_label.grid(row=1, column=0, sticky="w", padx=12, pady=(0, 10))

    def set_value(self, value: str) -> None:
        """Update the displayed value text."""
        self._value_label.configure(text=value)


class CardImportEntryFrame(ctk.CTkFrame):
    """UI block for entering a single card script, image, and rarity."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        index: int,
        on_remove: Callable[[CardImportEntryFrame], None],
        on_edit_script: Callable[[CardImportEntryFrame], None],
    ) -> None:
        """Build the input controls used for one card import row.

        Args:
            master: Parent CustomTkinter widget.
            index: One-based position shown in the entry title.
            on_remove: Callback invoked when the user removes this entry.
            on_edit_script: Callback invoked to edit this entry in the Script Editor.
        """
        super().__init__(master)
        self._on_remove = on_remove
        self._on_edit_script = on_edit_script
        self._image_path: Path | None = None
        self._alternate_image_path: Path | None = None
        self._alternate_art_path: Path | None = None
        self._alternate_art_paths: list[Path] = []
        self.grid_columnconfigure(0, weight=1)

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=12, pady=(10, 8))
        header.grid_columnconfigure(0, weight=1)

        self._title_label = ctk.CTkLabel(header, text="", font=ctk.CTkFont(size=16, weight="bold"))
        self._title_label.grid(row=0, column=0, sticky="w")
        self.set_index(index)

        remove_button = ctk.CTkButton(header, text="Remove", command=self._handle_remove, width=90)
        remove_button.grid(row=0, column=1, sticky="e")

        script_header = ctk.CTkFrame(self, fg_color="transparent")
        script_header.grid(row=1, column=0, sticky="ew", padx=12)
        script_header.grid_columnconfigure(1, weight=1)
        self.script_label = ctk.CTkLabel(script_header, text="Card Script", font=ctk.CTkFont(weight="bold"))
        self.script_label.grid(row=0, column=0, sticky="w")
        self.script_hint = ctk.CTkLabel(script_header, text="", text_color=("gray40", "gray65"))
        self.script_hint.grid(row=0, column=1, sticky="w", padx=(12, 0))
        self.edit_script_button = ctk.CTkButton(script_header, text="", command=lambda: self._on_edit_script(self), width=170)
        self.edit_script_button.grid(row=0, column=2, sticky="e")

        self.script_textbox = ctk.CTkTextbox(self, height=220)
        self.script_textbox.grid(row=2, column=0, sticky="nsew", padx=12, pady=8)
        self.set_script_editing(False)

        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.grid(row=3, column=0, sticky="ew", padx=12, pady=(4, 12))
        footer.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(footer, text="Type").grid(row=0, column=0, sticky="w", padx=(0, 8))
        self.content_type_menu = ctk.CTkOptionMenu(footer, values=["Card", "Token"], command=self._update_type_controls)
        self.content_type_menu.grid(row=0, column=1, sticky="w")

        self.rarity_label = ctk.CTkLabel(footer, text="Rarity")
        self.rarity_label.grid(row=0, column=2, sticky="w", padx=(16, 8))

        self.rarity_menu = ctk.CTkOptionMenu(footer, values=list(RARITY_LABELS))
        self.rarity_menu.set("Common")
        self.rarity_menu.grid(row=0, column=3, sticky="w")

        self.token_script_name = ctk.CTkEntry(footer, placeholder_text="Token script ID (e.g. b_1_1_bird)", width=230)
        self.token_script_name.grid(row=0, column=4, sticky="w", padx=(12, 0))

        image_button = ctk.CTkButton(footer, text="Choose Front Image", command=self._pick_image, width=140)
        image_button.grid(row=0, column=5, sticky="e", padx=(12, 12))

        self.image_label = ctk.CTkLabel(footer, text="No image selected", width=320, anchor="w")
        self.image_label.grid(row=0, column=6, sticky="ew")
        alternate_image_button = ctk.CTkButton(footer, text="Choose Back Image", command=self._pick_alternate_image, width=170)
        alternate_image_button.grid(row=1, column=5, sticky="e", padx=(12, 12), pady=(8, 0))
        self.alternate_image_label = ctk.CTkLabel(footer, text="No back image selected", width=320, anchor="w")
        self.alternate_image_label.grid(row=1, column=6, sticky="ew", pady=(8, 0))
        ctk.CTkButton(footer, text="Choose Alternate Art", command=self._pick_alternate_art, width=170).grid(row=2, column=5, sticky="e", padx=(12, 12), pady=(8, 0))
        self.alternate_art_label = ctk.CTkLabel(footer, text="No alternate art selected", width=320, anchor="w")
        self.alternate_art_label.grid(row=2, column=6, sticky="ew", pady=(8, 0))
        self._update_type_controls("Card")

    @property
    def title(self) -> str:
        """Return the entry title shown to the user."""
        return self._title_label.cget("text")

    def set_index(self, index: int) -> None:
        """Update the one-based position shown in the entry title."""
        self._title_label.configure(text=f"Import Item {index}")

    def get_script(self) -> str:
        """Return the script text exactly as entered."""
        return self.script_textbox.get("1.0", "end-1c")

    def set_script(self, script_text: str) -> None:
        """Replace the script text. The entry must not be locked for editing."""
        self.script_textbox.delete("1.0", "end")
        self.script_textbox.insert("1.0", script_text)

    def set_script_editing(self, is_editing: bool) -> None:
        """Lock the script field while its text is open in the Script Editor.

        Args:
            is_editing: Whether the Script Editor currently holds this script.
        """
        self.script_textbox.configure(state="disabled" if is_editing else "normal")
        self.edit_script_button.configure(text="Return to Script Editor" if is_editing else "Edit in Script Editor")
        self.script_hint.configure(
            text="Currently open in the Script Editor." if is_editing else "Paste a Forge script here, or write one in the Script Editor."
        )

    def get_value(self) -> CardImportInput:
        """Return the current card import input captured by the frame."""
        script_text = self.script_textbox.get("1.0", "end").rstrip()
        content_type = self.content_type_menu.get().casefold()
        return CardImportInput(script_text=script_text, image_source=self._image_path, alternate_image_source=self._alternate_image_path, alternate_art_source=self._alternate_art_path, alternate_art_sources=self._alternate_art_paths, rarity=self.rarity_menu.get(), content_type=content_type, token_script_name=self.token_script_name.get().strip() or None)

    def _update_type_controls(self, content_type: str) -> None:
        is_token = content_type == "Token"
        self.script_label.configure(text=f"{content_type} Script")
        if is_token:
            self.token_script_name.grid()
            self.token_script_name.configure(state="normal")

            self.rarity_menu.grid_remove()
            self.rarity_label.grid_remove()
            self.rarity_menu.configure(state="disabled")
        else:
            self.token_script_name.grid_remove()
            self.token_script_name.configure(state="disabled")

            self.rarity_menu.grid()
            self.rarity_label.grid()
            self.rarity_menu.configure(state="normal")
        
        return

    def _pick_image(self) -> None:
        """Open a file dialog for choosing an image source."""
        file_name = filedialog.askopenfilename(
            title="Choose Card Image",
            filetypes=[("Image Files", "*.png;*.jpg;*.jpeg;*.webp;*.bmp")],
        )
        if not file_name:
            return
        self._image_path = Path(file_name)
        self.image_label.configure(text=self._image_path.name)

    def _pick_alternate_image(self) -> None:
        """Choose the image for the script's Alternate face, when it has one."""
        file_name = filedialog.askopenfilename(
            title="Choose Back Image",
            filetypes=[("Image Files", "*.png;*.jpg;*.jpeg;*.webp;*.bmp")],
        )
        if not file_name:
            return
        self._alternate_image_path = Path(file_name)
        self.alternate_image_label.configure(text=self._alternate_image_path.name)

    def _pick_alternate_art(self) -> None:
        """Choose alternate art independently from a second face."""
        file_names = filedialog.askopenfilenames(title="Choose Alternate Art", filetypes=[("Image Files", "*.png;*.jpg;*.jpeg;*.webp;*.bmp")])
        if file_names:
            self._alternate_art_paths = [Path(file_name) for file_name in file_names]
            self._alternate_art_path = None
            self.alternate_art_label.configure(text=f"{len(self._alternate_art_paths)} images: " + ", ".join(path.name for path in self._alternate_art_paths))

    def _handle_remove(self) -> None:
        """Invoke the owning tab's removal callback."""
        self._on_remove(self)
