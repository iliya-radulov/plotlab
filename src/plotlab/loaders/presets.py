"""Named import presets, matched to files by a name pattern such as ``*.xy``.

A preset holds the import options, the columns to hide and, when ``remember``
is on, the last column mapping (X, Y, ...) used for files of that pattern.
The store is a small JSON file. Where it lives is up to the caller (the GUI
puts it in the user's config folder).
"""

from __future__ import annotations

import fnmatch
import json
from dataclasses import dataclass, replace
from pathlib import Path

from .options import ImportOptions


@dataclass(frozen=True)
class ImportPreset:
    name: str
    pattern: str  # fnmatch pattern on the file name, case-insensitive
    options: ImportOptions
    hidden_columns: tuple[str, ...] = ()
    remember: bool = False  # keep ``mapping`` up to date with the last mapping used
    mapping: dict | None = None  # {"x": ..., "ys": [...], ...}; see plotting.MAPPING_FIELDS

    def matches(self, filename: str) -> bool:
        return fnmatch.fnmatch(filename.lower(), self.pattern.lower())


class PresetStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._presets: dict[str, ImportPreset] = {}
        if self.path.exists():
            self._read()

    def _read(self) -> None:
        data = json.loads(self.path.read_text(encoding="utf-8"))
        for item in data.get("presets", []):
            p = ImportPreset(
                item["name"],
                item["pattern"],
                ImportOptions.from_dict(item["options"]),
                hidden_columns=tuple(item.get("hidden_columns", ())),
                remember=bool(item.get("remember", False)),
                mapping=item.get("mapping"),
            )
            self._presets[p.name] = p

    def _write(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "presets": [
                {
                    "name": p.name,
                    "pattern": p.pattern,
                    "options": p.options.to_dict(),
                    "hidden_columns": list(p.hidden_columns),
                    "remember": p.remember,
                    "mapping": p.mapping,
                }
                for p in self._presets.values()
            ]
        }
        self.path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    def presets(self) -> list[ImportPreset]:
        return list(self._presets.values())

    def get(self, name: str) -> ImportPreset | None:
        return self._presets.get(name)

    def save(
        self,
        name: str,
        pattern: str,
        options: ImportOptions,
        *,
        hidden_columns: tuple[str, ...] = (),
        remember: bool = False,
        mapping: dict | None = None,
    ) -> ImportPreset:
        """Add or replace the preset called ``name``."""
        p = ImportPreset(name, pattern, options, tuple(hidden_columns), remember, mapping)
        self._presets[name] = p
        self._write()
        return p

    def update(self, name: str, **changes) -> ImportPreset:
        """Change fields of an existing preset (e.g. ``mapping=...``) and save."""
        p = replace(self._presets[name], **changes)
        self._presets[name] = p
        self._write()
        return p

    def delete(self, name: str) -> None:
        self._presets.pop(name, None)
        self._write()

    def match(self, path: str | Path) -> ImportPreset | None:
        """The most recently saved preset whose pattern matches the file name."""
        filename = Path(path).name
        for p in reversed(list(self._presets.values())):
            if p.matches(filename):
                return p
        return None
