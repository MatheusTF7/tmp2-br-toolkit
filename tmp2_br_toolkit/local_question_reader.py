"""Read positions whose questions, answers and narration can be linked locally.

Besides the content shown in the preview, discovery records a ``SlotMap`` per position: where
each value lives in the installation files and the hash each file had when it was read. A later
replacement edits exactly those locations and refuses to run if any file changed meanwhile.
"""

import hashlib
import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from .audio_format import AudioFormat, read_audio_format
from .inventory import listed_file
from .json_patch import JsonPath
from .questions import content_issues, issue


class Blocked(Exception):
    """A position cannot be linked unambiguously; the message explains why."""


@dataclass(frozen=True)
class FileRef:
    path: str
    sha256: str


@dataclass(frozen=True)
class TrackMap:
    """An audio track and the index entry that ties it to its spoken script."""

    audio: FileRef
    format: AudioFormat
    index: FileRef
    entry: JsonPath
    name_key: str
    script_key: str


@dataclass(frozen=True)
class SlotMap:
    """Every location a replacement must change for one position."""

    id: str
    catalog: FileRef
    row: JsonPath
    prompt_key: str
    script_key: str
    options_key: str
    option_text_key: str
    option_flag_key: str
    narration: TrackMap
    intro_key: str | None = None
    introduction: TrackMap | None = None

    @property
    def files(self) -> tuple[FileRef, ...]:
        tracks = [self.narration, *([self.introduction] if self.introduction else [])]
        refs = [self.catalog, *(ref for track in tracks for ref in (track.index, track.audio))]
        return tuple(dict.fromkeys(refs))


@dataclass(frozen=True)
class Discovery:
    positions: list[dict] = field(default_factory=list)
    blocked: list[dict] = field(default_factory=list)
    slot_maps: dict[str, SlotMap] = field(default_factory=dict)
    roles: dict | None = None
    """Which catalog fields hold the prompt, the script and the introduction, and the narration
    track name. Saved by the caller and given back as ``hints``: once the toolkit puts questions
    whose script equals the prompt in every position that told them apart, only the hints can."""

    def to_json(self) -> dict:
        return {"positions": self.positions, "blocked": self.blocked}


@dataclass(frozen=True)
class _Answer:
    key: str
    text_key: str
    flag_key: str
    options: list[str]
    flags: list[bool]

    @property
    def correct(self) -> int | None:
        return self.flags.index(True) if sum(self.flags) == 1 else None

    @property
    def sound(self) -> bool:
        return not any(item["severity"] == "error" for item in content_issues("", "", self.options, self.flags))


@dataclass(frozen=True)
class _Link:
    track: TrackMap
    script: str
    fields: frozenset[str]


@dataclass(frozen=True)
class _Sample:
    slot_id: str
    row_path: JsonPath
    row: dict
    answer: _Answer
    voices: dict[str, _Link]


def _load(root: Path, files: set[str], name: str) -> tuple[bytes, FileRef]:
    data = listed_file(root, files, name).read_bytes()
    return data, FileRef(name, hashlib.sha256(data).hexdigest())


def _parse_record(data: bytes) -> dict | None:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None
    if not text or text[0] not in ("{", " ", "\t", "\r", "\n"):
        return None
    try:
        record = json.loads(text)
    except ValueError:
        return None
    return record if isinstance(record, dict) else None


def _arrays(record: dict):
    return ((key, value) for key, value in record.items() if isinstance(value, list))


def _strings(record: dict):
    return ((key, value) for key, value in record.items() if isinstance(value, str) and value.strip())


def _option_keys(option) -> tuple[str, str, str, bool] | None:
    """The label and the correct-answer flag of one option. The label may be blank: a fixable problem."""
    if not isinstance(option, dict):
        return None
    labels = list(_strings(option))
    if not labels:
        labels = [(key, value) for key, value in option.items() if isinstance(value, str)]
    marks = [(key, value) for key, value in option.items() if isinstance(value, bool)]
    if len(labels) != 1 or len(marks) != 1:
        return None
    return labels[0][0], labels[0][1], marks[0][0], marks[0][1]


def _answer(row: dict) -> _Answer:
    """The row's option list. Repeated or blank options and a wrong answer key are reported, not blocked."""
    lists = []
    reason = "Alternativas não reconhecidas."
    for key, options in _arrays(row):
        parsed = [_option_keys(option) for option in options]
        if len(options) < 2 or None in parsed:
            continue
        if len({(text_key, flag_key) for text_key, _, flag_key, _ in parsed}) != 1:
            reason = "As alternativas usam campos diferentes entre si."
            continue
        texts = [text for _, text, _, _ in parsed]
        flags = [flag for _, _, _, flag in parsed]
        lists.append(_Answer(key, parsed[0][0], parsed[0][2], texts, flags))
    sound = [answer for answer in lists if answer.sound]
    matches = sound or lists
    if len(matches) > 1:
        raise Blocked("Mais de uma lista de alternativas na mesma pergunta.")
    if not matches:
        raise Blocked(reason)
    return matches[0]


