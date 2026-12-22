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
    matcher = SequenceMatcher(None)
    matcher.set_seq2(target)  # the side SequenceMatcher indexes: reused for every candidate
    matches = []
    for candidate_id, text in candidates:
        other = normalized_text(text)
        if other == target:
            matches.append({"id": candidate_id, "prompt": text, "score": 1.0})
            continue
        matcher.set_seq1(other)
        # The quick ratios are upper bounds: most candidates are ruled out without the full comparison.
        if matcher.real_quick_ratio() < threshold or matcher.quick_ratio() < threshold:
            continue
        score = matcher.ratio()
        if score >= threshold:
            matches.append({"id": candidate_id, "prompt": text, "score": round(score, 3)})
    return sorted(matches, key=lambda item: -item["score"])


ISSUE_MESSAGES = {
    "empty_option": "Alternativa vazia.",
    "duplicate_options": "Alternativas repetidas depois de normalizar maiúsculas, espaços e largura.",
    "no_correct": "Nenhuma alternativa marcada como correta.",
    "multiple_correct": "Mais de uma alternativa marcada como correta.",
    "script_differs": "O roteiro falado é diferente do enunciado. Pode ser intencional.",
}


def issue(code: str, *, severity: str = "error", message: str | None = None, options: list[int] | None = None) -> dict:
    item = {"code": code, "severity": severity, "message": message or ISSUE_MESSAGES[code]}
    if options:
        item["options"] = options
    return item


def content_issues(prompt: str, script: str, options: list[str], flags: list[bool]) -> list[dict]:
    """Problems an installed question can have, without blocking it: what Fix Questions repairs.

    ``options`` lists the indexes involved, so the interface can highlight them.
    """
    issues = []
    empty = [index for index, text in enumerate(options) if not text.strip()]
    if empty:
        issues.append(issue("empty_option", options=empty))
    groups: dict[str, list[int]] = {}
    for index, text in enumerate(options):
        if text.strip():
            groups.setdefault(normalized_text(text), []).append(index)
    repeated = sorted(index for group in groups.values() if len(group) > 1 for index in group)
    if repeated:
        issues.append(issue("duplicate_options", options=repeated))
    marked = [index for index, flag in enumerate(flags) if flag]
    if not marked:
        issues.append(issue("no_correct"))
    elif len(marked) > 1:
        issues.append(issue("multiple_correct", options=marked))
    if normalized_text(script) != normalized_text(prompt):
        issues.append(issue("script_differs", severity="info"))
    return issues
