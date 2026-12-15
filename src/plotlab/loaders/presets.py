"""Named import presets, matched to files by a name pattern such as ``*.xy``.

The store is a small JSON file. Where it lives is up to the caller (the GUI
will put it in the user's config folder).
"""

from __future__ import annotations

import fnmatch
import json
from dataclasses import dataclass
from pathlib import Path

from .options import ImportOptions


@dataclass(frozen=True)
class ImportPreset:
    name: str
    pattern: str  # fnmatch pattern on the file name, case-insensitive
    options: ImportOptions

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
                item["name"], item["pattern"], ImportOptions.from_dict(item["options"])
            )
            self._presets[p.name] = p

    def _write(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "presets": [
                {"name": p.name, "pattern": p.pattern, "options": p.options.to_dict()}
                for p in self._presets.values()
            ]
        }
        self.path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    def presets(self) -> list[ImportPreset]:
        return list(self._presets.values())

    def save(self, name: str, pattern: str, options: ImportOptions) -> ImportPreset:
        """Add or replace the preset called ``name``."""
        p = ImportPreset(name, pattern, options)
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
