"""Identify the container, sample rate and channels of the audio formats the game uses."""

import io
import wave
from dataclasses import dataclass


@dataclass(frozen=True)
class AudioFormat:
    media_type: str
    sample_rate: int
    channels: int
    sample_width: int | None = None


def read_audio_format(audio: bytes) -> AudioFormat:
    if audio.startswith(b"OggS"):
        if len(audio) >= 27:
            offset = 27 + audio[26]
            if len(audio) >= offset + 30 and audio[offset : offset + 7] == b"\x01vorbis":
                channels = audio[offset + 11]
                rate = int.from_bytes(audio[offset + 12 : offset + 16], "little")
                if rate and channels:
                    return AudioFormat("audio/ogg", rate, channels)
        raise ValueError("O áudio de referência Ogg Vorbis tem um cabeçalho inválido.")

    try:
        with wave.open(io.BytesIO(audio), "rb") as clip:
            if clip.readframes(1):
                return AudioFormat("audio/wav", clip.getframerate(), clip.getnchannels(), clip.getsampwidth())
    except (EOFError, wave.Error) as error:
        raise ValueError("O áudio de referência precisa ser WAV ou Ogg Vorbis.") from error
    raise ValueError("O áudio de referência WAV está vazio.")
