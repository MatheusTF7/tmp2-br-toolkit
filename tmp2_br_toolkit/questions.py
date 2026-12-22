"""Rules for the content of one multiple-choice question, shared by import, editor and apply."""

import unicodedata
from difflib import SequenceMatcher

CONTENT_FIELDS = ("topic", "difficulty", "prompt", "options", "correctIndex", "narrationScript", "introductionScript", "notes")
DIFFICULTIES = ("facil", "media", "dificil")


def normalized_text(text: str) -> str:
    """Fold case, width and spacing so visually identical texts compare equal."""
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _required(data: dict, field: str, label: str) -> str:
    value = data.get(field)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} vazio.")
    return value.strip()


def _optional(data: dict, field: str) -> str | None:
    value = data.get(field)
    if value is None:
        return None
    text = value.strip() if isinstance(value, str) else None
    if text is None:
        raise ValueError(f"Campo {field} precisa ser texto.")
    return text or None


def validate_content(data: dict) -> dict:
    """Return the question content cleaned up, or raise ValueError with a reason in Portuguese."""
    options = data.get("options")
    if not isinstance(options, list) or len(options) < 2:
        raise ValueError("A pergunta precisa de pelo menos duas alternativas.")
    if not all(isinstance(option, str) and option.strip() for option in options):
        raise ValueError("Alternativa vazia.")
    options = [option.strip() for option in options]
    if len({normalized_text(option) for option in options}) != len(options):
        raise ValueError("A pergunta tem alternativas visualmente repetidas.")
    correct = data.get("correctIndex")
    if type(correct) is not int or not 0 <= correct < len(options):
        raise ValueError("Gabarito inválido.")
    difficulty = _optional(data, "difficulty")
    if difficulty is not None and difficulty not in DIFFICULTIES:
        raise ValueError("Dificuldade inválida.")
    return {
        "topic": _optional(data, "topic"),
        "difficulty": difficulty,
        "prompt": _required(data, "prompt", "Enunciado"),
        "options": options,
        "correctIndex": correct,
        "narrationScript": _required(data, "narrationScript", "Roteiro da narração"),
        "introductionScript": _optional(data, "introductionScript"),
        "notes": _optional(data, "notes"),
    }


def similarity(first: str, second: str) -> float:
    return SequenceMatcher(None, normalized_text(first), normalized_text(second)).ratio()


def find_similar(prompt: str, candidates: list[tuple[str, str]], threshold: float = 0.85) -> list[dict]:
    """Candidates ``(id, prompt)`` whose prompt equals or closely resembles ``prompt``."""
    target = normalized_text(prompt)
    matches = []
    for candidate_id, text in candidates:
        if normalized_text(text) == target:
            matches.append({"id": candidate_id, "prompt": text, "score": 1.0})
            continue
        score = similarity(prompt, text)
        if score >= threshold:
            matches.append({"id": candidate_id, "prompt": text, "score": round(score, 3)})
    return sorted(matches, key=lambda item: -item["score"])
