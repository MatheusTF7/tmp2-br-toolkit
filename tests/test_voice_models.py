import hashlib
import io
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from tmp2_br_toolkit.voice_models import ModelFile, VoiceModel, VoiceModelManager


class VoiceModelTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.gettempdir()) / f"toolkit-voice-{uuid4().hex}"
        self.root.mkdir()
        self.addCleanup(shutil.rmtree, self.root)
        self.files = {"voice.onnx": b"weights", "voice.onnx.json": b"{}", "MODEL_CARD": b"example"}
        model_files = tuple(
            ModelFile(name, len(data), hashlib.sha256(data).hexdigest())
            for name, data in self.files.items()
        )
        self.voice = VoiceModel("fixture", "Example voice", "https://example.invalid", model_files)
        self.manager = VoiceModelManager(self.root, self.voice)

    def transfer(self, url, *, timeout):
        name = url.rsplit("/", 1)[-1].split("?", 1)[0]
        return io.BytesIO(self.files[name])

    def download(self):
        with patch("tmp2_br_toolkit.voice_models.urlopen", side_effect=self.transfer):
            self.assertEqual(self.manager.start_download()["state"], "downloading")
            for _ in range(200):
                status = self.manager.status()
                if status["state"] != "downloading":
                    return status
                time.sleep(0.01)
        self.fail("The download did not finish")

    def test_download_persists_all_files_and_allows_removal(self):
        status = self.download()
        self.assertEqual(status["state"], "installed")
        self.assertEqual(status["received"], status["total"])
        reopened = VoiceModelManager(self.root, self.voice)
        with patch("tmp2_br_toolkit.voice_models.urlopen") as urlopen:
            self.assertEqual(reopened.start_download()["state"], "installed")
            urlopen.assert_not_called()
        self.assertEqual(reopened.remove()["state"], "available")
        self.assertEqual(list(reopened.folder.iterdir()), [])

    def test_failed_integrity_removes_staging_and_allows_retry(self):
        self.files["voice.onnx.json"] = b"!!"
        status = self.download()
        self.assertEqual(status["state"], "available")
        self.assertIn("integridade", status["error"])
        self.assertEqual(list(self.root.iterdir()), [])

        self.files["voice.onnx.json"] = b"{}"
        self.assertEqual(self.download()["state"], "installed")
