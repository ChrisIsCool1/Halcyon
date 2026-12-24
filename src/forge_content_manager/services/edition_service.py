"""Edition file parsing and writing helpers for Forge custom sets."""

from __future__ import annotations

import logging
import re
from collections.abc import Iterator
from pathlib import Path

from forge_content_manager.constants import SET_TYPE_CUSTOM
from forge_content_manager.models import EditionCardEntry, EditionDocument, EditionTokenEntry, ForgePaths, ForgeSetRecord
from forge_content_manager.services.backup_service import BackupService
from forge_content_manager.services.script_service import (
    make_set_filename,
    normalize_card_name,
    normalize_edition_card_name,
    token_script_key,
)


def _iter_sections(lines: list[str]) -> Iterator[tuple[str, str]]:
    """Yield the section and stripped text for each line; headers and comments yield empty text."""
    section = ""
    for raw_line in lines:
        line = raw_line.lstrip("\ufeff").strip()
        if line.startswith("[") and line.endswith("]"):
            section = line.casefold()
            line = ""
        elif line.startswith("#"):
            line = ""
        yield section, line


def _parse_metadata_line(line: str) -> tuple[str, str] | None:
    """Parse a ``Key=Value`` line."""
    key, separator, value = line.partition("=")
    return (key.strip(), value.strip()) if separator else None


def _parse_card_line(line: str) -> EditionCardEntry | None:
    """Parse a card row, accepting collector numbers such as ``12``, ``12a`` and ``M1``."""
    parts = line.split(maxsplit=2)
    if len(parts) != 3:
        return None
    number, rarity_code, card_name = parts
    has_lettered_number = any(char.isdigit() for char in number) and len(rarity_code) == 1 and rarity_code.isalpha()
    if not number.isdigit() and not has_lettered_number:
        return None
    return EditionCardEntry(collector_number=number, rarity_code=rarity_code, card_name=card_name)


def _parse_token_line(line: str) -> EditionTokenEntry | None:
    """Parse a token row, whose collector number is optional."""
    parts = line.split(maxsplit=1)
    if not parts:
        return None
    if len(parts) == 2 and parts[0].isdecimal():
        return EditionTokenEntry(collector_number=int(parts[0]), script_name=parts[1])
    if len(parts) == 1 or parts[1].startswith("@"):
        return EditionTokenEntry(collector_number=None, script_name=line)
    return None


def _format_card(entry: EditionCardEntry) -> str:
    """Format a card entry as an edition row."""
    return f"{entry.collector_number} {entry.rarity_code} {entry.card_name}"


def _format_token(entry: EditionTokenEntry) -> str:
    """Format a token entry as an edition row."""
    return entry.script_name if entry.collector_number is None else f"{entry.collector_number} {entry.script_name}"


def _append_to_section(lines: list[str], header: str, new_lines: list[str]) -> None:
    """Insert rows after a section's last non-blank line, adding the section if it is missing."""
    if not new_lines:
        return
    last_line = None
    for index, (section, _) in enumerate(_iter_sections(lines)):
        if section == header and lines[index].strip():
            last_line = index
    if last_line is not None:
        lines[last_line + 1:last_line + 1] = new_lines
        return
    while lines and not lines[-1].strip():
        lines.pop()
    lines.extend([*([""] if lines else []), header, *new_lines, ""])


def _leading_number(value: str) -> int:
    """Return the leading integer of a collector number, or zero when there is none."""
    match = re.match(r"[0-9]+", value)
    return int(match.group()) if match else 0


def _collector_sort_key(entry: EditionCardEntry) -> tuple[bool, int, str]:
    """Order collector numbers naturally: ``2``, ``2a``, ``10``, then prefixed ones like ``M1``."""
    number = entry.collector_number
    return not number[:1].isdigit(), _leading_number(number), number


def _next_card_number(document: EditionDocument) -> int:
    """Return the number following the highest card number in the set."""
    return max((_leading_number(card.collector_number) for card in document.cards), default=0) + 1


def _next_token_number(document: EditionDocument) -> int:
    """Return the next token number, counting ``[other]`` rows since they share the numbering."""
    numbers = [token.collector_number or 0 for token in document.tokens]
    numbers.extend(_leading_number(line) for section, line in _iter_sections(document.source_lines) if section == "[other]")
    return max(numbers, default=0) + 1


