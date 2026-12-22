"""Validate the independent catalog and build a read-only preview against an installation."""

import base64
import json
import unicodedata
from pathlib import Path

from .inventory import listed_file
from .local_question_reader import discover_local_position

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


def discover_positions(inventory: dict) -> dict:
    """Resolve supported positions from the existing file inventory."""
    return discover_local_position(inventory)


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
