"""Check that the repository holds only code, generic documentation and invented examples.

Usage: python tools/audit_repo.py [repository]

Looks at the files in the Git index and at new files that are not ignored (what `git add .` would take).
Exit code 0 when nothing was found, 1 otherwise. Paths and findings are printed relative to the repository.
"""

from __future__ import annotations

import getpass
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

FORBIDDEN_SUFFIXES = {
    ".ogg", ".wav", ".mp3", ".jet", ".swf", ".bank", ".usm", ".pak",  # game media and containers
    ".sqlite", ".sqlite3", ".db", ".onnx",  # local libraries and voice models
    ".exe", ".dll", ".pyd", ".zip", ".7z",  # builds
}
FORBIDDEN_FOLDERS = {"data", "references", "backups", "cache", "models", "build", "dist", ".venv", ".tools", "logs"}
MAX_BYTES = 1_000_000
# Users folders that are invented examples in tests and docs.
GENERIC_USERS = {"alguem", "alguém", "usuario", "usuário", "fulano", "exemplo", "example", "user", "public", "default", "<usuário>", "<user>"}
USERS_PATH = re.compile(r"(?i)\b[a-z]:[\\/]+users[\\/]+([^\\/\s\"'`<>|]+)")
STEAM_PATH = re.compile(r"(?i)\b[a-z]:[\\/]+[^\s\"'`]*steamapps")


@dataclass(frozen=True)
class Finding:
    path: str
    problem: str


def git(repository: Path, *arguments: str) -> str:
    result = subprocess.run(["git", "-C", str(repository), *arguments], capture_output=True, check=True)
    return result.stdout.decode("utf-8", "replace")


def candidate_files(repository: Path) -> list[str]:
    tracked = git(repository, "ls-files", "-z").split("\0")
    untracked = git(repository, "ls-files", "-z", "--others", "--exclude-standard").split("\0")
    return sorted({name for name in tracked + untracked if name})


def personal_words(repository: Path) -> set[str]:
    """This machine's user name and the Git identity: text that must never be committed."""
    words = set()
    for read in (getpass.getuser, lambda: os.environ.get("USERNAME", "")):
        try:
            words.add(read())
        except Exception:  # noqa: BLE001, S112 - an unknown user name just means one check less
            continue
    for key in ("user.email",):
        try:
            words.add(git(repository, "config", key).strip())
        except subprocess.CalledProcessError:
            continue
    return {word.lower() for word in words if len(word) >= 3}


def audit(repository: Path, words: set[str] | None = None) -> list[Finding]:
    words = personal_words(repository) if words is None else {word.lower() for word in words}
    findings = []
    for name in candidate_files(repository):
        path = repository / name
        if not path.is_file():
            continue
        parts = Path(name).parts
        if parts[0].lower() in FORBIDDEN_FOLDERS:
            findings.append(Finding(name, f"pasta que não pode ir para o repositório ({parts[0]}/)"))
        if path.suffix.lower() in FORBIDDEN_SUFFIXES:
            findings.append(Finding(name, f"tipo de arquivo proibido ({path.suffix.lower()})"))
        size = path.stat().st_size
        if size > MAX_BYTES:
            findings.append(Finding(name, f"arquivo grande ({size // 1000} KB)"))
            continue
        data = path.read_bytes()
        if b"\0" in data[:8000]:
            continue
        text = data.decode("utf-8", "replace")
        for match in USERS_PATH.finditer(text):
            if match.group(1).lower().strip(".") not in GENERIC_USERS:
                findings.append(Finding(name, f"caminho pessoal na linha {text.count(chr(10), 0, match.start()) + 1}"))
        for match in STEAM_PATH.finditer(text):
            findings.append(Finding(name, f"caminho de instalação na linha {text.count(chr(10), 0, match.start()) + 1}"))
        lowered = text.lower()
        for word in sorted(words):
            if word in lowered:
                findings.append(Finding(name, f"dado pessoal na linha {text.count(chr(10), 0, lowered.index(word)) + 1}"))
    return findings


def main(argv: list[str]) -> int:
    repository = Path(argv[0]) if argv else Path(__file__).resolve().parent.parent
    files = candidate_files(repository)
    findings = audit(repository)
    for finding in findings:
        print(f"{finding.path}: {finding.problem}")
    print(f"{len(files)} arquivos conferidos, {len(findings)} problema(s).")
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
