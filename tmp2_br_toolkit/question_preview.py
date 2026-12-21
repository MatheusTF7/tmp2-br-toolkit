"""Discover question positions in synthetic installations and build a read-only preview."""

import base64
import json
import unicodedata
import wave
from collections import Counter
from pathlib import Path

from .inventory import listed_file
from .local_question_reader import discover_local_position

FIXTURE_SUFFIX = ".question-fixture.json"
FIXTURE_FORMAT = "tmp2-br-toolkit.question-fixture.v1"
BUNDLED_CATALOG = Path(__file__).with_name("catalogo-inicial.json")


def _read_object(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise TypeError("O arquivo precisa conter um objeto JSON.")
    return data


def catalog_example() -> dict:
    catalog = _read_object(BUNDLED_CATALOG)
    return {**catalog, "questions": catalog["questions"][:1]}


def _text(data: dict, field: str) -> str:
    value = data.get(field)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Campo obrigatório inválido: {field}.")
    return value.strip()


def _validate_options(options: list[str]) -> None:
    normalized = {" ".join(unicodedata.normalize("NFKC", text).casefold().split()) for text in options}
    if len(options) < 2 or len(normalized) != len(options):
        raise ValueError("A pergunta precisa de pelo menos duas alternativas distintas.")


def load_catalog(path: Path) -> list[dict]:
    """Validate the independent library format and translate option IDs to indices."""
    catalog = _read_object(path)
    version = catalog.get("schemaVersion")
    if type(version) is not int or version != 1 or catalog.get("locale") != "pt-BR":
        raise ValueError("Selecione um catálogo PT-BR com schemaVersion 1.")
    questions = catalog.get("questions")
    if not isinstance(questions, list) or not questions:
        raise ValueError("O catálogo precisa ter ao menos uma pergunta.")

    validated = []
    ids = set()
    for question in questions:
        if not isinstance(question, dict):
            raise TypeError("Cada pergunta precisa ser um objeto JSON.")
        question_id = _text(question, "id")
        if question_id in ids:
            raise ValueError(f"Identificador de pergunta duplicado: {question_id}.")
        ids.add(question_id)
        options = question.get("options")
        if not isinstance(options, list) or not all(isinstance(option, dict) for option in options):
            raise ValueError(f"Alternativas inválidas na pergunta {question_id}.")
        option_ids = [_text(option, "id") for option in options]
        option_texts = [_text(option, "text") for option in options]
        correct_id = _text(question, "correctOptionId")
        _validate_options(option_texts)
        if len(set(option_ids)) != len(option_ids) or correct_id not in option_ids:
            raise ValueError(f"Gabarito inválido na pergunta {question_id}.")
        item = {
            "id": question_id,
            "prompt": _text(question, "prompt"),
            "options": option_texts,
            "correctIndex": option_ids.index(correct_id),
            "narrationScript": _text(question, "narrationScript"),
        }
        if isinstance(topic := question.get("topic"), str) and topic.strip():
            item["topic"] = topic.strip()
        if "introductionScript" in question:
            item["introductionScript"] = _text(question, "introductionScript")
        validated.append(item)
    return validated


def _validate_position(data: dict, root: Path, files: set[str]) -> dict:
    if data.get("format") != FIXTURE_FORMAT or data.get("locale") != "pt-BR":
        raise ValueError("Formato de pergunta fictícia incompatível.")
    prompt = _text(data, "question")
    options = data.get("choices")
    if not isinstance(options, list) or not all(isinstance(text, str) and text.strip() for text in options):
        raise ValueError("Alternativas da posição inválidas.")
    _validate_options(options)
    correct = data.get("answerIndex")
    if type(correct) is not int or not 0 <= correct < len(options):
        raise ValueError("Gabarito da posição inválido.")

    audio = data.get("voiceLinks")
    if not isinstance(audio, list) or not audio:
        raise ValueError("Narração obrigatória ausente.")
    if len(audio) != 1:
        raise ValueError("Vínculo ambíguo: a posição aponta para mais de uma narração.")
    if not isinstance(audio[0], str) or not audio[0].casefold().endswith(".wav"):
        raise ValueError("A posição precisa apontar para uma narração WAV.")

    try:
        path = listed_file(root, files, audio[0])
    except FileNotFoundError as error:
        raise ValueError("Narração obrigatória ausente. Atualize o inventário.") from error
    with wave.open(str(path), "rb") as clip:
        if not clip.readframes(1):
            raise ValueError("A narração WAV está vazia.")

    return {"prompt": prompt, "options": options, "correctIndex": correct, "audio": audio[0]}


def discover_positions(inventory: dict) -> dict:
    """Resolve supported positions from the existing file inventory."""
    root = Path(inventory["root"])
    files = set(inventory["files"])
    candidates = []
    blocked = []
    fixtures = sorted(item for item in files if item.endswith(FIXTURE_SUFFIX))
    if not fixtures:
        return discover_local_position(inventory)

    for name in fixtures:
        try:
            record = _read_object(listed_file(root, files, name))
            candidates.append((_text(record, "positionId"), name, record))
        except (OSError, ValueError, TypeError, RuntimeError) as error:
            blocked.append({"position": name, "reason": str(error)})

    counts = Counter(position for position, _, _ in candidates)
    positions = []
    for position, name, record in candidates:
        try:
            if counts[position] != 1:
                raise ValueError("Vínculo ambíguo: mais de um registro usa este identificador.")
            info = _validate_position(record, root, files)
            positions.append({"id": position, **info})
        except (OSError, ValueError, RuntimeError, EOFError, wave.Error) as error:
            blocked.append({"position": name, "reason": str(error)})
    return {"positions": positions, "blocked": blocked}


def build_preview(inventory: dict, position_id: str, question: dict, *, discovery: dict | None = None) -> dict:
    if discovery is None:
        discovery = discover_positions(inventory)
    position = next((item for item in discovery["positions"] if item["id"] == position_id), None)
    if position is None:
        raise ValueError("A posição selecionada está bloqueada ou indisponível.")
    if len(position["options"]) != len(question["options"]):
        raise ValueError("A pergunta do catálogo tem um número de alternativas diferente da posição.")

    root = Path(inventory["root"])
    files = set(inventory["files"])
    audio_path = listed_file(root, files, position["audio"])
    audio = base64.b64encode(audio_path.read_bytes()).decode("ascii")
    preview = {"current": position, "replacement": question, "originalAudio": audio}
    if introduction := position.get("introduction"):
        intro_path = listed_file(root, files, introduction["audio"])
        preview["introductionAudio"] = base64.b64encode(intro_path.read_bytes()).decode("ascii")
    return preview
