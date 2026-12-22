import base64
import io
import unittest
import wave
from unittest.mock import patch

from tmp2_br_toolkit.narration import (
    SAMPLE_SCRIPT,
    AudioFormat,
    NarrationGenerator,
    introduction_script,
    read_audio_format,
)


def reference_wav(rate: int, channels: int) -> bytes:
    audio = io.BytesIO()
    with wave.open(audio, "wb") as clip:
        clip.setparams((channels, 2, rate, 0, "NONE", "not compressed"))
        clip.writeframes(b"\x00" * channels * 2)
    return audio.getvalue()


class NarrationTests(unittest.TestCase):
    def setUp(self):
        self.generator = object.__new__(NarrationGenerator)
        self.question = {"narrationScript": "Qual é a capital do Ceará?", "topic": "Geografia"}

    def test_introduction_script_prefers_the_written_one(self):
        self.assertEqual(introduction_script(self.question), "Tema da próxima pergunta: Geografia.")
        self.question["introductionScript"] = "Um roteiro diferente."
        self.assertEqual(introduction_script(self.question), "Um roteiro diferente.")

    def test_detects_vorbis_rate_and_channel_count(self):
        identification = b"\x01vorbis" + bytes(4) + b"\x01" + (44100).to_bytes(4, "little") + bytes(14)
        ogg = b"OggS" + bytes(22) + b"\x01\x1e" + identification
        self.assertEqual(read_audio_format(ogg), AudioFormat("audio/ogg", 44100, 1))

    def test_voice_sample_returns_the_dry_wav_for_the_shared_test_phrase(self):
        wav = reference_wav(22050, 1)
        with patch.object(self.generator, "_synthesize_wav", return_value=wav) as synthesize:
            sample = self.generator.sample()
        synthesize.assert_called_once_with(SAMPLE_SCRIPT)
        self.assertEqual(base64.b64decode(sample["audio"]), wav)
