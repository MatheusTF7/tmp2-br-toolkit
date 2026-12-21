"""Read positions whose questions, answers and narration can be linked locally."""

import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from .inventory import listed_file


@dataclass(frozen=True)
class VoiceLink:
    audio: str
    script: str
    fields: frozenset[str]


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


def _voice_links(root: Path, files: set[str], relative_paths: list[str], row: dict):
    paths = [listed_file(root, files, name) for name in relative_paths]
    tracks = [path for path in paths if _is_vorbis(path)]
    if not 1 <= len(tracks) <= 2 or len({track.stem.casefold() for track in tracks}) != len(tracks):
        return None

    entries = []
    for path in paths:
        if path in tracks:
            continue
        data = _read_record(path)
        if data is None:
            continue
        for records in _arrays(data):
            entries.extend(set(_strings(entry)) for entry in records if isinstance(entry, dict))

    voice = {}
    for track in tracks:
        names = {track.name, track.stem}
        matches = [entry - names for entry in entries if entry & names]
        if len(matches) != 1:
            return None
        matching_fields = {
            key: value for key, value in row.items() if isinstance(value, str) and value in matches[0]
        }
        scripts = set(matching_fields.values())
        if len(scripts) != 1:
            return None
        voice[track.stem.casefold()] = VoiceLink(
            track.relative_to(root).as_posix(), scripts.pop(), frozenset(matching_fields)
        )
    return voice


def _shared_field(field_sets) -> str | None:
    shared = None
    for fields in field_sets:
        shared = set(fields) if shared is None else shared & fields
    return shared.pop() if shared and len(shared) == 1 else None


def _resolved_positions(samples: list[tuple]) -> list[dict]:
    # A single linked track whose script agrees with two catalog fields anchors the narration role.
    anchors = {
        name
        for _, _, _, voices in samples if len(voices) == 1
        for name, link in voices.items() if len(link.fields) > 1
    }
    primary = next(iter(anchors)) if len(anchors) == 1 else None
    main_links = [voices[primary] for _, _, _, voices in samples if primary in voices]
    script_field = _shared_field(link.fields for link in main_links)
    prompt_field = _shared_field(
        link.fields - {script_field} for link in main_links if script_field and len(link.fields) > 1
    )
    intro_field = _shared_field(
        link.fields - {script_field, prompt_field}
        for _, _, _, voices in samples if primary in voices
        for name, link in voices.items() if name != primary
    )

    positions = []
    for slot_id, row, (options, correct), voices in samples:
        voice = voices.get(primary)
        if voice is None and primary is None and len(voices) == 1:
            voice = next(iter(voices.values()))
        if voice is None:
            continue

        prompt = row.get(prompt_field) if prompt_field else None
        if not prompt_field and len(voice.fields) > 1:
            prompt = voice.script
        if not isinstance(prompt, str) or not prompt.strip():
            continue

        introduction = next((link for link in voices.values() if link != voice), None)
        intro_script = row.get(intro_field)
        expects_intro = isinstance(intro_script, str) and bool(intro_script.strip())
        if intro_field and expects_intro != (introduction is not None):
            continue
        if introduction and (introduction.fields & voice.fields):
            continue

        position = {
            "id": slot_id,
            "prompt": prompt,
            "narrationScript": voice.script,
            "options": options,
            "correctIndex": correct,
            "audio": voice.audio,
            "audioType": "audio/ogg",
        }
        if introduction:
            position["introduction"] = {"script": introduction.script, "audio": introduction.audio}
        positions.append(position)

    return positions


def discover_local_position(inventory: dict) -> dict:
    """Resolve question and audio roles in the unique largest linked catalog."""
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
    samples = []
    for slot_id, row in rows:
        answer = _answer(row)
        if ids[slot_id] != 1 or answer is None:
            continue
        try:
            voices = _voice_links(root, files, by_folder.get(family / slot_id, []), row)
        except (OSError, RuntimeError, ValueError):
            continue
        if voices:
            samples.append((slot_id, row, answer, voices))

    positions = _resolved_positions(samples)
    positions.sort(key=lambda item: (item["prompt"] == item["narrationScript"], "introduction" not in item))
    if positions:
        return {"positions": positions, "blocked": []}

    return {"positions": [], "blocked": [{"position": "PT-BR", "reason": "Nenhum vínculo inequívoco encontrado."}]}
