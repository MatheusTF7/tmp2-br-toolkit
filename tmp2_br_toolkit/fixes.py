"""Fix Questions: find problems in the game's original questions and plan their corrections.

The analysis always looks at the original content, read from the backup when the toolkit has
already changed a file. So a position keeps its findings, and its correction stays available,
while another question occupies it.
"""

import json
from collections.abc import Callable
from pathlib import Path

from .changeset import Placement, audio_targets
from .inventory import listed_file
from .local_question_reader import Discovery, SlotMap
from .questions import content_issues

ROLES = {"narration": "narrationScript", "introduction": "introductionScript"}


def originals_reader(root: Path, captured: dict[str, str], read_original: Callable[[str], bytes]) -> Callable[[str], bytes]:
    """Original bytes of an installation file: the backup copy if captured, else the file itself."""
    cache: dict[str, bytes] = {}

    def read(path: str) -> bytes:
        if path not in cache:
            cache[path] = read_original(path) if path in captured else listed_file(root, {path}, path).read_bytes()
        return cache[path]

    return read


def slot_content(slot: SlotMap, catalog: bytes | dict) -> dict:
    """The question ``slot`` holds in ``catalog`` (bytes or parsed), as stored, problems included."""
    row = json.loads(catalog.decode("utf-8-sig")) if isinstance(catalog, bytes) else catalog
    for step in slot.row:
        row = row[step]
    options = row[slot.options_key]
    return {
        "prompt": row[slot.prompt_key],
        "narrationScript": row[slot.script_key],
        "options": [option[slot.option_text_key] for option in options],
        "correctFlags": [option[slot.option_flag_key] for option in options],
        "introductionScript": row[slot.intro_key] if slot.intro_key else None,
    }


def analyze(discovery: Discovery, original: Callable[[str], bytes]) -> list[dict]:
    """Every linked position with its original content and the problems found in it."""
    audio_issues = {
        position["id"]: [item for item in position.get("issues", []) if item["code"] == "audio_format"]
        for position in discovery.positions
    }
    parsed: dict[str, dict] = {}
    findings = []
    for slot_id, slot in discovery.slot_maps.items():
        if slot.catalog.path not in parsed:
            parsed[slot.catalog.path] = json.loads(original(slot.catalog.path).decode("utf-8-sig"))
        content = slot_content(slot, parsed[slot.catalog.path])
        issues = content_issues(content["prompt"], content["narrationScript"], content["options"], content["correctFlags"])
        findings.append({"position": slot_id, "original": content, "issues": issues + audio_issues.get(slot_id, [])})
    return findings


def suggestion(original: dict) -> dict:
    """A starting point for the editor: the original, with the answer key kept when unambiguous."""
    flags = original["correctFlags"]
    return {
        "prompt": original["prompt"],
        "options": list(original["options"]),
        "correctIndex": flags.index(True) if sum(flags) == 1 else None,
        "narrationScript": original["narrationScript"],
        "introductionScript": original["introductionScript"],
        "notes": None,
    }


def correction_placement(
    slot: SlotMap,
    question: dict,
    original_content: dict,
    original: Callable[[str], bytes],
    synthesize: Callable[[str, object], bytes],
) -> Placement:
    """Placement of a correction: scripts left as in the original keep the game's own audio."""
    tracks = {"narration": slot.narration, "introduction": slot.introduction}
    audio = {}
    for role, (script, target) in audio_targets(slot, question).items():
        if script == original_content[ROLES[role]]:
            audio[role] = original(tracks[role].audio.path)
        else:
            audio[role] = synthesize(script, target)
    return Placement(slot, question, audio)
