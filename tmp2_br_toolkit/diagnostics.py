"""Local logs and a diagnostic report that can be shared without revealing the user's files.

Logs rotate in ``%LOCALAPPDATA%\\TMP2 BR Toolkit\\logs``. The report lists versions, counts and
the last log lines with every path, user name and e-mail address replaced by placeholders.
"""

import getpass
import importlib.metadata
import logging
import os
import platform
import re
import sys
import tempfile
import threading
from collections.abc import Iterable
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import __version__

LOGGER_NAME = "tmp2_br_toolkit"
LOG_FILE = "toolkit.log"
# A path segment may contain single spaces ("Steam Library"); redacting a few words too many is
# better than leaking the rest of a folder name.
_SEGMENT = r"[^\\/\s\"'<>|*?,;:]+(?: (?![A-Za-z]:)[^\\/\s\"'<>|*?,;:]+)*"
_PATH_TAIL = rf"(?:[\\/](?:{_SEGMENT})?)*"
_WINDOWS_PATH = re.compile(rf"(?:\b[A-Za-z]:|\\\\{_SEGMENT}){_PATH_TAIL}")
_FILE_URI = re.compile(r"file:/{2,3}[^\s\"'<>]+", re.IGNORECASE)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def log_directory(state_dir: Path) -> Path:
    return state_dir / "logs"


def setup_logging(state_dir: Path, *, max_bytes: int = 1_000_000, backups: int = 3) -> logging.Logger:
    """Send the toolkit's log to a rotating file (and keep it out of the console when frozen)."""
    logger = logging.getLogger(LOGGER_NAME)
    if any(isinstance(handler, RotatingFileHandler) for handler in logger.handlers):
        return logger
    directory = log_directory(state_dir)
    directory.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(directory / LOG_FILE, maxBytes=max_bytes, backupCount=backups, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    return logger


def install_exception_hooks(logger: logging.Logger) -> None:
    """Record crashes of the main thread and of background threads."""
    previous = sys.excepthook

    def main_hook(kind, error, trace):
        logger.critical("Erro não tratado", exc_info=(kind, error, trace))
        previous(kind, error, trace)

    def thread_hook(args):
        if args.exc_type is not SystemExit:
            logger.error("Erro não tratado na thread %s", getattr(args.thread, "name", "?"),
                         exc_info=(args.exc_type, args.exc_value, args.exc_traceback))

    sys.excepthook = main_hook
    threading.excepthook = thread_hook


def _known_locations(extra: Iterable[str | os.PathLike]) -> list[tuple[str, str]]:
    places = [
        (os.environ.get("LOCALAPPDATA"), "<dados-locais>"),
        (os.environ.get("APPDATA"), "<dados-do-app>"),
        (tempfile.gettempdir(), "<temp>"),
        (str(Path.home()), "<pasta-do-usuário>"),
        *((str(path), "<instalação>") for path in extra),
    ]
    found = []
    for value, label in places:
        if value:
            for variant in {value, value.replace("\\", "/")}:
                found.append((variant, label))
    return sorted(found, key=lambda item: -len(item[0]))


def redact(text: str, extra_paths: Iterable[str | os.PathLike] = ()) -> str:
    """Remove paths, the user name and e-mail addresses from ``text``."""
    for value, label in _known_locations(extra_paths):
        text = re.sub(re.escape(value) + _PATH_TAIL, label, text, flags=re.IGNORECASE)
    text = _FILE_URI.sub("<arquivo>", text)
    text = _WINDOWS_PATH.sub("<caminho>", text)
    text = _EMAIL.sub("<email>", text)
    try:
        user = getpass.getuser()
    except (OSError, KeyError):
        user = ""
    if len(user) >= 3:
        text = re.sub(rf"\b{re.escape(user)}\b", "<usuário>", text, flags=re.IGNORECASE)
    return text


def _version(package: str) -> str:
    try:
        return importlib.metadata.version(package)
    except importlib.metadata.PackageNotFoundError:
        return "ausente"


def tail(path: Path, lines: int) -> list[str]:
    try:
        content = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    return content[-lines:]


def report(state_dir: Path, facts: dict, *, extra_paths: Iterable[str | os.PathLike] = (), log_lines: int = 40) -> str:
    """The text the user copies when asking for help. Only versions, counts and redacted log lines."""
    from .runtime_check import webview2_version

    header = [
        f"TMP2 BR Toolkit {__version__}",
        f"Sistema: {platform.system()} {platform.release()} ({platform.version()}), {platform.machine()}",
        f"Python {platform.python_version()} · empacotado: {'sim' if getattr(sys, 'frozen', False) else 'não'}",
        f"WebView2: {webview2_version() or 'não encontrado'}",
        "Bibliotecas: " + " · ".join(
            f"{name} {_version(name)}" for name in ("pywebview", "piper-tts", "onnxruntime", "imageio-ffmpeg")
        ),
    ]
    body = [f"{label}: {value}" for label, value in facts.items()]
    log = tail(log_directory(state_dir) / LOG_FILE, log_lines)
    text = "\n".join([*header, *body, "", f"Últimas {len(log)} linhas do log:", *log])
    return redact(text, extra_paths)
