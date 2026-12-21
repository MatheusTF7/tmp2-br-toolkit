"""Read one position whose question, answer and narration can be linked locally."""

import json
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath

from .inventory import listed_file


def _read_record(path: Path) -> dict | None:
    try:
        with path.open(encoding="utf-8-sig") as source:
            if source.read(1) not in ("{", " ", "\t", "\r", "\n"):
                return None
            source.seek(0)
            data = json.load(source)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _arrays(record: dict):
    return (value for value in record.values() if isinstance(value, list))


def _strings(record: dict):
    return (value for value in record.values() if isinstance(value, str) and value.strip())


def _answer(row: dict) -> tuple[list[str], int] | None:
    matches = []
    for options in _arrays(row):
        texts = []
        flags = []
        for option in options:
            if not isinstance(option, dict):
                break
            labels = list(_strings(option))
            marked = [item for item in option.values() if isinstance(item, bool)]
            if len(labels) != 1 or len(marked) != 1:
                break
            texts.append(labels[0])
            flags.append(marked[0])
        if len({text.strip().casefold() for text in texts}) == len(options) >= 2 and sum(flags) == 1:
            matches.append((texts, flags.index(True)))
    return matches[0] if len(matches) == 1 else None


def _catalogs(root: Path, files: set[str], directories: list[str]):
    children = defaultdict(set)
    for directory in directories:
        path = PurePosixPath(directory)
        children[path.parent].add(path.name)

    for name in sorted(files):
        path = PurePosixPath(name)
        family = path.with_suffix("")
        if not children.get(family) or "pt-br" not in (part.casefold() for part in path.parts):
            continue
        try:
            data = _read_record(listed_file(root, files, name))
        except (OSError, RuntimeError, ValueError):
            continue
        if data is None:
            continue

        for rows in _arrays(data):
            if not rows or not all(isinstance(row, dict) for row in rows):
                continue
            pairs = []
            for row in rows:
                ids = children[family].intersection(_strings(row))
                if len(ids) == 1:
                    pairs.append((ids.pop(), row))
            if len(pairs) == len(rows) and any(_answer(row) for _, row in pairs):
                yield family, pairs


def _is_vorbis(path: Path) -> bool:
    with path.open("rb") as audio:
        header = audio.read(27)
        if len(header) != 27 or not header.startswith(b"OggS"):
            return False
        audio.read(header[26])
        return audio.read(7) == b"\x01vorbis"


def _position(root: Path, files: set[str], by_folder: dict, folder: PurePosixPath, row: dict):
    answer = _answer(row)
    if answer is None:
        return None

    paths = {name: listed_file(root, files, name) for name in by_folder.get(folder, ())}
    tracks = [path for path in paths.values() if _is_vorbis(path)]
    if len(tracks) != 1:
        return None

    track = tracks[0]
    links = []
    repeated = {value for value, count in Counter(_strings(row)).items() if count > 1}
    for path in paths.values():
        if path == track:
            continue
        data = _read_record(path)
        if data is None:
            continue
        for entries in _arrays(data):
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                values = set(_strings(entry))
                if values.intersection((track.name, track.stem)):
                    links.append(values & repeated)

    if len(links) != 1 or len(links[0]) != 1:
        return None

    options, correct = answer
    return {
        "id": folder.name,
        "prompt": links[0].pop(),
        "options": options,
        "correctIndex": correct,
        "audio": track.relative_to(root).as_posix(),
        "audioType": "audio/ogg",
    }


def discover_local_position(inventory: dict) -> dict:
    """Resolve a single position with one audio track in a unique largest linked catalog."""
    root = Path(inventory["root"])
    files = set(inventory["files"])
    candidates = sorted(_catalogs(root, files, inventory["directories"]), key=lambda item: -len(item[1]))
    if not candidates:
        return {"positions": [], "blocked": []}
    family, rows = candidates[0]
    if len(candidates) > 1 and len(candidates[1][1]) == len(rows):
        return {"positions": [], "blocked": [{"position": "PT-BR", "reason": "Catálogo ambíguo."}]}

    by_folder = defaultdict(list)
    for name in sorted(files):
        by_folder[PurePosixPath(name).parent].append(name)

    ids = Counter(slot_id for slot_id, _ in rows)
    for slot_id, row in rows:
        if ids[slot_id] != 1:
            continue
        try:
            position = _position(root, files, by_folder, family / slot_id, row)
        except (OSError, RuntimeError, ValueError):
            continue
        if position:
            return {"positions": [position], "blocked": []}

    return {"positions": [], "blocked": [{"position": "PT-BR", "reason": "Nenhum vínculo inequívoco encontrado."}]}