def _has_answer(row: dict) -> bool:
    try:
        return _answer(row).sound
    except Blocked:
        return False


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
            data, ref = _load(root, files, name)
        except (OSError, RuntimeError, ValueError):
            continue
        record = _parse_record(data)
        if record is None:
            continue

        for key, rows in _arrays(record):
            if not rows or not all(isinstance(row, dict) for row in rows):
                continue
            pairs = []
            for index, row in enumerate(rows):
                ids = children[family].intersection(value for _, value in _strings(row))
                if len(ids) == 1:
                    pairs.append((ids.pop(), (key, index), row))
            if len(pairs) == len(rows) and any(_has_answer(row) for _, _, row in pairs):
                yield family, ref, pairs


def _is_vorbis(data: bytes) -> bool:
    if len(data) < 27 or not data.startswith(b"OggS"):
        return False
    offset = 27 + data[26]
    return data[offset : offset + 7] == b"\x01vorbis"


def _voice_links(root: Path, files: set[str], names: list[str], row: dict) -> dict[str, _Link]:
    loaded = [(name, *_load(root, files, name)) for name in names]
    tracks = [(name, data, ref) for name, data, ref in loaded if _is_vorbis(data)]
    if not tracks:
        raise Blocked("Nenhum áudio Ogg Vorbis na pasta da posição.")
    if len(tracks) > 2:
        raise Blocked("A pasta da posição tem mais de dois áudios.")
    if len({PurePosixPath(name).stem.casefold() for name, _, _ in tracks}) != len(tracks):
        raise Blocked("Áudios da posição com nomes repetidos.")

    entries = []
    track_names = {name for name, _, _ in tracks}
    for name, data, ref in loaded:
        if name in track_names or (record := _parse_record(data)) is None:
            continue
        for key, records in _arrays(record):
            entries.extend((ref, (key, index), entry) for index, entry in enumerate(records) if isinstance(entry, dict))

    row_texts = dict(_strings(row))
    voices = {}
    for name, data, audio_ref in tracks:
        path = PurePosixPath(name)
        labels = {path.name, path.stem}
        matches = [item for item in entries if labels & {value for _, value in _strings(item[2])}]
        if len(matches) != 1:
            raise Blocked("Vínculo do áudio ausente ou ambíguo no índice da posição.")
        index_ref, entry_path, entry = matches[0]
        name_keys = [key for key, value in _strings(entry) if value in labels]
        others = {key: value for key, value in _strings(entry) if value not in labels}
        fields = {key: value for key, value in row_texts.items() if value in others.values()}
        scripts = set(fields.values())
        if len(scripts) != 1:
            raise Blocked("O roteiro do áudio não corresponde a um único texto da pergunta.")
        script = scripts.pop()
        script_keys = [key for key, value in others.items() if value == script]
        if len(name_keys) != 1 or len(script_keys) != 1:
            raise Blocked("O índice do áudio tem campos ambíguos.")
        try:
            audio_format = read_audio_format(data)
        except ValueError as error:
            raise Blocked("Cabeçalho de áudio inválido.") from error
        track = TrackMap(audio_ref, audio_format, index_ref, entry_path, name_keys[0], script_keys[0])
        voices[path.stem.casefold()] = _Link(track, script, frozenset(fields))
    return voices


def _shared_field(field_sets) -> str | None:
    shared = None
    for fields in field_sets:
        shared = set(fields) if shared is None else shared & fields
    return shared.pop() if shared and len(shared) == 1 else None


def _primary_track(samples: list[_Sample]) -> str | None:
    """Name the narration track: present in every position, or the only one that repeats the prompt."""
    everywhere = set.intersection(*(set(sample.voices) for sample in samples))
    if len(everywhere) == 1:
        return everywhere.pop()
    anchors = {
        name for sample in samples if len(sample.voices) == 1
        for name, link in sample.voices.items() if len(link.fields) > 1
    }
    return anchors.pop() if len(anchors) == 1 else None


def _hinted(found: str | None, hint: str | None, field_sets: list) -> str | None:
    """The inferred field, or the remembered one when inference is ambiguous and it still fits."""
    if found is not None or not hint or not field_sets:
        return found
    return hint if all(hint in fields for fields in field_sets) else None


