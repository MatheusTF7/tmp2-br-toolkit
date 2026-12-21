"""Persist the last installation and its inventory in local application data."""

import json
import os
import tempfile
from pathlib import Path


def default_state_path() -> Path:
    local_data = os.environ.get("LOCALAPPDATA")
    directory = Path(local_data) if local_data else Path.home() / "AppData" / "Local"
    return directory / "TMP2 BR Toolkit" / "installation.json"


def load_state(path: Path) -> tuple[dict | None, dict | None]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, None

    if not isinstance(data, dict) or data.get("version") != 1:
        return None, None

    source = data.get("source")
    if not isinstance(source, dict):
        return None, None

    root = source.get("root")
    executable = source.get("executable")
    if not isinstance(root, str) or not Path(root).is_absolute():
        return None, None
    if executable is not None and (
        not isinstance(executable, str)
        or Path(executable).name != executable
        or Path(executable).suffix.casefold() != ".exe"
    ):
        return None, None

    source = {"root": root, "executable": executable}
    inventory = data.get("inventory")
    if not isinstance(inventory, dict) or any(
        inventory.get(key) != source.get(key) for key in ("root", "executable")
    ):
        return source, None
    for key in ("directories", "files", "skipped"):
        values = inventory.get(key)
        if not isinstance(values, list) or not all(isinstance(item, str) for item in values):
            return source, None

    return source, inventory


def save_state(path: Path, source: dict, inventory: dict | None) -> None:
    write_local_json(path, {"version": 1, "source": source, "inventory": inventory})


def write_local_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as temporary:
            temporary_path = Path(temporary.name)
            json.dump(data, temporary)
        temporary_path.replace(path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
