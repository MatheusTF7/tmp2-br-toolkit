"""Build, in memory, every file change needed to put one catalog question in one position.

Nothing here writes to the installation. A ``ChangeSet`` lists, for each affected file, the hash
it must still have and the complete new bytes. ``apply`` uses the hashes to refuse stale changes
and to know which state a later restore should expect.
"""

import json
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from .audio_format import AudioFormat, read_audio_format
from .inventory import listed_file
from .json_patch import JsonPath, Scalar, detect_style, patch_json
from .local_question_reader import FileRef, SlotMap, TrackMap
from .narration import introduction_script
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
    slot_id: str
    question_id: str
    changes: tuple[FileChange, ...]

    @property
    def originals(self) -> tuple[FileRef, ...]:
        """The files as they are now, to capture in the backup before applying."""
        return tuple(change.original for change in self.changes)

    @property
    def applied(self) -> dict[str, str]:
        """The hash each file will have once applied: what a restore should expect."""
        return {change.path: change.sha256 for change in self.changes}


def _normalized(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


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


def build_changeset(root: Path, slot: SlotMap, question: dict, audio: dict[str, bytes]) -> ChangeSet:
    """Prepare the catalog, index and audio bytes that replace ``slot`` with ``question``."""
    files = {ref.path for ref in slot.files}
    current = {ref.path: listed_file(root, files, ref.path).read_bytes() for ref in slot.files}
    stale = sorted(ref.path for ref in slot.files if sha256(current[ref.path]) != ref.sha256)
    if stale:
        raise StaleError(stale)

    row = _follow(json.loads(current[slot.catalog.path].decode("utf-8-sig")), slot.row)
    prompt = _text(question.get("prompt"), "Enunciado")
    options = [_text(option, "Alternativa") for option in question.get("options") or []]
    correct = question.get("correctIndex")
    if len(options) != len(row[slot.options_key]):
        raise ValueError("A pergunta tem um número de alternativas diferente da posição.")
    if len({_normalized(option) for option in options}) != len(options):
        raise ValueError("A pergunta tem alternativas visualmente repetidas.")
    if type(correct) is not int or not 0 <= correct < len(options):
        raise ValueError("Gabarito inválido.")

    scripts = {name: script for name, (script, _) in audio_targets(slot, question).items()}
    extra = set(audio) - set(scripts)
    if extra:
        raise ValueError(f"Áudio sem lugar nesta posição: {', '.join(sorted(extra))}.")
    tracks = {"narration": slot.narration, "introduction": slot.introduction}
    clips = {name: _checked_audio(name, audio.get(name), tracks[name]) for name in scripts}

    edits: dict[str, dict[JsonPath, Scalar]] = {path: {} for path in current}
    edits[slot.catalog.path].update({
        (*slot.row, slot.prompt_key): prompt,
        (*slot.row, slot.script_key): scripts["narration"],
    })
    for index, text in enumerate(options):
        edits[slot.catalog.path][(*slot.row, slot.options_key, index, slot.option_text_key)] = text
        edits[slot.catalog.path][(*slot.row, slot.options_key, index, slot.option_flag_key)] = index == correct
    if slot.introduction:
        edits[slot.catalog.path][(*slot.row, slot.intro_key)] = scripts["introduction"]
    for name, script in scripts.items():
        track = tracks[name]
        edits[track.index.path][(*track.entry, track.script_key)] = script

    prefer_ascii = detect_style(current[slot.catalog.path]).ensure_ascii is not False
    new_data = {path: patch_json(data, edits[path], prefer_ascii=prefer_ascii) for path, data in current.items() if edits[path]}
    for name, clip in clips.items():
        new_data[tracks[name].audio.path] = clip

    changes = tuple(
        FileChange(ref.path, ref.sha256, new_data[ref.path])
        for ref in slot.files if ref.path in new_data and new_data[ref.path] != current[ref.path]
    )
    changeset = ChangeSet(slot.id, _text(question.get("id"), "Identificador da pergunta"), changes)
    _verify(changeset, slot, current, prompt, options, correct, scripts)
    return changeset


def _verify(changeset: ChangeSet, slot: SlotMap, current: dict, prompt, options, correct, scripts) -> None:
    """Read the planned bytes back through the slot map, as discovery would."""
    planned = {**current, **{change.path: change.data for change in changeset.changes}}
    row = _follow(json.loads(planned[slot.catalog.path].decode("utf-8-sig")), slot.row)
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
        entry = _follow(json.loads(planned[track.index.path].decode("utf-8-sig")), track.entry)
        if entry[track.script_key] != script or read_audio_format(planned[track.audio.path]) != track.format:
            raise RuntimeError(f"A troca planejada não confere: {name}.")
    if slot.introduction and row[slot.intro_key] != scripts["introduction"]:
        raise RuntimeError("A troca planejada não confere: introdução no catálogo.")
    if readback != expected:
        raise RuntimeError("A troca planejada não confere com a pergunta.")
