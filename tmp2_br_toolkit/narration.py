"""Generate replacement clips locally and encode them to match their target slots."""

import base64
import io
import subprocess
import wave
from pathlib import Path

from .audio_format import AudioFormat, read_audio_format

VOICE_FILTER = "highpass=f=80,acompressor=threshold=-18dB:ratio=2.2,aecho=0.9:0.85:45:0.12,alimiter=limit=0.9"
PCM_FORMATS = {1: "u8", 2: "s16le", 3: "s24le", 4: "s32le"}
SAMPLE_SCRIPT = "A próxima pergunta é sobre o Brasil. Você está pronto? Vamos começar!"


def introduction_script(question: dict) -> str:
    if script := question.get("introductionScript"):
        return script
    if topic := question.get("topic", "").rstrip(".!? "):
        return f"Tema da próxima pergunta: {topic}."
    return "Vamos à próxima pergunta."


class NarrationGenerator:
    _cache = None
    _voice_id = None

    def __init__(self, model_path: Path, *, cache=None, voice_id: str | None = None):
        try:
            from imageio_ffmpeg import get_ffmpeg_exe
            from piper_tts import PiperVoice
        except ImportError as error:
            raise RuntimeError("Atualize as dependências usando requirements-desktop.txt.") from error

        self._ffmpeg = get_ffmpeg_exe()
        self._voice = PiperVoice.load(model_path)
        if cache is not None and not voice_id:
            raise ValueError("O cache de áudio precisa da identidade da voz.")
        self._cache = cache
        self._voice_id = voice_id

    def _synthesize_wav(self, script: str) -> bytes:
        source = io.BytesIO()
        with wave.open(source, "wb") as wav_file:
            self._voice.synthesize_wav(script, wav_file)
        return source.getvalue()

    def sample(self) -> dict:
        data = self._synthesize_wav(SAMPLE_SCRIPT)
        read_audio_format(data)
        return {"audio": base64.b64encode(data).decode("ascii"), "mediaType": "audio/wav"}

    def synthesize(self, script: str, target: AudioFormat) -> bytes:
        """Narrate ``script`` with the ambience filter and encode it exactly as ``target``."""
        if self._cache is not None:
            return self._cache.get_or_create(script, self._voice_id, target, self._encode)
        return self._encode(script, target)

    def _encode(self, script: str, target: AudioFormat) -> bytes:
        pcm_format = PCM_FORMATS.get(target.sample_width)
        if target.media_type == "audio/ogg":
            encoding = ["-codec:a", "libvorbis", "-q:a", "4", "-f", "ogg"]
        elif pcm_format:
            encoding = ["-codec:a", f"pcm_{pcm_format}", "-f", pcm_format]
        else:
            raise ValueError("A profundidade de bits do WAV não é compatível.")

        result = subprocess.run(
            [
                self._ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-i", "pipe:0",
                "-map_metadata", "-1", "-af", VOICE_FILTER, "-ac", str(target.channels),
                "-ar", str(target.sample_rate), *encoding, "pipe:1",
            ],
            check=False, input=self._synthesize_wav(script), capture_output=True, timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode or not result.stdout:
            raise RuntimeError("O codificador não conseguiu preparar o áudio no formato da posição.")

        data = result.stdout
        if target.media_type == "audio/wav":
            buffer = io.BytesIO()
            with wave.open(buffer, "wb") as wav_file:
                wav_file.setnchannels(target.channels)
                wav_file.setsampwidth(target.sample_width)
                wav_file.setframerate(target.sample_rate)
                wav_file.writeframes(data)
            data = buffer.getvalue()

        if read_audio_format(data) != target:
            raise RuntimeError("O formato do áudio gerado diverge do esperado pela posição.")
        return data

    def _synthesize_clip(self, script: str, target: AudioFormat) -> dict:
        data = self.synthesize(script, target)
        return {
            "script": script,
            "audio": base64.b64encode(data).decode("ascii"),
            "mediaType": target.media_type,
            "sampleRate": target.sample_rate,
            "channels": target.channels,
        }

    def generate(self, preview: dict) -> dict:
        question = preview["replacement"]
        original = preview.get("originalAudio")
        target = (
            read_audio_format(base64.b64decode(original)) if original else AudioFormat("audio/wav", 22050, 1, 2)
        )
        clips = {"narration": (question["narrationScript"], target)}
        if preview.get("current", {}).get("introduction"):
            original_intro = preview.get("introductionAudio")
            if not original_intro:
                raise ValueError("A posição exige uma introdução e o áudio de referência está indisponível.")
            intro_format = read_audio_format(base64.b64decode(original_intro))
            clips["introduction"] = (introduction_script(question), intro_format)
        return {name: self._synthesize_clip(script, output_format) for name, (script, output_format) in clips.items()}
