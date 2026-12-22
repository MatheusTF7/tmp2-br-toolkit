import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tmp2_br_toolkit.audio_cache import AudioCache
from tmp2_br_toolkit.audio_format import AudioFormat
from tmp2_br_toolkit.narration import NarrationGenerator
from tmp2_br_toolkit.synthetic_installation import vorbis_stub
from tmp2_br_toolkit.voice_models import CADU, FABER

OGG = AudioFormat("audio/ogg", 44100, 1)


class AudioCacheTests(unittest.TestCase):
    def setUp(self):
        workspace = Path(tempfile.mkdtemp(prefix="toolkit-cache-"))
        self.addCleanup(shutil.rmtree, workspace)
        self.directory = workspace / "cache" / "audio"
        self.cache = AudioCache(self.directory, "efeito-a")
        self.calls = []

    def synthesize(self, script, target):
        self.calls.append(script)
        return vorbis_stub(target.sample_rate, target.channels) + script.encode()

    def test_reuses_a_clip_for_the_same_script_voice_effect_and_format(self):
        first = self.cache.get_or_create("Olá", "voz:1", OGG, self.synthesize)
        second = self.cache.get_or_create("Olá", "voz:1", OGG, self.synthesize)
        self.assertEqual(first, second)
        self.assertEqual(self.calls, ["Olá"])

    def test_any_change_in_speech_voice_effect_or_format_is_a_new_clip(self):
        base = self.cache.key("Olá", "voz:1", OGG)
        variants = {
            self.cache.key("Olá!", "voz:1", OGG),
            self.cache.key("Olá", "voz:2", OGG),
            AudioCache(self.directory, "efeito-b").key("Olá", "voz:1", OGG),
            self.cache.key("Olá", "voz:1", AudioFormat("audio/ogg", 22050, 1)),
            self.cache.key("Olá", "voz:1", AudioFormat("audio/wav", 44100, 1, 2)),
        }
        self.assertNotIn(base, variants)
        self.assertEqual(len(variants), 5)

    def test_discards_a_damaged_file_and_synthesizes_again(self):
        self.cache.get_or_create("Olá", "voz:1", OGG, self.synthesize)
        self.cache.path("Olá", "voz:1", OGG).write_bytes(b"lixo")
        self.cache.get_or_create("Olá", "voz:1", OGG, self.synthesize)
        self.assertEqual(self.calls, ["Olá", "Olá"])

    def test_refuses_audio_in_another_format(self):
        with self.assertRaisesRegex(ValueError, "formato"):
            self.cache.put("Olá", "voz:1", OGG, vorbis_stub(22050))

    def test_clear_removes_only_cached_clips(self):
        self.cache.get_or_create("Um", "voz:1", OGG, self.synthesize)
        self.cache.get_or_create("Dois", "voz:1", OGG, self.synthesize)
        other = self.directory / "anotacao.txt"
        other.write_text("não é cache", encoding="utf-8")
        self.assertGreater(self.cache.size(), 0)
        self.assertEqual(self.cache.clear(), 2)
        self.assertEqual(self.cache.size(), 0)
        self.assertTrue(other.exists())

    def test_voice_identity_follows_the_weights(self):
        self.assertTrue(FABER.identity.startswith("pt_BR-faber-medium:"))
        self.assertNotEqual(FABER.identity, CADU.identity)

    def test_generator_uses_the_cache_before_synthesizing(self):
        generator = object.__new__(NarrationGenerator)
        generator._cache = self.cache
        generator._voice_id = "voz:1"
        with patch.object(generator, "_encode", side_effect=self.synthesize) as encode:
            generator.synthesize("Olá", OGG)
            generator.synthesize("Olá", OGG)
        self.assertEqual(encode.call_count, 1)


if __name__ == "__main__":
    unittest.main()
