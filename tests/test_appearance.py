import shutil
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from tmp2_br_toolkit.appearance import load_appearance, save_appearance


class AppearanceTests(unittest.TestCase):
    def setUp(self):
        folder = Path(tempfile.gettempdir()) / f"toolkit-appearance-{uuid4().hex}"
        folder.mkdir()
        self.addCleanup(shutil.rmtree, folder)
        self.path = folder / "appearance.json"

    def test_defaults_and_independent_preferences_persist(self):
        self.assertEqual(load_appearance(self.path), {"theme": "classic", "backdrop": "flat"})
        save_appearance(self.path, "soft", "curtains")
        self.assertEqual(load_appearance(self.path), {"theme": "soft", "backdrop": "curtains"})
        save_appearance(self.path, "night", "curtains")
        self.assertEqual(load_appearance(self.path), {"theme": "night", "backdrop": "curtains"})

    def test_invalid_input_cannot_overwrite_existing_preferences(self):
        save_appearance(self.path, "night", "flat")
        with self.assertRaises(ValueError):
            save_appearance(self.path, "invalid", "curtains")
        self.assertEqual(load_appearance(self.path), {"theme": "night", "backdrop": "flat"})
