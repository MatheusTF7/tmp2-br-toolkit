"""Reuse synthesized clips: same script, voice, effect and target format give the same audio.

The cache lives in its own folder and only ever holds regenerable files, so clearing it can
never touch original game files, backups, the library or the history.
"""

import hashlib
import json
from collections.abc import Callable
from pathlib import Path

from .audio_format import AudioFormat, read_audio_format
from .installation_state import default_state_path
from .safe_files import atomic_write

EXTENSIONS = {"audio/ogg": ".ogg", "audio/wav": ".wav"}


def default_cache_dir() -> Path:
    return default_state_path().parent / "cache" / "audio"


class AudioCache:
    def __init__(self, directory: Path, effect: str):
        self.directory = directory
        self.effect = effect

    def key(self, script: str, voice: str, target: AudioFormat) -> str:
        parts = [script, voice, self.effect, target.media_type, target.sample_rate, target.channels, target.sample_width]
        return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode("utf-8")).hexdigest()

    def path(self, script: str, voice: str, target: AudioFormat) -> Path:
        extension = EXTENSIONS.get(target.media_type)
        if extension is None:
            raise ValueError("Formato de áudio sem suporte no cache.")
        return self.directory / f"{self.key(script, voice, target)}{extension}"

    def get(self, script: str, voice: str, target: AudioFormat) -> bytes | None:
        path = self.path(script, voice, target)
        try:
            data = path.read_bytes()
        except FileNotFoundError:
            return None
        try:
            if read_audio_format(data) == target:
                return data
        except ValueError:
            pass
        path.unlink(missing_ok=True)
        return None

    def put(self, script: str, voice: str, target: AudioFormat, data: bytes) -> Path:
        if read_audio_format(data) != target:
            raise ValueError("O áudio não está no formato informado para o cache.")
        path = self.path(script, voice, target)
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(path, data)
        return path

    def get_or_create(
        self, script: str, voice: str, target: AudioFormat, synthesize: Callable[[str, AudioFormat], bytes]
    ) -> bytes:
        cached = self.get(script, voice, target)
        if cached is not None:
            return cached
        data = synthesize(script, target)
        self.put(script, voice, target, data)
        return data

    def size(self) -> int:
        return sum(path.stat().st_size for path in self._files())

    def clear(self) -> int:
        files = list(self._files())
        for path in files:
            path.unlink(missing_ok=True)
        return len(files)

    def _files(self):
        if not self.directory.is_dir():
            return
        for path in self.directory.iterdir():
            if path.is_file() and path.suffix in EXTENSIONS.values():
                yield path
