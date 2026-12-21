import json
import shutil
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from tmp2_br_toolkit.installation_state import load_state, save_state


class InstallationStateTests(unittest.TestCase):
    def setUp(self):
        workspace = Path(tempfile.gettempdir()) / f"toolkit-state-{uuid4().hex}"
        workspace.mkdir()
        self.addCleanup(shutil.rmtree, workspace)
        self.path = workspace / "app" / "installation.json"
        self.source = {"root": str(workspace / "Jogo fictício"), "executable": None}
        self.inventory = {
            **self.source,
            "directories": [],
            "files": ["questões.txt"],
            "skipped": [],
        }

    def test_persists_path_before_scan_and_inventory_after_scan(self):
        save_state(self.path, self.source, None)
        self.assertEqual(load_state(self.path), (self.source, None))

        save_state(self.path, self.source, self.inventory)
        self.assertEqual(load_state(self.path), (self.source, self.inventory))
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_ignores_mismatched_or_invalid_inventory_and_keeps_source(self):
        for cached in ({**self.inventory, "root": "old"}, {**self.inventory, "files": "bad"}):
            with self.subTest(cached=cached):
                self.path.parent.mkdir(exist_ok=True)
                payload = {"version": 1, "source": self.source, "inventory": cached}
                self.path.write_text(json.dumps(payload), encoding="utf-8")
                self.assertEqual(load_state(self.path), (self.source, None))
