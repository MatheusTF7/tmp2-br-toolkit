"""Persist the desktop theme and backdrop independently of the installation."""

import json
from pathlib import Path

from .installation_state import write_local_json

THEMES = ("classic", "soft", "night")
BACKDROPS = ("flat", "curtains")


def load_appearance(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    theme = data.get("theme")
    backdrop = data.get("backdrop")
    return {
        "theme": theme if theme in THEMES else THEMES[0],
        "backdrop": backdrop if backdrop in BACKDROPS else BACKDROPS[0],
    }


def save_appearance(path: Path, theme: str, backdrop: str) -> dict:
    if theme not in THEMES or backdrop not in BACKDROPS:
        raise ValueError("Tema ou fundo desconhecido.")
    selection = {"theme": theme, "backdrop": backdrop}
    write_local_json(path, selection)
    return selection
