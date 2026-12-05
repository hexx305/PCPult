"""Per-owner shortcuts and validation shared by Firefox commands and bookmarks."""
import json
import os
from pathlib import Path
from urllib.parse import urlsplit


def website(value):
    error = "Введите полный адрес, например https://www.mozilla.org."
    if (not value or len(value) > 2048 or any(c.isspace() or not c.isprintable() for c in value)
            or any(c in value for c in '\\"<>')):
        raise ValueError(error)
    try:
        parts = urlsplit(value)
        host = parts.hostname
        port = parts.port
    except ValueError:
        raise ValueError(error) from None
    if parts.scheme not in ("https", "http") or not host or parts.username is not None or port == 0:
        raise ValueError(error)
    return value


class Shortcuts:
    def __init__(self, path: Path):
        self.path = path
        self.data = {"apps": {}, "sites": {}}
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or any(
                not isinstance(data.get(kind), dict) or
                not all(isinstance(k, str) and isinstance(v, str) for k, v in data[kind].items())
                for kind in self.data
            ):
                raise ValueError(f"Проверьте файл списка приложений и сайтов: {path}")
            self.data = data

    def add(self, kind, name, target):
        entries = self.data[kind]
        if target in entries.values():
            raise ValueError("Уже есть в списке.")
        if any(key.casefold() == name.casefold() for key in entries):
            raise ValueError("Это название уже занято. Выберите другое.")
        updated = {**self.data, kind: {**entries, name: target}}
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(updated, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temp, self.path)
        self.data = updated
