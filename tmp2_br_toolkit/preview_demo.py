"""Create a fictional installation, a tone for playback, and an independent catalog."""

import argparse
import json
import math
import shutil
import struct
import wave
from pathlib import Path

from .question_preview import BUNDLED_CATALOG, FIXTURE_FORMAT, FIXTURE_SUFFIX


def create_example(destination: Path) -> None:
    destination.mkdir(parents=True)
    installation = destination / "instalacao"
    audio = installation / "midias" / "amostra.wav"
    audio.parent.mkdir(parents=True)

    with wave.open(str(audio), "wb") as clip:
        clip.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        frames = b"".join(
            struct.pack("<h", int(3000 * math.sin(math.tau * 440 * sample / 8000)))
            for sample in range(2000)
        )
        clip.writeframes(frames)

    record = {
        "format": FIXTURE_FORMAT,
        "locale": "pt-BR",
        "positionId": "posicao-exemplo",
        "question": "Qual instrumento tem teclas, cordas e martelos?",
        "choices": ["Piano", "Flauta", "Violino", "Trompete"],
        "answerIndex": 0,
        "voiceLinks": [audio.relative_to(installation).as_posix()],
    }
    (installation / f"exemplo{FIXTURE_SUFFIX}").write_text(
        json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    shutil.copyfile(BUNDLED_CATALOG, destination / "catalogo.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Criar dados fictícios para testar a prévia.")
    parser.add_argument("destination", type=Path, help="Pasta nova para o exemplo")
    args = parser.parse_args()
    try:
        create_example(args.destination)
    except OSError as error:
        parser.exit(1, f"{error}\n")
    print(args.destination.resolve())
