"""Build, in memory, every file change needed to put one catalog question in one position.

Nothing here writes to the installation. A ``ChangeSet`` lists, for each affected file, the hash
it must still have and the complete new bytes. ``apply`` uses the hashes to refuse stale changes
and to know which state a later restore should expect.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .audio_format import AudioFormat, read_audio_format
from .inventory import listed_file
from .json_patch import JsonPath, Scalar, detect_style, patch_json
from .local_question_reader import FileRef, SlotMap, TrackMap
from .narration import introduction_script
from .questions import normalized_text
from .safe_files import sha256


class StaleError(RuntimeError):
    """An installation file no longer matches what discovery read."""

    def __init__(self, paths: list[str]):
        super().__init__(f"Arquivos mudaram desde a leitura. Atualize o inventário: {', '.join(paths)}")
        self.paths = paths


@dataclass(frozen=True)
class FileChange:
    path: str
    expected_sha256: str
    data: bytes

    @property
    def sha256(self) -> str:
        return sha256(self.data)

    @property
    def original(self) -> FileRef:
        return FileRef(self.path, self.expected_sha256)


@dataclass(frozen=True)
class ChangeSet:
    """File changes for one or more positions. ``slots`` maps each position to the question it
    receives, or to ``None`` when the position goes back to its original content."""

    slots: dict[str, str | None]
    changes: tuple[FileChange, ...]

    @property
    def originals(self) -> tuple[FileRef, ...]:
        """The files as they are now, to capture in the backup before applying."""
        return tuple(change.original for change in self.changes)

    @property
    def applied(self) -> dict[str, str]:
        """The hash each file will have once applied: what a restore should expect."""
        return {change.path: change.sha256 for change in self.changes}


@dataclass(frozen=True)
class Placement:
    """One position, the question it receives and the audio for it (see ``audio_targets``)."""

    slot: SlotMap
    question: dict
    audio: dict[str, bytes]


def _text(value, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} vazio.")
    return value.strip()


def _follow(data, path: JsonPath):
    for step in path:
        data = data[step]
    return data


def audio_targets(slot: SlotMap, question: dict) -> dict[str, tuple[str, AudioFormat]]:
    """Script and exact format of each clip the position needs: what to send to the TTS."""
    targets = {"narration": (_text(question.get("narrationScript"), "Roteiro da narração"), slot.narration.format)}
    if slot.introduction:
        targets["introduction"] = (_text(introduction_script(question), "Roteiro da introdução"), slot.introduction.format)
    return targets


def _checked_audio(name: str, data: bytes | None, track: TrackMap) -> bytes:
    if not data:
        raise ValueError(f"Áudio ausente: {name}.")
    try:
        audio_format = read_audio_format(data)
    except ValueError as error:
        raise ValueError(f"Áudio inválido: {name}.") from error
    if audio_format != track.format:
        raise ValueError(f"O áudio {name} não está no formato da posição.")
    return data


def _current_files(root: Path, slots: list[SlotMap]) -> dict[str, bytes]:
    refs = {ref.path: ref for slot in slots for ref in slot.files}
    mixed = sorted({ref.path for slot in slots for ref in slot.files if ref != refs[ref.path]})
    if mixed:
        raise StaleError(mixed)
    current = {path: listed_file(root, set(refs), path).read_bytes() for path in refs}
    stale = sorted(path for path, ref in refs.items() if sha256(current[path]) != ref.sha256)
    if stale:
        raise StaleError(stale)
    return current


def _unique_slots(slots: list[SlotMap]) -> None:
    ids = [slot.id for slot in slots]
    if len(set(ids)) != len(ids):
        raise ValueError("A mesma posição aparece mais de uma vez na troca.")
    audio = [ref.path for slot in slots for ref in slot.files if ref.path != slot.catalog.path]
    if len(set(audio)) != len(audio):
        raise ValueError("Duas posições compartilham arquivos de áudio ou índice.")


def _finish(slots: list[SlotMap], current: dict, edits: dict, whole: dict) -> tuple[FileChange, ...]:
    catalogs = {slot.catalog.path for slot in slots}
    prefer_ascii = all(detect_style(current[path]).ensure_ascii is not False for path in catalogs)
    new_data = {path: patch_json(current[path], changes, prefer_ascii=prefer_ascii) for path, changes in edits.items() if changes}
    new_data.update(whole)
    order = dict.fromkeys(ref.path for slot in slots for ref in slot.files)
    refs = {ref.path: ref for slot in slots for ref in slot.files}
    return tuple(
        FileChange(path, refs[path].sha256, new_data[path])
        for path in order if path in new_data and new_data[path] != current[path]
    )


def build_batch(
    root: Path,
    placements: list[Placement],
    restore: list[SlotMap] = (),
    original: Callable[[str], bytes] | None = None,
) -> ChangeSet:
    """Prepare, in one set of file changes, every question going into its position and every
    position in ``restore`` going back to its original content (read with ``original``).

    Positions usually share the catalog, so all their edits are patched into it at once.
    """
    restore = list(restore)
    if not placements and not restore:
        raise ValueError("Nenhuma posição na troca.")
    if restore and original is None:
        raise ValueError("Restaurar posições exige os arquivos originais.")
    slots = [placement.slot for placement in placements] + restore
    _unique_slots(slots)
    current = _current_files(root, slots)
    parsed = _Parsed(current)
    originals: dict[str, object] = {}
    edits: dict[str, dict[JsonPath, Scalar]] = {path: {} for path in current}
    clips_by_path: dict[str, bytes] = {}
    plans = []
    restored = {}
    for slot in restore:
        if slot.catalog.path not in originals:
            originals[slot.catalog.path] = json.loads(original(slot.catalog.path).decode("utf-8-sig"))
        values = _slot_values(slot, originals[slot.catalog.path])
        if len(values) != len(_slot_values(slot, parsed(slot.catalog.path))):
            raise ValueError(f"Posição {slot.id}: o catálogo atual não tem a mesma estrutura do original.")
        edits[slot.catalog.path].update(values)
        restored[slot.id] = values
        for ref in slot.files:
            if ref.path != slot.catalog.path:
                clips_by_path[ref.path] = original(ref.path)

    for placement in placements:
        slot, question, audio = placement.slot, placement.question, placement.audio
        row = _follow(parsed(slot.catalog.path), slot.row)
        prompt = _text(question.get("prompt"), "Enunciado")
        options = [_text(option, "Alternativa") for option in question.get("options") or []]
        correct = question.get("correctIndex")
        if len(options) != len(row[slot.options_key]):
            raise ValueError(f"Posição {slot.id}: a pergunta tem um número de alternativas diferente da posição.")
        if len({normalized_text(option) for option in options}) != len(options):
            raise ValueError(f"Posição {slot.id}: a pergunta tem alternativas visualmente repetidas.")
        if type(correct) is not int or not 0 <= correct < len(options):
            raise ValueError(f"Posição {slot.id}: Gabarito inválido.")

        scripts = {name: script for name, (script, _) in audio_targets(slot, question).items()}
        extra = set(audio) - set(scripts)
        if extra:
            raise ValueError(f"Áudio sem lugar nesta posição: {', '.join(sorted(extra))}.")
        tracks = {"narration": slot.narration, "introduction": slot.introduction}
        for name in scripts:
            clips_by_path[tracks[name].audio.path] = _checked_audio(name, audio.get(name), tracks[name])

        catalog = edits[slot.catalog.path]
        catalog[(*slot.row, slot.prompt_key)] = prompt
        catalog[(*slot.row, slot.script_key)] = scripts["narration"]
        for index, text in enumerate(options):
            catalog[(*slot.row, slot.options_key, index, slot.option_text_key)] = text
            catalog[(*slot.row, slot.options_key, index, slot.option_flag_key)] = index == correct
        if slot.introduction:
            catalog[(*slot.row, slot.intro_key)] = scripts["introduction"]
        for name, script in scripts.items():
            track = tracks[name]
            edits[track.index.path][(*track.entry, track.script_key)] = script
        plans.append((slot, (prompt, options, correct, scripts)))

    changes = _finish(slots, current, edits, clips_by_path)
    question_ids = {p.slot.id: _text(p.question.get("id"), "Identificador da pergunta") for p in placements}
    changeset = ChangeSet({**question_ids, **dict.fromkeys(restored)}, changes)
    planned = _Parsed({**current, **{change.path: change.data for change in changeset.changes}})
    for slot, expected in plans:
        _verify(planned, slot, *expected)
    for slot in restore:
        if _slot_values(slot, planned(slot.catalog.path)) != restored[slot.id]:
            raise RuntimeError(f"A restauração planejada da posição {slot.id} não confere.")
    return changeset


def build_changeset(root: Path, slot: SlotMap, question: dict, audio: dict[str, bytes]) -> ChangeSet:
    """Prepare the catalog, index and audio bytes that replace ``slot`` with ``question``."""
    return build_batch(root, [Placement(slot, question, audio)])


class _Parsed:
    """JSON documents parsed once each: a batch over hundreds of positions reads the same catalog."""

    def __init__(self, files: dict[str, bytes]):
        self.files = files
        self._cache: dict[str, object] = {}

    def __call__(self, path: str):
        if path not in self._cache:
            self._cache[path] = json.loads(self.files[path].decode("utf-8-sig"))
        return self._cache[path]


def _slot_values(slot: SlotMap, catalog: bytes | object) -> dict[JsonPath, Scalar]:
    """Every catalog value a placement may change, as stored in ``catalog`` (bytes or parsed JSON)."""
    data = json.loads(catalog.decode("utf-8-sig")) if isinstance(catalog, bytes) else catalog
    row = _follow(data, slot.row)
    values = {(*slot.row, slot.prompt_key): row[slot.prompt_key], (*slot.row, slot.script_key): row[slot.script_key]}
    for index, option in enumerate(row[slot.options_key]):
        values[(*slot.row, slot.options_key, index, slot.option_text_key)] = option[slot.option_text_key]
        values[(*slot.row, slot.options_key, index, slot.option_flag_key)] = option[slot.option_flag_key]
    if slot.intro_key:
        values[(*slot.row, slot.intro_key)] = row[slot.intro_key]
    return values


def build_revert(root: Path, slots: list[SlotMap], original: Callable[[str], bytes]) -> ChangeSet:
    """Put ``slots`` back to their original content and audio, keeping every other position.

    ``original(path)`` returns a file's original bytes (from the backup). The shared catalog is
    patched only in these rows; index and audio files live in each position's own folder and
    are restored whole.
    """
    if not slots:
        raise ValueError("Nenhuma posição para desfazer.")
    return build_batch(root, [], slots, original)


def _verify(planned: _Parsed, slot: SlotMap, prompt, options, correct, scripts) -> None:
    """Read the planned bytes back through the slot map, as discovery would."""
    row = _follow(planned(slot.catalog.path), slot.row)
    readback = (
        row[slot.prompt_key],
        row[slot.script_key],
        [option[slot.option_text_key] for option in row[slot.options_key]],
        [option[slot.option_flag_key] for option in row[slot.options_key]],
    )
    expected = (prompt, scripts["narration"], options, [index == correct for index in range(len(options))])
    tracks = {"narration": slot.narration, "introduction": slot.introduction}
    for name, script in scripts.items():
        track = tracks[name]
        entry = _follow(planned(track.index.path), track.entry)
        if entry[track.script_key] != script or read_audio_format(planned.files[track.audio.path]) != track.format:
            raise RuntimeError(f"A troca planejada não confere: {name}.")
    if slot.introduction and row[slot.intro_key] != scripts["introduction"]:
        raise RuntimeError("A troca planejada não confere: introdução no catálogo.")
    if readback != expected:
        raise RuntimeError("A troca planejada não confere com a pergunta.")