def _resolve(samples: list[_Sample], catalog: FileRef, hints: dict | None = None):
    if not samples:
        return [], [], {}, None
    hints = hints or {}
    primary = _primary_track(samples)
    if primary is None and hints.get("primary") and all(hints["primary"] in sample.voices for sample in samples):
        primary = hints["primary"]
    main_links = [sample.voices[primary] for sample in samples if primary in sample.voices]
    script_field = _hinted(
        _shared_field(link.fields for link in main_links), hints.get("script"), [link.fields for link in main_links]
    )
    prompt_sets = [link.fields - {script_field} for link in main_links if script_field and len(link.fields) > 1]
    prompt_field = _shared_field(prompt_sets)
    if prompt_field is None and hints.get("prompt") and hints["prompt"] != script_field:
        prompt_field = _hinted(None, hints["prompt"], prompt_sets) if prompt_sets else (
            hints["prompt"] if all(isinstance(sample.row.get(hints["prompt"]), str) for sample in samples) else None
        )
    intro_sets = [
        link.fields - {script_field, prompt_field}
        for sample in samples if primary in sample.voices
        for name, link in sample.voices.items() if name != primary
    ]
    intro_field = _hinted(_shared_field(intro_sets), hints.get("intro"), intro_sets)
    roles = {"primary": primary, "script": script_field, "prompt": prompt_field, "intro": intro_field}

    formats = Counter(sample.voices[primary].track.format for sample in samples if primary in sample.voices)
    usual_format = formats.most_common(1)[0][0] if formats else None

    positions, blocked, slot_maps = [], [], {}
    for sample in samples:
        try:
            voice = sample.voices.get(primary)
            if voice is None or script_field not in voice.fields:
                raise Blocked("Narração da posição não identificada.")
            prompt = sample.row.get(prompt_field) if prompt_field else None
            if not isinstance(prompt, str) or not prompt.strip():
                raise Blocked("Enunciado da posição não identificado.")

            introduction = next((link for name, link in sample.voices.items() if name != primary), None)
            intro_script = sample.row.get(intro_field) if intro_field else None
            expects_intro = isinstance(intro_script, str) and bool(intro_script.strip())
            if intro_field and expects_intro and introduction is None:
                raise Blocked("A introdução prevista no catálogo não tem áudio vinculado.")
            if intro_field and introduction and not expects_intro:
                raise Blocked("O áudio de introdução não tem texto correspondente no catálogo.")
            intro_key = None
            if introduction:
                if introduction.fields & voice.fields:
                    raise Blocked("Introdução e narração usam o mesmo texto.")
                intro_key = intro_field or _shared_field([introduction.fields - {script_field, prompt_field}])
                if intro_key is None:
                    raise Blocked("Campo da introdução ambíguo.")
        except Blocked as reason:
            blocked.append({"position": sample.slot_id, "reason": str(reason)})
            continue

        answer = sample.answer
        issues = content_issues(prompt, voice.script, answer.options, answer.flags)
        tracks = [voice, *([introduction] if introduction else [])]
        if any(link.track.format != usual_format for link in tracks):
            issues.append(issue(
                "audio_format", severity="warning",
                message="O áudio desta posição tem formato diferente da maioria das posições.",
            ))
        position = {
            "id": sample.slot_id,
            "prompt": prompt,
            "narrationScript": voice.script,
            "options": answer.options,
            "correctIndex": answer.correct,
            "correctFlags": answer.flags,
            "audio": voice.track.audio.path,
            "audioType": voice.track.format.media_type,
            "issues": issues,
        }
        if introduction:
            position["introduction"] = {"script": introduction.script, "audio": introduction.track.audio.path}
        positions.append(position)
        slot_maps[sample.slot_id] = SlotMap(
            id=sample.slot_id,
            catalog=catalog,
            row=sample.row_path,
            prompt_key=prompt_field,
            script_key=script_field,
            options_key=answer.key,
            option_text_key=answer.text_key,
            option_flag_key=answer.flag_key,
            narration=voice.track,
            intro_key=intro_key,
            introduction=introduction.track if introduction else None,
        )
    return positions, blocked, slot_maps, roles if slot_maps else None


def discover_installation(inventory: dict, hints: dict | None = None) -> Discovery:
    """Resolve question and audio roles in the unique largest linked catalog."""
    root = Path(inventory["root"])
    files = set(inventory["files"])
    candidates = sorted(_catalogs(root, files, inventory["directories"]), key=lambda item: -len(item[2]))
    if not candidates:
        return Discovery(blocked=[{"position": "PT-BR", "reason": "Nenhum catálogo PT-BR com perguntas reconhecido."}])
    family, catalog, rows = candidates[0]
    if len(candidates) > 1 and len(candidates[1][2]) == len(rows):
        return Discovery(blocked=[{"position": "PT-BR", "reason": "Catálogo ambíguo."}])

    by_folder = defaultdict(list)
    for name in sorted(files):
        by_folder[PurePosixPath(name).parent].append(name)

    ids = Counter(slot_id for slot_id, _, _ in rows)
    samples, blocked = [], []
    for slot_id, row_path, row in rows:
        try:
            if ids[slot_id] != 1:
                raise Blocked("Mais de uma linha do catálogo usa este identificador.")
            answer = _answer(row)
            voices = _voice_links(root, files, by_folder.get(family / slot_id, []), row)
        except Blocked as reason:
            blocked.append({"position": slot_id, "reason": str(reason)})
            continue
        except (OSError, RuntimeError, ValueError):
            blocked.append({"position": slot_id, "reason": "Arquivo ausente ou ilegível. Atualize o inventário."})
            continue
        samples.append(_Sample(slot_id, row_path, row, answer, voices))

    positions, unresolved, slot_maps, roles = _resolve(samples, catalog, hints)
    positions.sort(key=lambda item: (item["prompt"] == item["narrationScript"], "introduction" not in item))
    return Discovery(positions, blocked + unresolved, slot_maps, roles)


def discover_local_position(inventory: dict) -> dict:
    """Return the JSON-ready discovery used by the desktop interface."""
    return discover_installation(inventory).to_json()