class EditionService:
    """Manage Forge edition metadata files stored under the custom editions folder."""

    def __init__(self, paths: ForgePaths, backup_service: BackupService) -> None:
        """Store path dependencies and logging facilities."""
        self._paths = paths
        self._backup_service = backup_service
        self._logger = logging.getLogger(self.__class__.__name__)

    def list_sets(self) -> list[ForgeSetRecord]:
        """Load all custom sets from the Forge editions directory."""
        results: list[ForgeSetRecord] = []
        for file_path in sorted(self._paths.custom_editions_dir.glob("*.txt")):
            document = self.parse_edition_file(file_path)
            results.append(
                ForgeSetRecord(
                    name=document.metadata.get("Name", file_path.stem),
                    code=document.metadata.get("Code", ""),
                    date=document.metadata.get("Date", ""),
                    set_type=document.metadata.get("Type", SET_TYPE_CUSTOM),
                    card_count=len(document.cards),
                    file_path=file_path,
                )
            )
        return results

    def create_set(self, name: str, code: str, date_value: str, set_type: str = SET_TYPE_CUSTOM) -> ForgeSetRecord:
        """Create a new custom set edition file."""
        file_path = self._paths.custom_editions_dir / make_set_filename(name)
        if file_path.exists():
            raise FileExistsError(f"A set named '{name}' already exists.")
        document = EditionDocument(
            metadata={"Code": code, "Name": name, "Date": date_value, "Type": set_type or SET_TYPE_CUSTOM},
            cards=[],
            file_path=file_path,
        )
        self.write_document(document, backup_existing=False)
        return ForgeSetRecord(name=name, code=code, date=date_value, set_type=set_type, card_count=0, file_path=file_path)

    def parse_edition_file(self, file_path: Path) -> EditionDocument:
        """Parse an edition file from disk into structured metadata and card entries."""
        # Decode bytes directly so the file's own line endings can be detected.
        return self.parse_edition_text(file_path.read_bytes().decode("utf-8"), file_path)

    def parse_edition_text(self, content: str, file_path: Path | None = None) -> EditionDocument:
        """Parse edition content from raw text, retaining the original lines for saving."""
        document = EditionDocument(
            metadata={},
            cards=[],
            file_path=file_path,
            source_lines=content.replace("\r\n", "\n").split("\n"),
            newline="\r\n" if "\r\n" in content else "\n",
        )
        for index, (section, line) in enumerate(_iter_sections(document.source_lines)):
            if section == "[metadata]":
                pair = _parse_metadata_line(line)
                if pair is not None:
                    document.metadata[pair[0]] = pair[1]
            elif section == "[cards]":
                card = _parse_card_line(line)
                if card is not None:
                    card.source_line = index
                    document.cards.append(card)
            elif section == "[tokens]":
                token = _parse_token_line(line)
                if token is not None:
                    token.source_line = index
                    document.tokens.append(token)
        return document

    def serialize_document(self, document: EditionDocument) -> str:
        """Serialize an edition document, changing only the lines whose entries changed.

        Unmodelled sections, metadata fields, comments and ordering are kept as
        they appeared in the source text. The result always uses ``\\n`` endings.
        """
        source_lines = document.source_lines or ["[metadata]", "", "[cards]", ""]
        cards = {entry.source_line: entry for entry in document.cards if entry.source_line is not None}
        tokens = {entry.source_line: entry for entry in document.tokens if entry.source_line is not None}
        original_metadata = dict(
            pair
            for section, line in _iter_sections(source_lines)
            if section == "[metadata]" and (pair := _parse_metadata_line(line)) is not None
        )

        output: list[str] = []
        for index, (section, line) in enumerate(_iter_sections(source_lines)):
            raw_line = source_lines[index]
            if section == "[metadata]" and (pair := _parse_metadata_line(line)) is not None:
                key = pair[0]
                if key not in document.metadata:
                    continue
                if document.metadata[key] != original_metadata[key]:
                    raw_line = f"{key}={document.metadata[key]}"
            elif section == "[cards]" and (original_card := _parse_card_line(line)) is not None:
                card = cards.get(index)
                if card is None:
                    continue
                if card != original_card:
                    raw_line = _format_card(card)
            elif section == "[tokens]" and (original_token := _parse_token_line(line)) is not None:
                token = tokens.get(index)
                if token is None:
                    continue
                if token != original_token:
                    raw_line = _format_token(token)
            output.append(raw_line)

        _append_to_section(
            output, "[metadata]", [f"{key}={value}" for key, value in document.metadata.items() if key not in original_metadata]
        )
        _append_to_section(output, "[cards]", [_format_card(entry) for entry in document.cards if entry.source_line is None])
        _append_to_section(output, "[tokens]", [_format_token(entry) for entry in document.tokens if entry.source_line is None])
        return "\n".join(output)

    def write_document(self, document: EditionDocument, backup_existing: bool = True) -> None:
        """Write a parsed edition document to disk, backing up prior content when requested."""
        if document.file_path is None:
            raise ValueError("Edition document has no file path.")
        document.file_path.parent.mkdir(parents=True, exist_ok=True)
        if backup_existing and document.file_path.exists():
            self._backup_service.backup_file(document.file_path)
        document.file_path.write_text(self.serialize_document(document), encoding="utf-8", newline=document.newline)
        self._logger.info("Wrote edition file %s", document.file_path)

    def update_set_metadata(
        self,
        file_path: Path,
        name: str,
        code: str,
        date_value: str,
        set_type: str,
    ) -> ForgeSetRecord:
        """Update metadata for an existing custom set, renaming the edition file if necessary."""
        document = self.parse_edition_file(file_path)
        document.metadata.update({"Name": name, "Code": code, "Date": date_value, "Type": set_type or SET_TYPE_CUSTOM})
        new_file_path = file_path.parent / make_set_filename(name)
        if new_file_path != file_path and new_file_path.exists():
            raise FileExistsError(f"A set named '{name}' already exists.")
        if new_file_path != file_path:
            self._backup_service.backup_file(file_path)
            file_path.rename(new_file_path)
            document.file_path = new_file_path
        self.write_document(document)
        return ForgeSetRecord(name=name, code=code, date=date_value, set_type=set_type, card_count=len(document.cards), file_path=new_file_path)

    def add_or_update_card(self, file_path: Path, card_name: str, rarity_code: str) -> EditionCardEntry:
        """Add a new card to a set or update the existing rarity if it is already present."""
        document = self.parse_edition_file(file_path)
        normalized_name = normalize_card_name(card_name)
        existing = next((card for card in document.cards if normalize_edition_card_name(card.card_name) == normalized_name), None)
        if existing is not None:
            existing.rarity_code = rarity_code
            self.write_document(document)
            return existing
        new_entry = EditionCardEntry(collector_number=str(_next_card_number(document)), rarity_code=rarity_code, card_name=card_name)
        document.cards.append(new_entry)
        self.write_document(document)
        return new_entry

    def add_alternate_art_entries(self, file_path: Path, card_name: str, rarity_code: str, art_labels: list[str]) -> list[EditionCardEntry]:
        """Add one same-name edition row for each unlisted alternate-art label."""
        document = self.parse_edition_file(file_path)
        existing_names = {entry.card_name.casefold() for entry in document.cards}
        next_number = _next_card_number(document)
        added: list[EditionCardEntry] = []
        for label in art_labels:
            entry_name = f"{card_name} @{label}"
            if entry_name.casefold() in existing_names:
                continue
            entry = EditionCardEntry(collector_number=str(next_number), rarity_code=rarity_code, card_name=entry_name)
            document.cards.append(entry)
            added.append(entry)
            existing_names.add(entry_name.casefold())
            next_number += 1
        if added:
            self.write_document(document)
        return added

    def get_card_art_labels(self, file_path: Path, card_name: str) -> list[str]:
        """Return display labels for each same-name art entry in edition order."""
        document = self.parse_edition_file(file_path)
        normalized_name = normalize_card_name(card_name)
        entries = sorted(
            (entry for entry in document.cards if normalize_edition_card_name(entry.card_name) == normalized_name),
            key=_collector_sort_key,
        )
        if not entries:
            return [card_name]

        credits = [entry.card_name.partition("@")[2].strip() for entry in entries]
        credit_counts: dict[str, int] = {}
        for credit in credits:
            if credit:
                key = credit.casefold()
                credit_counts[key] = credit_counts.get(key, 0) + 1
        credit_occurrences: dict[str, int] = {}
        plain_count = sum(not credit for credit in credits)
        plain_index = 0
        labels: list[str] = []
        for credit in credits:
            if credit:
                key = credit.casefold()
                occurrence = credit_occurrences.get(key, 0) + 1
                credit_occurrences[key] = occurrence
                labels.append(f"{credit} ({occurrence})" if credit_counts[key] > 1 else credit)
            elif plain_count > 1:
                plain_index += 1
                labels.append(f"{card_name} [{plain_index}]")
            else:
                labels.append(card_name)
        return labels

    def remove_card_art_entry(self, file_path: Path, card_name: str, art_index: int) -> None:
        """Remove one same-name art entry by its one-based art index."""
        document = self.parse_edition_file(file_path)
        normalized_name = normalize_card_name(card_name)
        entries = sorted(
            (entry for entry in document.cards if normalize_edition_card_name(entry.card_name) == normalized_name),
            key=_collector_sort_key,
        )
        if len(entries) <= 1:
            raise ValueError("The only art entry for a card cannot be deleted.")
        if art_index < 1 or art_index > len(entries):
            raise ValueError("The selected card art entry no longer exists.")
        removed = entries[art_index - 1]
        document.cards = [entry for entry in document.cards if entry is not removed]
        self.write_document(document)

    def remove_card(self, file_path: Path, card_name: str) -> bool:
        """Remove a card entry from the provided edition file."""
        document = self.parse_edition_file(file_path)
        normalized_name = normalize_card_name(card_name)
        remaining_cards = [card for card in document.cards if normalize_edition_card_name(card.card_name) != normalized_name]
        if len(remaining_cards) == len(document.cards):
            return False
        document.cards = remaining_cards
        self.write_document(document)
        return True

    def add_or_update_token(self, file_path: Path, script_name: str) -> EditionTokenEntry:
        """Add a token script to an edition, assigning the next token number."""
        document = self.parse_edition_file(file_path)
        key = token_script_key(script_name)
        existing = next((token for token in document.tokens if token_script_key(token.script_name) == key), None)
        if existing is not None:
            return existing
        entry = EditionTokenEntry(collector_number=_next_token_number(document), script_name=script_name)
        document.tokens.append(entry)
        self.write_document(document)
        return entry

    def remove_token(self, file_path: Path, script_name: str) -> bool:
        """Remove a token script reference from an edition."""
        document = self.parse_edition_file(file_path)
        key = token_script_key(script_name)
        remaining = [token for token in document.tokens if token_script_key(token.script_name) != key]
        if len(remaining) == len(document.tokens):
            return False
        document.tokens = remaining
        self.write_document(document)
        return True

    def find_sets_for_token(self, script_name: str) -> list[ForgeSetRecord]:
        """Return all custom sets that reference the specified token script."""
        key = token_script_key(script_name)
        return [
            set_record for set_record in self.list_sets()
            if any(token_script_key(token.script_name) == key for token in self.parse_edition_file(set_record.file_path).tokens)
        ]

    def rename_card_references(self, old_name: str, new_name: str) -> int:
        """Rename card references across all custom set edition files."""
        updated_files = 0
        for set_record in self.list_sets():
            document = self.parse_edition_file(set_record.file_path)
            changed = False
            for entry in document.cards:
                if normalize_edition_card_name(entry.card_name) == normalize_card_name(old_name):
                    credit = entry.card_name.partition("@")[2].strip()
                    entry.card_name = f"{new_name} @{credit}" if credit else new_name
                    changed = True
            if changed:
                self.write_document(document)
                updated_files += 1
        return updated_files

    def find_sets_for_card(self, card_name: str) -> list[ForgeSetRecord]:
        """Return all custom sets that reference the specified card name."""
        matches: list[ForgeSetRecord] = []
        for set_record in self.list_sets():
            document = self.parse_edition_file(set_record.file_path)
            if any(normalize_edition_card_name(entry.card_name) == normalize_card_name(card_name) for entry in document.cards):
                matches.append(set_record)
        return matches
