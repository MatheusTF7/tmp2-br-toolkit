"""Create a fictional installation with test tones and an independent catalog."""

import argparse
import io
import math
import shutil
import struct
import subprocess
import wave
from pathlib import Path

from .narration import AudioFormat, read_audio_format
from .question_preview import BUNDLED_CATALOG
from .synthetic_installation import (
    DEFAULT_CHANNELS,
    DEFAULT_SAMPLE_RATE,
    write_installation,
)


def tone_ogg(frequency: float, seconds: float = 0.8) -> bytes:
    """Encode a short sine tone as Ogg Vorbis in the synthetic tree's audio format."""
    try:
        from imageio_ffmpeg import get_ffmpeg_exe
    except ImportError as error:
        raise RuntimeError("Instale as dependências de requirements-desktop.txt.") from error

    rate = DEFAULT_SAMPLE_RATE
    source = io.BytesIO()
    with wave.open(source, "wb") as clip:
        clip.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        clip.writeframes(b"".join(
            struct.pack("<h", int(6000 * math.sin(math.tau * frequency * sample / rate)))
            for sample in range(int(rate * seconds))
        ))

    result = subprocess.run(
        [
            get_ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-nostdin", "-i", "pipe:0",
            "-ac", str(DEFAULT_CHANNELS), "-ar", str(rate), "-codec:a", "libvorbis", "-q:a", "2",
            "-f", "ogg", "pipe:1",
        ],
        check=False, input=source.getvalue(), capture_output=True, timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    expected = AudioFormat("audio/ogg", rate, DEFAULT_CHANNELS)
    if result.returncode or not result.stdout or read_audio_format(result.stdout) != expected:
        raise RuntimeError("Não foi possível codificar o tom de teste.")
    return result.stdout


def create_example(destination: Path) -> None:
    destination.mkdir(parents=True)
    tree = write_installation(destination / "instalacao")
    narration, introduction = tone_ogg(440), tone_ogg(660)
    for slot in tree.slots:
        tree.narration_audio(slot.id).write_bytes(narration)
        if slot.introduction:
            tree.intro_audio(slot.id).write_bytes(introduction)
    shutil.copyfile(BUNDLED_CATALOG, destination / "catalogo.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Criar dados fictícios para testar a prévia.")
    parser.add_argument("destination", type=Path, help="Pasta nova para o exemplo")
    args = parser.parse_args()
    try:
        create_example(args.destination)
    except (OSError, RuntimeError) as error:
        parser.exit(1, f"{error}\n")
    print(args.destination.resolve())
